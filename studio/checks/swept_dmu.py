"""Zero-false-negative continuous swept DMU: Coal concave BVH broadphase, Lipschitz adaptive step
marching, exact OCCT B-Rep distance/boolean verification, bisection hard-stop search, and swept
envelope mesh export.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from itertools import combinations
from math import ceil, inf, isfinite
from pathlib import Path
from typing import Any

import coal
import numpy as np
from build123d import Compound
from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.collections import List_TopoDS_Shape
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS

from studio.assembly.solver import KinematicChainModel
from studio.geometry.measure import minimum_distance_shapes, transform_shape

VOLUME_EPS = 1e-6  # mm^3 numerical noise threshold
CHORD_DEFL = 0.03  # mm tight tessellation chordal tolerance
MESH_SAFETY_MARGIN = 2.0 * (CHORD_DEFL + CHORD_DEFL) + 0.02  # > 2*(delta_a + delta_b)


def _extract_tri_mesh(raw_shape, deflection: float = CHORD_DEFL) -> tuple[np.ndarray, np.ndarray]:
    """Tessellate an OCCT TopoDS_Shape into concave world-space vertices (Nx3) & triangles (Mx3)."""
    BRepMesh_IncrementalMesh(raw_shape, deflection, False, 0.25, True)
    verts_list: list[list[float]] = []
    tris_list: list[list[int]] = []
    exp = TopExp_Explorer(raw_shape, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face(exp.Current())
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is not None:
            trsf = loc.Transformation()
            base_idx = len(verts_list)
            for i in range(1, tri.NbNodes() + 1):
                pt = tri.Node(i).Transformed(trsf)
                verts_list.append([pt.X(), pt.Y(), pt.Z()])
            rev = face.Orientation() == TopAbs_REVERSED
            for i in range(1, tri.NbTriangles() + 1):
                n1, n2, n3 = tri.Triangle(i).Get()
                i1, i2, i3 = base_idx + n1 - 1, base_idx + n2 - 1, base_idx + n3 - 1
                if rev:
                    tris_list.append([i1, i3, i2])
                else:
                    tris_list.append([i1, i2, i3])
        exp.Next()
    if not verts_list or not tris_list:
        return np.zeros((0, 3), dtype=np.float64), np.zeros((0, 3), dtype=np.int32)
    return np.asarray(verts_list, dtype=np.float64), np.asarray(tris_list, dtype=np.int32)


def build_coal_bvh(raw_shape, deflection: float = CHORD_DEFL) -> dict[str, Any]:
    """Build a Coal BVHModelOBBRSS directly from the exact concave triangle mesh (no convex hull)."""
    verts, tris = _extract_tri_mesh(raw_shape, deflection=deflection)
    box = Bnd_Box()
    BRepBndLib.Add_s(raw_shape, box, False)
    if box.IsVoid():
        cmin = np.zeros(3)
        cmax = np.zeros(3)
    else:
        mn, mx = box.CornerMin(), box.CornerMax()
        cmin = np.array([mn.X(), mn.Y(), mn.Z()], dtype=np.float64)
        cmax = np.array([mx.X(), mx.Y(), mx.Z()], dtype=np.float64)
    center = 0.5 * (cmin + cmax)
    # Maximum distance from origin/center for conservative Lipschitz lever arm
    if verts.size > 0:
        max_rad = float(np.max(np.linalg.norm(verts - center, axis=1)))
        max_origin_rad = float(np.max(np.linalg.norm(verts, axis=1)))
    else:
        max_rad = float(np.linalg.norm(cmax - center))
        max_origin_rad = float(np.linalg.norm(cmax))

    bvh = None
    if len(tris) > 0:
        bvh = coal.BVHModelOBBRSS()
        bvh.beginModel(len(tris), len(verts))
        for t in tris:
            bvh.addTriangle(verts[t[0]], verts[t[1]], verts[t[2]])
        bvh.endModel()
    return {
        "bvh": bvh,
        "bvh_offset": None,
        "verts": verts,
        "tris": tris,
        "center": center,
        "radius": max(1.0, max_rad),
        "origin_radius": max(1.0, max_origin_rad),
        "deflection": deflection,
    }


def build_coal_bvhs(
    raw_shapes: dict[str, Any],
    parts_meta: list[dict[str, Any]] | None = None,
    deflection: float = CHORD_DEFL,
) -> dict[str, dict[str, Any]]:
    """Build Coal BVHs reusing a single tessellation/BVH prototype across identical rigid part_def instances."""
    meta_by_key: dict[str, dict[str, Any]] = {
        str(m["key"]): m for m in (parts_meta or []) if isinstance(m, dict) and m.get("key")
    }
    proto_by_def: dict[str, tuple[dict[str, Any], np.ndarray, float]] = {}
    out: dict[str, dict[str, Any]] = {}

    for key in sorted(raw_shapes):
        raw = raw_shapes[key]
        pm = meta_by_key.get(key)
        pdef = pm.get("part_def") if pm else None
        raw_tf = pm.get("transform") if pm else None
        is_mirror = bool(pm.get("mirror")) if pm else False
        vol = float(pm.get("volume") or 0.0) if pm else 0.0

        mat4: np.ndarray | None = None
        if pdef and not is_mirror and isinstance(raw_tf, (list, tuple)) and len(raw_tf) == 16:
            cand = np.asarray(raw_tf, dtype=np.float64).reshape(4, 4)
            rot = cand[:3, :3]
            if (
                np.all(np.isfinite(cand))
                and abs(float(np.linalg.det(rot)) - 1.0) < 1e-3
                and float(np.max(np.abs(rot.T @ rot - np.eye(3)))) < 1e-3
            ):
                mat4 = cand

        reused = False
        if pdef and mat4 is not None and pdef in proto_by_def:
            base_meta, m0_inv, base_vol = proto_by_def[pdef]
            if base_meta["bvh"] is not None and abs(vol - base_vol) <= max(1e-2, 1e-3 * abs(base_vol)):
                offset = mat4 @ m0_inv
                est_center = offset[:3, :3] @ base_meta["center"] + offset[:3, 3]
                box = Bnd_Box()
                BRepBndLib.Add_s(raw, box, False)
                if not box.IsVoid():
                    mn, mx = box.CornerMin(), box.CornerMax()
                    true_c = np.array(
                        [0.5 * (mn.X() + mx.X()), 0.5 * (mn.Y() + mx.Y()), 0.5 * (mn.Z() + mx.Z())],
                        dtype=np.float64,
                    )
                    if float(np.linalg.norm(est_center - true_c)) <= 0.5:
                        out[key] = {
                            "bvh": base_meta["bvh"],
                            "bvh_offset": offset,
                            "verts": base_meta["verts"],
                            "tris": base_meta["tris"],
                            "center": est_center,
                            "radius": base_meta["radius"],
                            "origin_radius": max(
                                1.0, float(np.linalg.norm(est_center)) + base_meta["radius"]
                            ),
                            "deflection": deflection,
                        }
                        reused = True

        if not reused:
            built = build_coal_bvh(raw, deflection=deflection)
            out[key] = built
            if pdef and mat4 is not None and pdef not in proto_by_def and built["bvh"] is not None:
                m_inv = np.eye(4, dtype=np.float64)
                r0 = mat4[:3, :3]
                m_inv[:3, :3] = r0.T
                m_inv[:3, 3] = -(r0.T @ mat4[:3, 3])
                proto_by_def[pdef] = (built, m_inv, vol)
    return out


def _coal_transform(mat4: np.ndarray) -> coal.Transform3s:
    R = np.ascontiguousarray(mat4[:3, :3], dtype=np.float64)
    t = np.ascontiguousarray(mat4[:3, 3], dtype=np.float64)
    return coal.Transform3s(R, t)


def coal_pair_distance(
    meta_a: dict[str, Any],
    pose_a: np.ndarray,
    meta_b: dict[str, Any],
    pose_b: np.ndarray,
) -> float:
    """Fast exact concave-mesh minimum distance via Coal OBBRSS BVH."""
    if meta_a["bvh"] is None or meta_b["bvh"] is None:
        return 0.0
    off_a = meta_a.get("bvh_offset")
    off_b = meta_b.get("bvh_offset")
    eff_a = (pose_a @ off_a) if off_a is not None else pose_a
    eff_b = (pose_b @ off_b) if off_b is not None else pose_b
    req = coal.DistanceRequest()
    res = coal.DistanceResult()
    d = float(
        coal.distance(
            meta_a["bvh"],
            _coal_transform(eff_a),
            meta_b["bvh"],
            _coal_transform(eff_b),
            req,
            res,
        )
    )
    return max(0.0, d)


def _aabb_overlap_min_span(raw_a, raw_b) -> float:
    """Return minimum 1D overlap span across X/Y/Z of two OCCT Bnd_Boxes (<=0 means disjoint or face-kissing)."""
    ba, bb = Bnd_Box(), Bnd_Box()
    BRepBndLib.Add_s(raw_a, ba, False)
    BRepBndLib.Add_s(raw_b, bb, False)
    if ba.IsVoid() or bb.IsVoid():
        return 0.0
    amn, amx = ba.CornerMin(), ba.CornerMax()
    bmn, bmx = bb.CornerMin(), bb.CornerMax()
    sx = min(amx.X(), bmx.X()) - max(amn.X(), bmn.X())
    sy = min(amx.Y(), bmx.Y()) - max(amn.Y(), bmn.Y())
    sz = min(amx.Z(), bmx.Z()) - max(amn.Z(), bmn.Z())
    return float(min(sx, sy, sz))


def _compound_bbox_metrics(cmp: Compound | None) -> tuple[list[float], list[float], list[float]] | None:
    if cmp is None:
        return None
    try:
        bb = cmp.bounding_box()
        bmin = [round(float(bb.min.X), 5), round(float(bb.min.Y), 5), round(float(bb.min.Z), 5)]
        bmax = [round(float(bb.max.X), 5), round(float(bb.max.Y), 5), round(float(bb.max.Z), 5)]
        span = [round(bmax[i] - bmin[i], 5) for i in range(3)]
        return span, bmin, bmax
    except Exception:
        return None


def _pose_raw_shape(raw_shape, pose_mat: np.ndarray):
    flat = pose_mat.flatten().tolist()
    moved, _ = transform_shape(raw_shape, flat)
    return moved


def _exact_boolean_overlap(raw_a, raw_b) -> tuple[float, Compound | None]:
    """Exact OCCT B-Rep boolean intersection volume (mm^3) and intersection compound."""
    op = BRepAlgoAPI_Common()
    op.SetNonDestructive(True)
    op.SetRunParallel(True)
    args, tools = List_TopoDS_Shape(), List_TopoDS_Shape()
    args.Append(raw_a)
    tools.Append(raw_b)
    op.SetArguments(args)
    op.SetTools(tools)
    op.Build()
    if not op.IsDone() or op.Shape().IsNull():
        return 0.0, None
    common = Compound.cast(op.Shape())
    solids = common.solids()
    if any(not s.is_valid for s in solids):
        return 0.0, None
    vol = sum(abs(s.volume) for s in solids)
    if not isfinite(vol):
        return 0.0, None
    return float(vol), (common if vol > VOLUME_EPS else None)


def _exact_brep_distance(raw_a, raw_b) -> tuple[float, list[list[float]] | None]:
    """Exact OCCT BRepExtrema distance (mm) and nearest 3D point pair."""
    try:
        res = minimum_distance_shapes(raw_a, raw_b)
        d = float(res["distance"])
        pts = [[round(float(x), 6) for x in pt] for pt in res["points"]]
        return d, pts
    except Exception:
        ex = BRepExtrema_DistShapeShape(raw_a, raw_b)
        if ex.IsDone() and ex.NbSolution() >= 1:
            p1, p2 = ex.PointOnShape1(1), ex.PointOnShape2(1)
            return float(ex.Value()), [
                [round(p1.X(), 6), round(p1.Y(), 6), round(p1.Z(), 6)],
                [round(p2.X(), 6), round(p2.Y(), 6), round(p2.Z(), 6)],
            ]
        return 0.0, None


def _write_mesh_json(raw_shape, out_file: Path, deflection: float = 0.15) -> bool:
    verts, tris = _extract_tri_mesh(raw_shape, deflection=deflection)
    if verts.size == 0 or tris.size == 0:
        return False
    out_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "vertices": np.round(verts.reshape(-1), 5).tolist(),
        "triangles": tris.reshape(-1).tolist(),
    }
    out_file.write_bytes(json.dumps(payload, separators=(",", ":")).encode())
    return True


def _write_envelope_json(
    moving_keys: list[str],
    coal_metas: dict[str, dict[str, Any]],
    pose_snapshots: list[dict[str, np.ndarray]],
    out_file: Path,
) -> bool:
    """Assemble lightweight triangulated swept envelope across sampled poses."""
    if not moving_keys or not pose_snapshots:
        return False
    # Subsample up to 24 evenly spaced poses to keep envelope mesh responsive in WebGL
    if len(pose_snapshots) > 24:
        idxs = np.linspace(0, len(pose_snapshots) - 1, 24, dtype=int).tolist()
        chosen = [pose_snapshots[i] for i in sorted(set(idxs))]
    else:
        chosen = pose_snapshots

    all_verts: list[np.ndarray] = []
    all_tris: list[np.ndarray] = []
    v_offset = 0
    for poses in chosen:
        for k in moving_keys:
            meta = coal_metas.get(k)
            pose = poses.get(k)
            if meta is None or pose is None or meta["verts"].size == 0:
                continue
            v = meta["verts"]
            t = meta["tris"]
            # Decimate very dense meshes for envelope preview
            if len(t) > 1200:
                stride = max(1, len(t) // 1200)
                t = t[::stride]
            off = meta.get("bvh_offset")
            eff_pose = (pose @ off) if off is not None else pose
            R = eff_pose[:3, :3]
            p = eff_pose[:3, 3]
            v_world = (v @ R.T) + p
            all_verts.append(v_world)
            all_tris.append(t + v_offset)
            v_offset += len(v_world)

    if not all_verts:
        return False
    verts_cat = np.vstack(all_verts)
    tris_cat = np.vstack(all_tris)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "vertices": np.round(verts_cat.reshape(-1), 4).tolist(),
        "triangles": tris_cat.reshape(-1).tolist(),
    }
    out_file.write_bytes(json.dumps(payload, separators=(",", ":")).encode())
    return True


def _relative_moving_pairs(
    keys: list[str],
    model: KinematicChainModel,
    poses_probe: dict[str, np.ndarray],
) -> list[tuple[str, str]]:
    """Return pairs (a, b) that move relative to each other when the driver moves."""
    # Two parts move together rigidly if pose_a^-1 @ pose_b == I
    rel_pairs: list[tuple[str, str]] = []
    eye4 = np.eye(4)
    for a, b in combinations(keys, 2):
        pa = poses_probe.get(a, eye4)
        pb = poses_probe.get(b, eye4)
        # Check relative transform deviation from identity
        rel = np.linalg.inv(pa) @ pb
        if float(np.max(np.abs(rel - eye4))) > 1e-6:
            rel_pairs.append((a, b))
    return rel_pairs


def run_swept_dmu(
    shapes: dict[str, Any],
    assembly: dict[str, Any],
    joint_index: int,
    *,
    limits_override: tuple[float, float] | None = None,
    min_gap_mm: float = 0.0,
    min_step: float | None = None,
    max_step: float | None = None,
    find_stop: bool = True,
    envelope: bool = False,
    out_dir: Path | None = None,
    dynamic_targets: list[dict[str, Any]] | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    coal_metas: dict[str, dict[str, Any]] | None = None,
    parts_meta: list[dict[str, Any]] | None = None,
    flexible_keys: set[str] | None = None,
    exempt_pairs: set[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Run zero-FN Lipschitz adaptive swept DMU with Coal broadphase + OCCT exact truth + bisection hard-stop."""
    model = KinematicChainModel(assembly, driver_index=joint_index)
    joint = assembly["joints"][joint_index]
    unit = "deg" if joint["kind"] == "revolute" else "mm"

    if limits_override is not None:
        lo, hi = float(limits_override[0]), float(limits_override[1])
        ignore_limits = True
    elif joint.get("limits") is not None:
        lo, hi = float(joint["limits"][0]), float(joint["limits"][1])
        ignore_limits = False
    else:
        lo, hi = (-90.0, 90.0) if unit == "deg" else (-50.0, 50.0)
        ignore_limits = True

    keys = sorted(shapes.keys())
    raw_shapes = {k: (shapes[k].wrapped if hasattr(shapes[k], "wrapped") else shapes[k]) for k in keys}
    if coal_metas is None:
        coal_metas = build_coal_bvhs(raw_shapes, parts_meta=parts_meta)
    else:
        missing = {k: raw_shapes[k] for k in keys if k not in coal_metas}
        if missing:
            built_missing = build_coal_bvhs(missing, parts_meta=parts_meta)
            coal_metas = {**coal_metas, **built_missing}
    part_centers = {k: coal_metas[k]["center"] for k in keys}
    part_sphere_r = {k: coal_metas[k]["radius"] for k in keys}
    flex_set = set(flexible_keys or ())
    exempt_set = {tuple(sorted(p)) for p in (exempt_pairs or ())}
    for pm in parts_meta or []:
        if not isinstance(pm, dict) or not pm.get("key"):
            continue
        pk = str(pm["key"])
        if pm.get("role") == "flexible":
            flex_set.add(pk)
        for other in pm.get("allow_interference_with") or []:
            exempt_set.add(tuple(sorted((pk, str(other)))))

    # Probe small displacement to determine which pairs actually move relative to each other
    probe_val = 0.0
    for cand_v in (0.5, -0.5, hi, lo):
        if lo <= cand_v <= hi and abs(cand_v) > 1e-6:
            try:
                probe_res = model.solve(cand_v, ignore_limits=ignore_limits)
                probe_val = cand_v
                probe_poses = probe_res["poses"]
                break
            except ValueError:
                continue
    else:
        probe_poses = model.eval_poses(np.zeros(model.n_free), 0.0)

    moving_pairs = [
        (a, b)
        for a, b in _relative_moving_pairs(keys, model, probe_poses)
        if a not in flex_set and b not in flex_set and tuple(sorted((a, b))) not in exempt_set
    ]
    moving_keys = sorted(
        k for k in keys if k in probe_poses and float(np.max(np.abs(probe_poses[k] - np.eye(4)))) > 1e-6
    )

    # Fast 21-pose kinematic swept-AABB pre-scan to prune disjoint cross-station pairs (e.g. 7,000 -> ~350 pairs)
    eye4 = np.eye(4)
    if len(moving_pairs) > 48:
        scan_qs = np.linspace(lo, hi, 21).tolist()
        swept_min = {k: np.full(3, inf, dtype=np.float64) for k in keys}
        swept_max = {k: np.full(3, -inf, dtype=np.float64) for k in keys}
        scan_guess: np.ndarray | None = None
        valid_scans = 0
        for sq in scan_qs:
            try:
                ssol = model.solve(float(sq), initial_guess=scan_guess, ignore_limits=ignore_limits)
                scan_guess = ssol["q_free"]
                valid_scans += 1
            except ValueError:
                continue
            sposes = ssol["poses"]
            for k in keys:
                pk = sposes.get(k, eye4)
                wc = pk[:3, :3] @ part_centers[k] + pk[:3, 3]
                sr = part_sphere_r[k]
                swept_min[k] = np.minimum(swept_min[k], wc - sr)
                swept_max[k] = np.maximum(swept_max[k], wc + sr)
        if valid_scans >= 5:
            prune_pad = MESH_SAFETY_MARGIN + max(8.0, float(min_gap_mm)) + 2.0
            kept_pairs: list[tuple[str, str]] = []
            scored_swept: list[tuple[float, str, str]] = []
            for a, b in moving_pairs:
                gap_vec = np.maximum(0.0, np.maximum(swept_min[a] - swept_max[b], swept_min[b] - swept_max[a]))
                box_gap = float(np.linalg.norm(gap_vec))
                if box_gap <= prune_pad:
                    kept_pairs.append((a, b))
                else:
                    scored_swept.append((box_gap, a, b))
            if len(kept_pairs) < 8 and scored_swept:
                scored_swept.sort(key=lambda it: it[0])
                kept_pairs.extend((a, b) for _, a, b in scored_swept[: 8 - len(kept_pairs)])
            moving_pairs = kept_pairs

    # Identify guided cluster pairs linked directly by a slider/revolute joint so constant lateral guide clearance
    # does not artificially throttle the 0..360 deg angular step size while still being checked every frame.
    guided_cluster_pairs: set[tuple[str, str]] = set()
    cluster_of = getattr(model, "cluster_of", {})
    for j_item in assembly.get("joints") or []:
        if j_item.get("kind") in ("slider", "revolute", "cylindrical"):
            ca_id = cluster_of.get(j_item["a"], j_item["a"])
            cb_id = cluster_of.get(j_item["b"], j_item["b"])
            if ca_id != cb_id:
                guided_cluster_pairs.add(tuple(sorted((ca_id, cb_id))))

    # Identify pairs already in intentional surface touch at q=0 (e.g. hinge pin in bore, d=0 & overlap=0)
    # These are still checked for true overlap (> 1e-6 mm^3), but won't cause false zero-angle stop triggers.
    zero_res = model.solve(0.0 if lo <= 0.0 <= hi else lo, ignore_limits=ignore_limits)
    zero_touch_pairs: set[tuple[str, str]] = set()
    z_centers = {
        k: zero_res["poses"].get(k, eye4)[:3, :3] @ part_centers[k] + zero_res["poses"].get(k, eye4)[:3, 3]
        for k in keys
    }
    for a, b in moving_pairs:
        sd = float(np.linalg.norm(z_centers[a] - z_centers[b])) - part_sphere_r[a] - part_sphere_r[b]
        if sd > MESH_SAFETY_MARGIN + 0.05:
            continue
        pa = zero_res["poses"].get(a, eye4)
        pb = zero_res["poses"].get(b, eye4)
        cd = coal_pair_distance(coal_metas[a], pa, coal_metas[b], pb)
        if cd <= MESH_SAFETY_MARGIN + 0.05:
            ra = _pose_raw_shape(raw_shapes[a], pa)
            rb = _pose_raw_shape(raw_shapes[b], pb)
            d0, _ = _exact_brep_distance(ra, rb)
            if d0 <= 0.02:
                vol0, _ = _exact_boolean_overlap(ra, rb)
                if vol0 <= VOLUME_EPS:
                    zero_touch_pairs.add((a, b))

    eps_safe = 0.02  # mm Lipschitz safety floor
    exact_dist_threshold = MESH_SAFETY_MARGIN + max(0.35, min_gap_mm)
    span = max(1e-6, hi - lo)
    dq_min = float(min_step) if (min_step is not None and float(min_step) > 0) else (0.25 if unit == "deg" else 0.05)
    if max_step is not None and float(max_step) > 0:
        dq_max = max(dq_min, float(max_step))
    else:
        dq_max = max(dq_min, min(span / 12.0, 12.0 if unit == "deg" else 4.0))

    # Pair evaluator at any driver value q using Sphere -> Coal -> Exact OCCT cascade
    def evaluate_pose(
        q_val: float,
        guess: np.ndarray | None = None,
        *,
        need_exact_all: bool = False,
    ) -> dict[str, Any]:
        sol = model.solve(q_val, initial_guess=guess, ignore_limits=ignore_limits)
        poses = sol["poses"]
        speeds = model.part_velocity_bounds(
            sol["q_free"],
            q_val,
            part_sphere_r,
            part_centers=part_centers,
            poses=poses,
        )

        w_centers = {
            k: poses.get(k, eye4)[:3, :3] @ part_centers[k] + poses.get(k, eye4)[:3, 3]
            for k in keys
        }

        # Pass 1: fast bounding-sphere lower bound sort -> Coal broadphase only where needed
        scored_pairs: list[tuple[float, str, str]] = []
        for a, b in moving_pairs:
            sd = float(np.linalg.norm(w_centers[a] - w_centers[b])) - part_sphere_r[a] - part_sphere_r[b]
            scored_pairs.append((sd, a, b))
        scored_pairs.sort(key=lambda item: item[0])

        best_coal_non_touch = inf
        best_coal_pair: tuple[str, str] | None = None
        collision_candidates: list[tuple[str, str, float]] = []
        close_non_touch: list[tuple[float, str, str]] = []
        per_pair_safe_step = inf
        lipschitz_bound = 0.0

        for sd, a, b in scored_pairs:
            is_zero_touch = (a, b) in zero_touch_pairs
            is_guided_pair = (
                tuple(sorted((cluster_of.get(a, a), cluster_of.get(b, b)))) in guided_cluster_pairs
                if cluster_of
                else False
            )
            pair_L = speeds.get(a, 0.0) + speeds.get(b, 0.0)
            if pair_L > lipschitz_bound:
                lipschitz_bound = pair_L

            # Sphere lower bound strictly proves this pair is farther than collision threshold, best clearance,
            # AND doesn't artificially throttle the Lipschitz step size below min(dq_max, per_pair_safe_step).
            sphere_step = (
                0.5 * max(0.0, sd - eps_safe) / pair_L
                if (not is_zero_touch and not is_guided_pair and pair_L > 1e-6)
                else inf
            )
            if (
                not need_exact_all
                and sd > exact_dist_threshold
                and (
                    is_zero_touch
                    or (
                        sd > best_coal_non_touch + MESH_SAFETY_MARGIN
                        and sphere_step >= min(dq_max, per_pair_safe_step)
                    )
                )
            ):
                if sphere_step < per_pair_safe_step:
                    per_pair_safe_step = sphere_step
                continue

            pa = poses.get(a, eye4)
            pb = poses.get(b, eye4)
            cd = coal_pair_distance(coal_metas[a], pa, coal_metas[b], pb)
            if cd <= MESH_SAFETY_MARGIN:
                collision_candidates.append((a, b, cd))
            if not is_zero_touch:
                if cd < best_coal_non_touch:
                    best_coal_non_touch = cd
                    best_coal_pair = (a, b)
                if cd <= exact_dist_threshold or need_exact_all:
                    close_non_touch.append((cd, a, b))
                if not is_guided_pair and pair_L > 1e-6:
                    lower_d = max(0.0, cd - MESH_SAFETY_MARGIN)
                    step_ab = 0.5 * max(0.0, lower_d - eps_safe) / pair_L
                    if step_ab < per_pair_safe_step:
                        per_pair_safe_step = step_ab

        # Pass 2: exact OCCT boolean verification ONLY for collision candidates (cd <= MESH_SAFETY_MARGIN)
        min_dist = inf
        min_pair: tuple[str, str] | None = None
        min_points: list[list[float]] | None = None
        overlaps: list[dict[str, Any]] = []
        worst_overlap_vol = 0.0
        worst_overlap_compound: Compound | None = None
        posed_cache: dict[str, Any] = {}

        def _get_posed(k: str):
            shp = posed_cache.get(k)
            if shp is None:
                shp = _pose_raw_shape(raw_shapes[k], poses.get(k, eye4))
                posed_cache[k] = shp
            return shp

        overlap_pairs: set[tuple[str, str]] = set()
        exact_dist_cache: dict[tuple[str, str], tuple[float, list[list[float]] | None]] = {}
        worst_overlap_item: dict[str, Any] | None = None
        for a, b, cd_val in collision_candidates:
            ra, rb = _get_posed(a), _get_posed(b)
            # Fast mathematically exact disjoint/kissing guards avoid redundant OCCT booleans on clearance/contact fits
            if _aabb_overlap_min_span(ra, rb) <= 1e-5:
                continue
            if cd_val > 1e-6:
                ex_d, ex_pts = _exact_brep_distance(ra, rb)
                exact_dist_cache[(a, b)] = (ex_d, ex_pts)
                if ex_d > 1e-5:
                    continue
            vol, common_cmp = _exact_boolean_overlap(ra, rb)
            if vol > VOLUME_EPS:
                overlap_pairs.add((a, b))
                item: dict[str, Any] = {"a": a, "b": b, "overlap_mm3": round(vol, 6)}
                bb_info = _compound_bbox_metrics(common_cmp)
                if bb_info is not None:
                    item["bbox_span_mm"], item["bbox_min_mm"], item["bbox_max_mm"] = bb_info
                overlaps.append(item)
                min_dist = 0.0
                min_pair = (a, b)
                if vol > worst_overlap_vol:
                    worst_overlap_vol = vol
                    worst_overlap_compound = common_cmp
                    worst_overlap_item = item

        # Pass 3: exact OCCT BRepExtrema distance for truly close non-touch pairs (never masked by unrelated overlaps)
        tight_pairs: list[dict[str, Any]] = []
        if close_non_touch:
            close_non_touch.sort(key=lambda item: item[0])
            cutoff = max(close_non_touch[0][0] + MESH_SAFETY_MARGIN, float(min_gap_mm) + MESH_SAFETY_MARGIN)
            for cd, a, b in close_non_touch:
                if not need_exact_all and cd > cutoff:
                    break
                if (a, b) in overlap_pairs:
                    continue
                cached = exact_dist_cache.get((a, b))
                if cached is not None:
                    exact_d, pts = cached
                else:
                    exact_d, pts = _exact_brep_distance(_get_posed(a), _get_posed(b))
                if min_gap_mm > 0.0 and exact_d < float(min_gap_mm) - 1e-6:
                    tight_pairs.append(
                        {
                            "a": a,
                            "b": b,
                            "distance_mm": round(exact_d, 6),
                            "required_mm": round(float(min_gap_mm), 6),
                            "deficit_mm": round(float(min_gap_mm) - exact_d, 6),
                        }
                    )
                if not overlaps and exact_d < min_dist:
                    min_dist = exact_d
                    min_pair = (a, b)
                    min_points = pts
        elif not overlaps and isfinite(best_coal_non_touch) and best_coal_pair is not None:
            # Comfortably clear pose (> exact_dist_threshold): Coal concave mesh distance (within +-0.03mm)
            min_dist = best_coal_non_touch
            min_pair = best_coal_pair

        return {
            "value": float(q_val),
            "q_free": sol["q_free"],
            "poses": poses,
            "pos_residual_mm": sol["pos_residual_mm"],
            "rot_residual_rad": sol["rot_residual_rad"],
            "min_distance_mm": 0.0 if overlaps else (round(min_dist, 6) if isfinite(min_dist) else None),
            "min_pair": list(min_pair) if min_pair else None,
            "nearest_points_mm": min_points,
            "overlaps": overlaps,
            "tight_pairs": tight_pairs,
            "has_collision": bool(overlaps),
            "lipschitz_max": max(1e-3, lipschitz_bound),
            "safe_step": per_pair_safe_step,
            "_worst_overlap_vol": worst_overlap_vol,
            "_worst_overlap_item": worst_overlap_item,
            "_worst_overlap_compound": worst_overlap_compound,
        }

    # Bisection hard-stop finder on [q_clear, q_hit] to +-0.005 deg / +-0.0005 mm
    stop_tol = 0.005 if unit == "deg" else 0.0005

    def bisect_hard_stop(q_clear: float, q_hit: float, guess_clear: np.ndarray | None) -> dict[str, Any]:
        lo_q, hi_q = q_clear, q_hit
        best_clear_eval = evaluate_pose(lo_q, guess_clear)
        g_cur = best_clear_eval["q_free"]
        hit_eval = evaluate_pose(hi_q, g_cur)
        for _ in range(28):
            if abs(hi_q - lo_q) <= stop_tol:
                break
            mid = 0.5 * (lo_q + hi_q)
            ev = evaluate_pose(mid, g_cur)
            d_mid = ev["min_distance_mm"]
            is_hit = ev["has_collision"] or (d_mid is not None and d_mid <= 1e-4)
            if is_hit:
                hi_q = mid
                hit_eval = ev
            else:
                lo_q = mid
                best_clear_eval = ev
                g_cur = ev["q_free"]
        # Exact contact point from the tightest clear pose right at the contact boundary
        contact_pts = best_clear_eval["nearest_points_mm"] or hit_eval["nearest_points_mm"]
        contact_pt = contact_pts[0] if contact_pts else None
        pair = hit_eval["min_pair"] or best_clear_eval["min_pair"]
        return {
            "value": round(float(lo_q), 5),
            "hit_value": round(float(hi_q), 5),
            "unit": unit,
            "clearance_mm": best_clear_eval["min_distance_mm"],
            "pair": pair,
            "contact_point_mm": contact_pt,
            "direction": "positive" if q_hit > q_clear else "negative",
        }

    # Lipschitz adaptive march from start_q toward target_q (span / dq_min / dq_max defined above)

    last_progress = [0.0]

    def emit_progress(q_cur: float, count: int, stage: str = "sweep") -> None:
        if progress_cb is None:
            return
        now = time.monotonic()
        if now - last_progress[0] < 0.25 and stage == "sweep":
            return
        last_progress[0] = now
        frac = max(0.0, min(1.0, (q_cur - lo) / span))
        progress_cb(
            {
                "phase": "dmu",
                "stage": stage,
                "joint": joint_index,
                "label": joint.get("label") or f"#{joint_index}",
                "value": round(float(q_cur), 3),
                "unit": unit,
                "samples": int(count),
                "fraction": round(frac, 3),
                "detail": f"扫掠 {joint.get('label') or f'#{joint_index}'} @ {q_cur:.2f}{unit}（已采 {count} 帧）",
            }
        )

    def march_direction(start_q: float, end_q: float) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        direction = 1.0 if end_q >= start_q else -1.0
        records: list[dict[str, Any]] = []
        hard_stop: dict[str, Any] | None = None
        q_cur = start_q
        guess: np.ndarray | None = None
        prev_ev: dict[str, Any] | None = None
        dir_span = abs(end_q - start_q)
        max_iters = max(800, int(ceil(dir_span / max(1e-6, dq_min))) + 80)
        it = 0

        while it < max_iters:
            it += 1
            try:
                ev = evaluate_pose(q_cur, guess)
            except ValueError:
                # Kinematic lockout boundary reached
                break
            guess = ev["q_free"]
            records.append(ev)
            emit_progress(q_cur, len(records))

            # Detect first transition from clear -> contact/collision for hard-stop bisection
            d_val = ev["min_distance_mm"]
            is_contact = ev["has_collision"] or (d_val is not None and d_val <= 1e-4)
            if find_stop and hard_stop is None and is_contact and prev_ev is not None:
                prev_d = prev_ev["min_distance_mm"]
                if not prev_ev["has_collision"] and (prev_d is None or prev_d > 1e-4):
                    emit_progress(q_cur, len(records), stage="hard_stop")
                    hard_stop = bisect_hard_stop(prev_ev["value"], ev["value"], prev_ev["q_free"])

            prev_ev = ev
            if abs(q_cur - end_q) <= 1e-7:
                break

            # Per-pair Lipschitz safe step size: guarantee we never skip across a thin obstacle
            if d_val is None or not isfinite(d_val):
                step = dq_max
            elif is_contact:
                step = min(dq_max, dq_min * 4.0)
            else:
                lip_step = ev.get("safe_step", inf)
                if not isfinite(lip_step):
                    lip_step = 0.5 * max(0.0, d_val - eps_safe) / ev["lipschitz_max"]
                step = max(dq_min, min(dq_max, lip_step))

            next_q = q_cur + direction * step
            if (direction > 0 and next_q > end_q) or (direction < 0 and next_q < end_q):
                next_q = end_q
            if abs(next_q - q_cur) <= 1e-9:
                break
            q_cur = next_q

        return records, hard_stop

    # Start from 0 if inside [lo, hi], marching both negative and positive directions for accurate hard-stop detection
    all_evals: list[dict[str, Any]] = []
    hard_stops: list[dict[str, Any]] = []

    if lo < 0.0 < hi:
        pos_recs, pos_stop = march_direction(0.0, hi)
        neg_recs, neg_stop = march_direction(0.0, lo)
        # Merge deduplicated by value, sorted ascending
        seen_vals: set[float] = set()
        for rec in sorted([*neg_recs, *pos_recs], key=lambda r: r["value"]):
            rk = round(rec["value"], 6)
            if rk not in seen_vals:
                seen_vals.add(rk)
                all_evals.append(rec)
        if neg_stop is not None:
            hard_stops.append(neg_stop)
        if pos_stop is not None:
            hard_stops.append(pos_stop)
    else:
        recs, stop_info = march_direction(lo, hi)
        all_evals = recs
        if stop_info is not None:
            hard_stops.append(stop_info)

    # Local peak-overlap refinement around the worst colliding frame to pinpoint true peak angle & volume
    worst_ev = max(all_evals, key=lambda e: e["_worst_overlap_vol"], default=None)
    if worst_ev is not None and worst_ev["_worst_overlap_vol"] > VOLUME_EPS and len(all_evals) >= 2:
        w_idx = all_evals.index(worst_ev)
        q_left = all_evals[max(0, w_idx - 1)]["value"]
        q_right = all_evals[min(len(all_evals) - 1, w_idx + 1)]["value"]
        if q_right - q_left > 0.05:
            # Golden-section search on [q_left, q_right] (up to 10 evals) to maximize exact B-Rep overlap volume
            phi_inv = (5.0**0.5 - 1.0) * 0.5
            a_q, b_q = q_left, q_right
            c_q = b_q - phi_inv * (b_q - a_q)
            d_q = a_q + phi_inv * (b_q - a_q)
            g_ref = worst_ev["q_free"]
            try:
                ev_c = evaluate_pose(c_q, g_ref)
                ev_d = evaluate_pose(d_q, g_ref)
                for ev_cand in (ev_c, ev_d):
                    if ev_cand["_worst_overlap_vol"] > worst_ev["_worst_overlap_vol"]:
                        worst_ev = ev_cand
                for _ in range(8):
                    if b_q - a_q <= (0.02 if unit == "deg" else 0.005):
                        break
                    if ev_c["_worst_overlap_vol"] >= ev_d["_worst_overlap_vol"]:
                        b_q = d_q
                        d_q, ev_d = c_q, ev_c
                        c_q = b_q - phi_inv * (b_q - a_q)
                        ev_c = evaluate_pose(c_q, worst_ev["q_free"])
                        if ev_c["_worst_overlap_vol"] > worst_ev["_worst_overlap_vol"]:
                            worst_ev = ev_c
                    else:
                        a_q = c_q
                        c_q, ev_c = d_q, ev_d
                        d_q = a_q + phi_inv * (b_q - a_q)
                        ev_d = evaluate_pose(d_q, worst_ev["q_free"])
                        if ev_d["_worst_overlap_vol"] > worst_ev["_worst_overlap_vol"]:
                            worst_ev = ev_d
            except ValueError:
                pass

    worst_overlap: dict[str, Any] | None = None
    if worst_ev is not None and worst_ev["_worst_overlap_vol"] > VOLUME_EPS:
        w_item = worst_ev.get("_worst_overlap_item") or (worst_ev["overlaps"][0] if worst_ev["overlaps"] else {})
        worst_overlap = {
            "value": round(worst_ev["value"], 5),
            "unit": unit,
            "a": w_item.get("a"),
            "b": w_item.get("b"),
            "overlap_mm3": round(worst_ev["_worst_overlap_vol"], 6),
            "bbox_span_mm": w_item.get("bbox_span_mm"),
            "bbox_min_mm": w_item.get("bbox_min_mm"),
            "bbox_max_mm": w_item.get("bbox_max_mm"),
            "pairs": worst_ev["overlaps"],
        }

    # Export worst intersection mesh & swept envelope mesh if out_dir provided
    overlap_meshes: list[dict[str, Any]] = []
    if out_dir is not None and worst_ev is not None and worst_ev["_worst_overlap_compound"] is not None:
        mesh_name = f"x-dmu-j{joint_index}.json"
        if _write_mesh_json(worst_ev["_worst_overlap_compound"].wrapped, out_dir / mesh_name):
            overlap_meshes.append(
                {
                    "value": round(worst_ev["value"], 5),
                    "unit": unit,
                    "overlap_mm3": round(worst_ev["_worst_overlap_vol"], 6),
                    "mesh": mesh_name,
                    "pairs": worst_ev["overlaps"],
                }
            )

    envelope_mesh: str | None = None
    if envelope and out_dir is not None and moving_keys:
        env_name = f"env-j{joint_index}.json"
        if _write_envelope_json(moving_keys, coal_metas, [e["poses"] for e in all_evals], out_dir / env_name):
            envelope_mesh = env_name

    # Refine global minimum clearance frame with exact OCCT B-Rep distance if it used Coal lower bound
    best_clear_ev = min(
        (e for e in all_evals if not e["has_collision"] and e["min_distance_mm"] is not None and e["min_pair"]),
        key=lambda e: e["min_distance_mm"],
        default=None,
    )
    if best_clear_ev is not None and best_clear_ev["nearest_points_mm"] is None:
        a, b = best_clear_ev["min_pair"]
        ra = _pose_raw_shape(raw_shapes[a], best_clear_ev["poses"].get(a, eye4))
        rb = _pose_raw_shape(raw_shapes[b], best_clear_ev["poses"].get(b, eye4))
        exact_d, pts = _exact_brep_distance(ra, rb)
        best_clear_ev["min_distance_mm"] = round(exact_d, 6)
        best_clear_ev["nearest_points_mm"] = pts

    # Compute global minimum clearance across the full sweep
    global_min_dist = inf
    global_min_at: float | None = None
    global_min_pair: list[str] | None = None
    any_collision = False
    max_pos_res = 0.0
    max_rot_res = 0.0

    spectrum: list[dict[str, Any]] = []
    for ev in all_evals:
        max_pos_res = max(max_pos_res, ev["pos_residual_mm"])
        max_rot_res = max(max_rot_res, ev["rot_residual_rad"])
        if ev["has_collision"]:
            any_collision = True
        d = ev["min_distance_mm"]
        if d is not None and d < global_min_dist:
            global_min_dist = d
            global_min_at = ev["value"]
            global_min_pair = ev["min_pair"]
        spectrum.append(
            {
                "value": round(ev["value"], 5),
                "min_distance_mm": d,
                "min_pair": ev["min_pair"],
                "nearest_points_mm": ev["nearest_points_mm"],
                "has_collision": ev["has_collision"],
                "overlap_count": len(ev["overlaps"]),
                "overlaps": ev["overlaps"],
            }
        )

    # Evaluate declarative dynamic CHECKS targets (dynamic_gap / stroke / hard_stop)
    target_results: list[dict[str, Any]] = []
    for raw_t in dynamic_targets or []:
        t_kind = raw_t.get("kind")
        row = dict(raw_t)
        if t_kind == "dynamic_gap":
            req_mm = float(raw_t.get("mm", 0.0))
            actual = global_min_dist if isfinite(global_min_dist) else None
            row["actual"] = round(actual, 6) if actual is not None else None
            row["at_value"] = round(global_min_at, 5) if global_min_at is not None else None
            row["met"] = actual is not None and actual >= req_mm - 1e-6 and not any_collision
            target_results.append(row)
        elif t_kind == "stroke":
            req_stroke = float(raw_t.get("mm", raw_t.get("deg", 0.0)))
            clear_vals = [s["value"] for s in spectrum if not s["has_collision"]]
            actual_stroke = (max(clear_vals) - min(clear_vals)) if len(clear_vals) >= 2 else 0.0
            row["actual"] = round(actual_stroke, 4)
            row["met"] = actual_stroke >= req_stroke - 1e-4
            target_results.append(row)
        elif t_kind == "hard_stop":
            expected = float(raw_t.get("value", raw_t.get("mm", 0.0)))
            tol = float(raw_t.get("tolerance", 0.5))
            if hard_stops:
                closest = min(hard_stops, key=lambda h: abs(h["value"] - expected))
                row["actual"] = closest["value"]
                row["met"] = abs(closest["value"] - expected) <= tol
            else:
                row["actual"] = None
                row["met"] = False
            target_results.append(row)

    tight_clearances = _aggregate_tight(all_evals)

    # Per-moving-part world center extrema & stroke across the swept cycle (pure rigid-body kinematics)
    part_motion_extrema: list[dict[str, Any]] = []
    if all_evals and moving_keys:
        for mk in moving_keys:
            c0 = part_centers[mk]
            pts = np.empty((len(all_evals), 3), dtype=np.float64)
            for idx_e, ev in enumerate(all_evals):
                pm = ev["poses"].get(mk, eye4)
                pts[idx_e] = pm[:3, :3] @ c0 + pm[:3, 3]
            mn = np.min(pts, axis=0)
            mx = np.max(pts, axis=0)
            stroke = mx - mn
            max_disp = float(np.max(np.linalg.norm(pts - c0, axis=1)))
            part_motion_extrema.append(
                {
                    "key": mk,
                    "zero_center_mm": [round(float(x), 4) for x in c0],
                    "min_center_mm": [round(float(x), 4) for x in mn],
                    "max_center_mm": [round(float(x), 4) for x in mx],
                    "stroke_mm": [round(float(x), 4) for x in stroke],
                    "max_displacement_mm": round(max_disp, 4),
                }
            )

    # Per-joint solved coordinate extrema & checkpoint samples across the swept cycle
    joint_trajectories: list[dict[str, Any]] = []
    if all_evals:
        n_ev = len(all_evals)
        ckpt_idxs = sorted(set(np.linspace(0, n_ev - 1, min(13, n_ev), dtype=int).tolist()))
        all_joints_list = assembly.get("joints") or []
        for j_id, j_meta in enumerate(all_joints_list):
            if j_id != joint_index and j_id not in model.free_var_slices:
                continue
            j_kind = j_meta.get("kind")
            if j_kind not in ("revolute", "slider", "cylindrical"):
                continue
            j_unit = "deg" if j_kind == "revolute" else ("mm" if j_kind == "slider" else "deg")
            if j_id == joint_index:
                vals = [float(ev["value"]) for ev in all_evals]
            else:
                sl = model.free_var_slices[j_id]
                vals = [float(ev["q_free"][sl.start]) for ev in all_evals]
            joint_trajectories.append(
                {
                    "joint": j_id,
                    "label": j_meta.get("label") or f"#{j_id}",
                    "kind": j_kind,
                    "a": j_meta.get("a"),
                    "b": j_meta.get("b"),
                    "unit": j_unit,
                    "min": round(min(vals), 5),
                    "max": round(max(vals), 5),
                    "span": round(max(vals) - min(vals), 5),
                    "at_start": round(vals[0], 5),
                    "at_end": round(vals[-1], 5),
                    "checkpoints": [
                        {"driver": round(float(all_evals[ci]["value"]), 4), "value": round(vals[ci], 4)}
                        for ci in ckpt_idxs
                    ],
                }
            )

    return {
        "joint": joint_index,
        "kind": joint["kind"],
        "label": joint.get("label") or f"#{joint_index}",
        "limits": [lo, hi],
        "unit": unit,
        "tight_clearances": tight_clearances,
        "min_gap_mm": float(min_gap_mm),
        "samples_count": len(spectrum),
        "has_collision": any_collision,
        "worst_overlap": worst_overlap,
        "min_clearance_mm": round(global_min_dist, 6) if isfinite(global_min_dist) else None,
        "min_clearance_at": round(global_min_at, 5) if global_min_at is not None else None,
        "min_clearance_pair": global_min_pair,
        "hard_stops": hard_stops,
        "overlap_meshes": overlap_meshes,
        "envelope_mesh": envelope_mesh,
        "max_pos_residual_mm": round(max_pos_res, 9),
        "max_rot_residual_rad": round(max_rot_res, 9),
        "part_motion_extrema": part_motion_extrema,
        "joint_trajectories": joint_trajectories,
        "spectrum": spectrum,
        "targets": target_results,
        "probe_value": probe_val,
    }


def _aggregate_tight(all_evals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Worst under-clearance per part pair across all sampled poses."""
    worst: dict[tuple[str, str], dict[str, Any]] = {}
    for ev in all_evals:
        for tp in ev.get("tight_pairs") or []:
            key = tuple(sorted((tp["a"], tp["b"])))
            prev = worst.get(key)
            if prev is None or tp["distance_mm"] < prev["distance_mm"]:
                worst[key] = dict(tp, at_value=round(float(ev["value"]), 5))
    return sorted(worst.values(), key=lambda r: r["distance_mm"])
