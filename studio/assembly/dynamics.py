"""Industrial multi-body dynamics powered by OCCT B-Rep mass properties and Exudyn DAE solver.

Inputs: world-space B-Rep shapes, validated assembly relations, driver joint index, material
densities, gravity vector, and optional operating speed / external load.
Outputs: full-stroke driving torque/force curve, peak torque/force, bearing reaction forces,
and explicit physical assumptions (density, gravity, frictionless joint model).
"""

from __future__ import annotations

from math import pi, radians
from typing import Any

import exudyn as exu
import numpy as np
from exudyn.utilities import RigidBodyInertia
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps

from studio.assembly.solver import KinematicChainModel
from studio.geometry.materials import MATERIAL_PRESETS

DEFAULT_DENSITY_KG_M3 = 2700.0  # Aluminum default matching DEFAULT_MATERIAL_ID
DEFAULT_GRAVITY_MM_S2 = (0.0, 0.0, -9806.65)


def _unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    if n < 1e-10:
        return np.array([0.0, 0.0, 1.0], dtype=np.float64)
    return v / n


def _basis_for_z_axis(axis: np.ndarray) -> np.ndarray:
    """Return 3x3 right-handed rotation matrix whose 3rd column (local Z) aligns with `axis`."""
    z = _unit(axis)
    ref = np.zeros(3, dtype=np.float64)
    ref[int(np.argmin(np.abs(z)))] = 1.0
    x = _unit(np.cross(ref, z))
    y = np.cross(z, x)
    return np.column_stack([x, y, z])


def compute_brep_mass_properties(raw_shape, density_kg_m3: float) -> dict[str, Any]:
    """Compute exact B-Rep mass (kg), center of mass (mm), and inertia tensor about COM (kg*m^2)."""
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(raw_shape, props)
    vol_mm3 = max(1e-9, abs(float(props.Mass())))
    vol_m3 = vol_mm3 * 1e-9
    mass_kg = vol_m3 * float(density_kg_m3)

    com_pt = props.CentreOfMass()
    com_mm = np.array([com_pt.X(), com_pt.Y(), com_pt.Z()], dtype=np.float64)

    # OCCT MatrixOfInertia() is about CentreOfMass in geometric units (mm^5, assuming unit density)
    mat_occt = props.MatrixOfInertia()
    I_geom = np.array(
        [
            [mat_occt.Value(1, 1), mat_occt.Value(1, 2), mat_occt.Value(1, 3)],
            [mat_occt.Value(2, 1), mat_occt.Value(2, 2), mat_occt.Value(2, 3)],
            [mat_occt.Value(3, 1), mat_occt.Value(3, 2), mat_occt.Value(3, 3)],
        ],
        dtype=np.float64,
    )
    # Convert mm^5 * (kg/m^3) -> kg*m^2 via factor 1e-15
    I_kg_m2 = I_geom * float(density_kg_m3) * 1e-15
    # Symmetrize and guarantee positive definiteness for thin/degenerate shells
    I_kg_m2 = 0.5 * (I_kg_m2 + I_kg_m2.T)
    min_diag = max(1e-12, mass_kg * 1e-7)
    for idx in range(3):
        if I_kg_m2[idx, idx] < min_diag:
            I_kg_m2[idx, idx] = min_diag

    return {
        "volume_mm3": round(vol_mm3, 4),
        "mass_kg": mass_kg,
        "com_mm": com_mm,
        "inertia_com_kg_m2": I_kg_m2,
        "density_kg_m3": float(density_kg_m3),
    }


def _resolve_density_kg_m3(
    key: str,
    part_meta: dict[str, Any] | None,
    density_overrides: dict[str, float] | None,
) -> tuple[float, str]:
    if density_overrides and key in density_overrides:
        return float(density_overrides[key]), "custom"
    mat_id = (part_meta or {}).get("material")
    if mat_id and mat_id in MATERIAL_PRESETS:
        return float(MATERIAL_PRESETS[mat_id]["density"]) * 1000.0, mat_id
    return DEFAULT_DENSITY_KG_M3, "aluminum (default)"


def _find_loop_chain_joints(model: KinematicChainModel) -> tuple[set[int], set[int]]:
    """Identify tree joints in closed loops and which loop-cut joints belong to pure planar cycles.

    Independent open-chain branch DOFs (e.g., J2..J6 when driving J1 of a 6-axis arm) are NOT in any
    loop and must be locked by their own actuators during single-joint quasi-static Exudyn evaluation
    so the KKT Jacobian stays full-rank. Only planar loop cuts (parallel revolutes / in-plane sliders)
    carry 3 redundant out-of-plane equations and should be relaxed; spatial loops with ball joints keep
    full 3D joint constraints.
    """
    if not model.loop_joints and not model.mates:
        return set(), set()
    # Build undirected spanning-tree adjacency: cluster -> list[(neighbor, joint_idx)]
    adj: dict[str, list[tuple[str, int]]] = {}
    for j_idx, parent, child, _ in model.tree_edges:
        adj.setdefault(parent, []).append((child, j_idx))
        adj.setdefault(child, []).append((parent, j_idx))

    cluster_of = getattr(model, "cluster_of", {})

    def _path_edges(src: str, dst: str) -> list[int]:
        s = cluster_of.get(src, src)
        t = cluster_of.get(dst, dst)
        if s == t:
            return []
        visited = {s}
        queue: list[tuple[str, list[int]]] = [(s, [])]
        while queue:
            node, path = queue.pop(0)
            for nb, e_idx in adj.get(node, ()):
                if nb in visited:
                    continue
                next_path = [*path, e_idx]
                if nb == t:
                    return next_path
                visited.add(nb)
                queue.append((nb, next_path))
        return []

    def _is_planar_cycle(edge_indices: list[int]) -> bool:
        rev_axes: list[np.ndarray] = []
        sld_axes: list[np.ndarray] = []
        for e_idx in edge_indices:
            je = model.joints[e_idx]
            k = je.get("kind")
            if k == "rigid":
                continue
            if k not in ("revolute", "slider"):
                return False
            ax = _unit(np.asarray(je.get("axis") or [0.0, 0.0, 1.0], dtype=np.float64))
            if k == "revolute":
                rev_axes.append(ax)
            else:
                sld_axes.append(ax)
        if not rev_axes:
            return False
        ref = rev_axes[0]
        if any(abs(float(np.dot(a, ref))) < 0.999 for a in rev_axes[1:]):
            return False
        if any(abs(float(np.dot(s, ref))) > 0.02 for s in sld_axes):
            return False
        return True

    passive: set[int] = set(model.loop_joints)
    planar_cuts: set[int] = set()
    for l_idx in model.loop_joints:
        j = model.joints[l_idx]
        path = _path_edges(j["a"], j["b"])
        passive.update(path)
        if path and _is_planar_cycle([*path, l_idx]):
            planar_cuts.add(l_idx)
    for m in model.mates:
        if m.get("a") and m.get("b"):
            passive.update(_path_edges(m["a"], m["b"]))
    return passive, planar_cuts


def _solve_exudyn_pose_loads(
    assembly: dict[str, Any],
    driver_index: int,
    poses: dict[str, np.ndarray],
    mass_props: dict[str, dict[str, Any]],
    gravity_m_s2: np.ndarray,
    external_torque_nm: float = 0.0,
    loop_joints: set[int] | None = None,
    passive_joints: set[int] | None = None,
    ss_lock_axes: dict[int, np.ndarray] | None = None,
) -> dict[str, Any]:
    """Build an Exudyn multi-body DAE system at the given pose and solve exact static equilibrium loads."""
    exu.config.suppressWarnings = True
    SC = exu.SystemContainer()
    mbs = SC.AddSystem()

    o_ground = mbs.CreateGround(referencePosition=[0.0, 0.0, 0.0])
    grounds = set(assembly.get("grounded") or [])
    joints = assembly.get("joints") or []
    loop_set = loop_joints or set()
    passive_set = passive_joints if passive_joints is not None else loop_set

    # Create rigid bodies for every active non-grounded part at its current pose
    body_ids: dict[str, int] = {}
    for k in sorted(poses.keys()):
        if k in grounds:
            body_ids[k] = o_ground
            continue
        mp = mass_props.get(k)
        if mp is None:
            continue
        T = poses[k]
        R = T[:3, :3]
        p_mm = T[:3, 3]
        com_world_m = (R @ mp["com_mm"] + p_mm) * 1e-3
        # Rotate inertia tensor into world frame (since body initial rotation = I at this snapshot)
        I_world = R @ mp["inertia_com_kg_m2"] @ R.T
        I_world = 0.5 * (I_world + I_world.T)
        inertia = RigidBodyInertia(mass=mp["mass_kg"], inertiaTensor=I_world)
        body_ids[k] = mbs.CreateRigidBody(
            inertia=inertia,
            referencePosition=com_world_m.tolist(),
            gravity=gravity_m_s2.tolist(),
        )

    # Create Exudyn joints in the posed world frame; lock the driver DOF to read exact driving torque/force.
    # For closed-loop cut joints, relax redundant out-of-plane constraints (in local frame where Z = joint axis)
    # so planar 4-bar / SLA suspension loops have a full-rank KKT Jacobian without changing physical load paths.
    joint_obj_ids: dict[int, tuple[int, np.ndarray]] = {}
    eye4 = np.eye(4)

    for idx, j in enumerate(joints):
        ka, kb = j["a"], j["b"]
        if ka not in body_ids or kb not in body_ids:
            continue
        ba, bb = body_ids[ka], body_ids[kb]
        if ba == o_ground and bb == o_ground:
            continue

        Ta = poses.get(ka, eye4)
        Ra, pa_mm = Ta[:3, :3], Ta[:3, 3]
        origin_mm = np.asarray(j.get("origin") or [0.0, 0.0, 0.0], dtype=np.float64)
        axis_zero = _unit(np.asarray(j.get("axis") or [0.0, 0.0, 1.0], dtype=np.float64))
        pos_m = (Ra @ origin_mm + pa_mm) * 1e-3
        axis_world = _unit(Ra @ axis_zero)
        rot_axes = _basis_for_z_axis(axis_world)

        kind = j["kind"]
        is_driver = idx == driver_index
        is_loop_cut = idx in loop_set and not is_driver
        is_locked_actuator = (not is_driver) and (idx not in passive_set) and (kind != "rigid")
        if is_driver or kind == "rigid" or is_locked_actuator:
            # Lock all 6 axes (local Z aligned with joint axis) so TorqueLocal[2] / ForceLocal[2] is exact drive load
            # and non-driven independent branch actuators hold their posed angles statically.
            constrained = [1, 1, 1, 1, 1, 1]
        elif is_loop_cut and kind == "revolute":
            # In-plane pin closure (local X & Y translations perpendicular to revolute axis Z) eliminates 3 redundant 3D constraints
            constrained = [1, 1, 0, 0, 0, 0]
        elif is_loop_cut and kind == "slider":
            constrained = [1, 1, 0, 0, 0, 1]
        elif kind == "revolute":
            constrained = [1, 1, 1, 1, 1, 0]
        elif kind == "slider":
            constrained = [1, 1, 0, 1, 1, 1]
        elif kind == "cylindrical":
            constrained = [1, 1, 0, 1, 1, 0]
        elif kind == "ball":
            if ss_lock_axes and idx in ss_lock_axes:
                # Stabilize passive axial self-spin on Ball-Ball two-force links (`U-S` equivalence)
                axis_world = _unit(Ra @ ss_lock_axes[idx])
                rot_axes = _basis_for_z_axis(axis_world)
                constrained = [1, 1, 1, 0, 0, 1]
            else:
                constrained = [1, 1, 1, 0, 0, 0]
        elif kind == "planar":
            constrained = [0, 0, 1, 1, 1, 0]
        else:
            constrained = [1, 1, 1, 1, 1, 1]

        oid = mbs.CreateGenericJoint(
            itemNumbers=[ba, bb],
            position=pos_m.tolist(),
            rotationMatrixAxes=rot_axes,
            constrainedAxes=constrained,
        )
        joint_obj_ids[idx] = (oid, axis_world)

    # Optional external load torque applied on driver's child body about driver axis
    if abs(external_torque_nm) > 1e-12 and driver_index in joint_obj_ids:
        drv = joints[driver_index]
        _, drv_axis = joint_obj_ids[driver_index]
        target_b = body_ids.get(drv["b"])
        if target_b is not None and target_b != o_ground:
            mbs.CreateTorque(bodyNumber=target_b, loadVector=(drv_axis * external_torque_nm).tolist())

    mbs.Assemble()
    sim = exu.SimulationSettings()
    sim.solutionSettings.writeSolutionToFile = False
    sim.staticSolver.verboseMode = 0
    sim.staticSolver.newton.relativeTolerance = 1e-9
    sim.staticSolver.newton.absoluteTolerance = 1e-9
    sim.staticSolver.newton.maxIterations = 25
    mbs.SolveStatic(sim)

    if driver_index not in joint_obj_ids:
        return {"drive_torque_nmm": 0.0, "drive_force_n": 0.0, "bearing_force_n": 0.0, "bearing_moment_nmm": 0.0}

    drv_oid, _ = joint_obj_ids[driver_index]
    f_loc = np.asarray(mbs.GetObjectOutput(drv_oid, exu.OutputVariableType.ForceLocal), dtype=np.float64)
    t_loc = np.asarray(mbs.GetObjectOutput(drv_oid, exu.OutputVariableType.TorqueLocal), dtype=np.float64)

    drv_kind = joints[driver_index]["kind"]
    if drv_kind == "revolute":
        # Local Z is the revolute axis -> t_loc[2] (N*m) is the reaction torque needed to hold equilibrium
        drive_torque_nm = -float(t_loc[2])
        drive_force_n = 0.0
        bearing_force_n = float(np.linalg.norm(f_loc))
        bearing_moment_nm = float(np.linalg.norm(t_loc[:2]))
    else:
        # Slider: local Z is the slide axis -> f_loc[2] (N) is the axial driving force
        drive_torque_nm = 0.0
        drive_force_n = -float(f_loc[2])
        bearing_force_n = float(np.linalg.norm(f_loc[:2]))
        bearing_moment_nm = float(np.linalg.norm(t_loc))

    return {
        "drive_torque_nm": drive_torque_nm,
        "drive_torque_nmm": drive_torque_nm * 1000.0,
        "drive_force_n": drive_force_n,
        "bearing_force_n": bearing_force_n,
        "bearing_moment_nmm": bearing_moment_nm * 1000.0,
    }


def run_dynamics(
    shapes: dict[str, Any],
    assembly: dict[str, Any],
    joint_index: int,
    *,
    parts_meta: list[dict[str, Any]] | None = None,
    density_overrides: dict[str, float] | None = None,
    gravity_mm_s2: tuple[float, float, float] = DEFAULT_GRAVITY_MM_S2,
    rpm: float = 0.0,
    external_torque_nmm: float = 0.0,
    samples: int = 17,
    mass_props_cache: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute full-stroke Exudyn multi-body driving torque, bearing reactions, and mass properties."""
    model = KinematicChainModel(assembly, driver_index=joint_index)
    passive_joints, planar_loop_cuts = _find_loop_chain_joints(model)
    ss_lock_axes: dict[int, np.ndarray] = {}
    cluster_of = getattr(model, "cluster_of", {})
    if cluster_of:
        c_balls: dict[str, list[int]] = {}
        c_other: set[str] = set()
        for idx_j, j_item in enumerate(assembly.get("joints") or []):
            ca_id = cluster_of.get(j_item["a"])
            cb_id = cluster_of.get(j_item["b"])
            if not ca_id or not cb_id or ca_id == cb_id:
                continue
            if j_item["kind"] == "ball":
                c_balls.setdefault(ca_id, []).append(idx_j)
                c_balls.setdefault(cb_id, []).append(idx_j)
            elif j_item["kind"] != "rigid":
                c_other.update((ca_id, cb_id))
        for cid, b_idxs in c_balls.items():
            if cid != getattr(model, "ground_cluster", "") and cid not in c_other and len(b_idxs) == 2:
                j0 = assembly["joints"][b_idxs[0]]
                j1 = assembly["joints"][b_idxs[1]]
                if j0.get("origin") and j1.get("origin"):
                    d_vec = np.asarray(j1["origin"], dtype=np.float64) - np.asarray(j0["origin"], dtype=np.float64)
                    if float(np.linalg.norm(d_vec)) > 1.0:
                        ss_lock_axes[b_idxs[0]] = _unit(d_vec)
    joint = assembly["joints"][joint_index]
    unit = "deg" if joint["kind"] == "revolute" else "mm"
    lo, hi = joint.get("limits") or ((-45.0, 45.0) if unit == "deg" else (-20.0, 20.0))
    lo, hi = float(lo), float(hi)

    meta_by_key = {p["key"]: p for p in (parts_meta or []) if isinstance(p, dict) and p.get("key")}
    mass_props: dict[str, dict[str, Any]] = {}
    mass_summary: list[dict[str, Any]] = []
    for k, shp in shapes.items():
        if mass_props_cache is not None and k in mass_props_cache:
            mp = mass_props_cache[k]
            mat_source = mp.get("material_source", "aluminum (default)")
        else:
            raw = shp.wrapped if hasattr(shp, "wrapped") else shp
            rho, mat_source = _resolve_density_kg_m3(k, meta_by_key.get(k), density_overrides)
            mp = compute_brep_mass_properties(raw, rho)
            mp["material_source"] = mat_source
            if mass_props_cache is not None:
                mass_props_cache[k] = mp
        mass_props[k] = mp
        mass_summary.append(
            {
                "key": k,
                "mass_kg": round(mp["mass_kg"], 6),
                "volume_mm3": mp["volume_mm3"],
                "density_kg_m3": mp["density_kg_m3"],
                "material_source": mat_source,
                "com_mm": [round(float(x), 4) for x in mp["com_mm"]],
            }
        )

    gravity_m_s2 = np.asarray(gravity_mm_s2, dtype=np.float64) * 1e-3
    omega_rad_s = (float(rpm) * 2.0 * pi / 60.0) if rpm else 0.0
    ext_torque_nm = float(external_torque_nmm) * 1e-3

    n_samples = max(3, min(int(samples), 61))
    values = np.linspace(lo, hi, n_samples).tolist()
    curve: list[dict[str, Any]] = []
    guess: np.ndarray | None = None

    peak_torque_nmm = 0.0
    peak_torque_at = lo
    peak_force_n = 0.0
    peak_force_at = lo
    peak_bearing_n = 0.0
    peak_bearing_at = lo

    for val in values:
        try:
            sol = model.solve(float(val), initial_guess=guess, ignore_limits=joint.get("limits") is None)
            guess = sol["q_free"]
        except ValueError:
            continue
        loads = _solve_exudyn_pose_loads(
            assembly,
            joint_index,
            sol["poses"],
            mass_props,
            gravity_m_s2,
            external_torque_nm=ext_torque_nm,
            loop_joints=planar_loop_cuts,
            passive_joints=passive_joints,
            ss_lock_axes=ss_lock_axes,
        )
        # Power estimate at constant operating RPM: P = |tau| * |omega|
        power_w = abs(loads["drive_torque_nm"]) * abs(omega_rad_s) if joint["kind"] == "revolute" else 0.0

        t_nmm = loads["drive_torque_nmm"]
        f_n = loads["drive_force_n"]
        b_n = loads["bearing_force_n"]
        if abs(t_nmm) >= abs(peak_torque_nmm):
            peak_torque_nmm = t_nmm
            peak_torque_at = float(val)
        if abs(f_n) >= abs(peak_force_n):
            peak_force_n = f_n
            peak_force_at = float(val)
        if b_n >= peak_bearing_n:
            peak_bearing_n = b_n
            peak_bearing_at = float(val)

        curve.append(
            {
                "value": round(float(val), 4),
                "drive_torque_nmm": round(t_nmm, 4),
                "drive_torque_nm": round(loads["drive_torque_nm"], 6),
                "drive_force_n": round(f_n, 4),
                "bearing_force_n": round(b_n, 4),
                "bearing_moment_nmm": round(loads["bearing_moment_nmm"], 4),
                "power_w": round(power_w, 4),
            }
        )

    # Estimate static equilibrium angle (zero crossing of drive torque/force)
    eq_angles: list[float] = []
    key_metric = "drive_torque_nmm" if joint["kind"] == "revolute" else "drive_force_n"
    for i in range(len(curve) - 1):
        y0, y1 = curve[i][key_metric], curve[i + 1][key_metric]
        if y0 == 0.0:
            eq_angles.append(curve[i]["value"])
        elif (y0 < 0 < y1) or (y1 < 0 < y0):
            frac = abs(y0) / (abs(y0) + abs(y1))
            eq_angles.append(round(curve[i]["value"] + frac * (curve[i + 1]["value"] - curve[i]["value"]), 3))

    return {
        "solver": "exudyn",
        "exudyn_version": getattr(exu, "__version__", "1.14"),
        "joint": joint_index,
        "kind": joint["kind"],
        "label": joint.get("label") or f"#{joint_index}",
        "limits": [lo, hi],
        "unit": unit,
        "peak_torque_nmm": round(peak_torque_nmm, 4),
        "peak_torque_nm": round(peak_torque_nmm * 1e-3, 6),
        "peak_torque_at": round(peak_torque_at, 4),
        "peak_force_n": round(peak_force_n, 4),
        "peak_force_at": round(peak_force_at, 4),
        "peak_bearing_force_n": round(peak_bearing_n, 4),
        "peak_bearing_at": round(peak_bearing_at, 4),
        "peak_power_w": round(max((c["power_w"] for c in curve), default=0.0), 4),
        "equilibrium_positions": eq_angles,
        "parts_mass": mass_summary,
        "curve": curve,
        "assumptions": {
            "gravity_mm_s2": [round(float(x), 3) for x in gravity_mm_s2],
            "rpm": float(rpm),
            "external_torque_nmm": float(external_torque_nmm),
            "friction": "假设运动副无摩擦（纯刚体准静态平衡）",
            "density_note": "各零件质量与惯量由 OCCT B-Rep 实体与材料密度精确积分得出；未指定材质默认铝合金 2700 kg/m³。",
        },
        "angle_rad_sample": round(radians(peak_torque_at), 6) if unit == "deg" else None,
    }
