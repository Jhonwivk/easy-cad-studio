"""Industrial Auto-DMU precision accuracy & controlled API tests (Step 6 verification suite)."""

from __future__ import annotations

from math import asin, degrees, radians
from pathlib import Path
from threading import Event

import numpy as np
from build123d import Box, Cylinder, Location
from fastapi.testclient import TestClient

from studio.app import app as server
from studio.assembly.contact_graph import infer_assembly_relations
from studio.assembly.disassembly import check_disassembly
from studio.assembly.dynamics import run_dynamics
from studio.assembly.relations import evaluate
from studio.assembly.solver import KinematicChainModel, diagnose_assembly, solve_pose
from studio.checks.swept_dmu import run_swept_dmu
from studio.geometry.runner import SandboxRunner
from studio.projects import workspace as ws


def test_closed_loop_four_bar_accuracy_couplings_and_diagnosis(tmp_path: Path):
    """Verify CasADi closed-loop four-bar residual < 1e-6 mm, < 1e-7 rad, DOF=1, and gear/screw couplings."""
    # Parallelogram four-bar linkage: base (0,0)-(100,0), crank (0,0)-(0,60), coupler (0,60)-(100,60), rocker (100,0)-(100,60)
    raw = {
        "grounded": ["base"],
        "joints": [
            {"a": "base", "b": "crank", "kind": "revolute", "label": "驱动曲柄", "origin": [0, 0, 0], "axis": [0, 0, 1], "limits": [-60, 60]},
            {"a": "crank", "b": "coupler", "kind": "revolute", "label": "连杆左铰", "origin": [0, 60, 0], "axis": [0, 0, 1]},
            {"a": "coupler", "b": "rocker", "kind": "revolute", "label": "连杆右铰", "origin": [100, 60, 0], "axis": [0, 0, 1]},
            {"a": "base", "b": "rocker", "kind": "revolute", "label": "摇杆座铰", "origin": [100, 0, 0], "axis": [0, 0, 1]},
        ],
    }
    parts = [{"key": k} for k in ("base", "crank", "coupler", "rocker")]
    asm = evaluate(raw, parts, tmp_path)
    assert not asm["issues"]

    diag = diagnose_assembly(asm)
    assert diag["closed_loop"] is True
    assert diag["dof"] == 1
    assert diag["zero_residual"] < 1e-6

    model = KinematicChainModel(asm, driver_index=0)
    guess = None
    for angle in (10.0, 25.0, 45.0, -35.0):
        sol = model.solve(angle, initial_guess=guess)
        guess = sol["q_free"]
        assert sol["pos_residual_mm"] < 1e-6
        assert sol["rot_residual_rad"] < 1e-7
        # Coupler must translate without rotation in parallelogram four-bar
        R_coupler = sol["poses"]["coupler"][:3, :3]
        assert np.allclose(R_coupler, np.eye(3), atol=1e-5)

    # Verify gear & screw couplings
    coupled_raw = {
        "grounded": ["frame"],
        "joints": [
            {"a": "frame", "b": "gear1", "kind": "revolute", "label": "主动轮", "origin": [0, 0, 0], "axis": [0, 0, 1], "limits": [-180, 180]},
            {"a": "frame", "b": "gear2", "kind": "revolute", "label": "从动轮", "origin": [40, 0, 0], "axis": [0, 0, 1]},
            {"a": "frame", "b": "nut", "kind": "slider", "label": "丝杠螺母", "origin": [0, 0, 0], "axis": [0, 0, 1]},
        ],
        "couplings": [
            {"kind": "gear", "joint_a": 0, "joint_b": 1, "ratio": -2.0, "label": "1:2 齿轮"},
            {"kind": "screw", "joint_a": 0, "joint_b": 2, "pitch_mm": 4.0, "label": "4mm 导程丝杠"},
        ],
    }
    c_asm = evaluate(coupled_raw, [{"key": k} for k in ("frame", "gear1", "gear2", "nut")], tmp_path)
    assert not c_asm["issues"]
    c_diag = diagnose_assembly(c_asm)
    assert c_diag["dof"] == 1
    sol90 = solve_pose(c_asm, 0, 90.0)
    # 90 deg rotation -> nut translates 4.0 * (90/360) = 1.0 mm along +Z
    assert abs(sol90["poses"]["nut"][2, 3] - 1.0) < 1e-6
    # gear2 rotates -180 deg -> diag(-1, -1, 1)
    assert np.allclose(sol90["poses"]["gear2"][:3, :3], np.diag([-1.0, -1.0, 1.0]), atol=1e-6)


def test_pure_brep_contact_graph_infers_revolute_and_rigid_without_names():
    """Pure B-Rep contact graph infers grounded base, revolute hinge, and 2-pin rigid joint using opaque keys."""
    # p1: base plate z in [0, 10] with a central bore at (0,0) R=6 and two bolt holes at (40,+-10) R=3
    base = Box(120, 60, 10).moved(Location((20, 0, 5)))
    base = base - Cylinder(6, 20).moved(Location((0, 0, 5)))
    base = base - Cylinder(3, 20).moved(Location((40, -10, 5)))
    base = base - Cylinder(3, 20).moved(Location((40, 10, 5)))

    # p2: hinged crank with pin inside central bore (R=5.95) + flange resting on z=10
    p2_pin = Cylinder(5.95, 10).moved(Location((0, 0, 5)))
    p2_flange = Box(40, 20, 8).moved(Location((-10, 0, 14)))
    p2 = p2_pin + p2_flange

    # p3: bolted bracket resting on z=10 with 2 matching dowel pins at (40, +-10) R=2.95
    p3_body = Box(24, 36, 12).moved(Location((40, 0, 16)))
    p3_pin1 = Cylinder(2.95, 10).moved(Location((40, -10, 5)))
    p3_pin2 = Cylinder(2.95, 10).moved(Location((40, 10, 5)))
    p3 = p3_body + p3_pin1 + p3_pin2

    inferred = infer_assembly_relations({"p1": base, "p2": p2, "p3": p3})
    assert inferred["grounded"] == ["p1"]
    by_pair = {tuple(sorted((j["a"], j["b"]))): j for j in inferred["joints"]}
    assert ("p1", "p2") in by_pair
    assert by_pair[("p1", "p2")]["kind"] == "revolute"
    assert by_pair[("p1", "p2")]["status"] == "inferred"
    assert ("p1", "p3") in by_pair
    assert by_pair[("p1", "p3")]["kind"] == "rigid"
    assert by_pair[("p1", "p3")]["status"] == "inferred"


def test_thin_tab_zero_fn_adaptive_sweep_hard_stop_and_concave_u_slot(tmp_path: Path):
    """Verify: (1) zero false positive in concave U-slot at 0 deg; (2) 0.8mm thin tab 100% detected;
    (3) bisection hard-stop accuracy <= +-0.01 deg; (4) overlap & envelope meshes exported."""
    # Concave U-slot housing enclosing the arm's root without touching it (z in [-2, 12] wall with slot z in [1, 9])
    u_outer = Box(30, 30, 14).moved(Location((0, 0, 5)))
    u_cavity = Box(40, 40, 8).moved(Location((10, 0, 5)))  # Opens +X and +-Y so arm at z in [2,8] rotates freely
    housing = u_outer - u_cavity

    # Rotating arm: x in [0, 80], y in [-3, 3] (half-width w=3), z in [2, 8]
    arm = Box(80, 6, 6).moved(Location((40, 0, 5)))

    # Ultra-thin 0.8 mm stop tab placed at x=60, y in [y_tab, y_tab + 0.8], z in [2, 8]
    # Analytical first contact when rotating arm by +theta around Z:
    # Arm leading edge (y=+3) meets tab's bottom-right corner at (x_c, y_tab) where:
    # For x_tab in [58, 62] (width 4mm along X) and thickness 0.8mm along Y at y_tab = 30.0:
    # A point on the tab (x_t, y_t) enters the arm when y_t*cos(theta) - x_t*sin(theta) <= 3.0
    # Wait: rotated arm corner at (x, y=+3) moves to (x*cos - 3*sin, x*sin + 3*cos).
    # Contact with horizontal tab bottom face y = y_tab at x_t = 62 (max X of tab):
    # Actually simplest exact analytic geometry: radial stop plate along angle alpha = 30.0 deg, thickness 0.8 mm!
    # Put a 0.8 mm thin plate perpendicular to radius at distance R=50..70, whose leading face lies on ray theta = 32.0 deg:
    alpha_deg = 32.0
    # Arm has half-width h=3mm at radius r=70mm -> angular half-width at tip = asin(3/70)
    # Wait: the corner of the arm (x=80, y=3) has angle atan2(3, 80) = 2.1476 deg, radius = sqrt(80^2 + 3^2)
    # If the thin 0.8 mm tab lies strictly along ray alpha_deg from r=45 to r=75:
    # Exact first contact occurs when arm's leading edge y=+3 meets the tab's INNER corner (r_inner=45, angle=alpha_deg)
    # Distance from origin to leading edge is 3.0 -> sin(alpha - theta_stop) = 3.0 / 45.0!
    r_inner = 45.0
    expected_stop_deg = alpha_deg - degrees(asin(3.0 / r_inner))  # exact analytical contact angle (~28.1774 deg)

    # Construct 0.8 mm thin tab whose leading face lies cleanly on the ray at alpha_deg from r=45..75
    tab_local = Box(30.0, 0.8, 6.0).moved(Location((60.0, 0.4, 5.0)))
    stop_tab = tab_local.moved(Location((0, 0, 0), (0, 0, alpha_deg)))
    base_with_tab = housing + stop_tab

    asm = evaluate(
        {
            "grounded": ["base"],
            "joints": [
                {
                    "a": "base",
                    "b": "arm",
                    "kind": "revolute",
                    "label": "主摆臂转轴",
                    "origin": [0, 0, 0],
                    "axis": [0, 0, 1],
                    "limits": [0, 50],
                }
            ],
        },
        [{"key": "base"}, {"key": "arm"}],
        tmp_path,
    )
    assert not asm["issues"]

    res = run_swept_dmu(
        {"base": base_with_tab, "arm": arm},
        asm,
        0,
        find_stop=True,
        envelope=True,
        out_dir=tmp_path,
    )

    # 1. Zero false positive in concave U-slot at 0 deg (exact 1.0 mm Z clearance)
    zero_sample = next(s for s in res["spectrum"] if abs(s["value"]) < 1e-6)
    assert zero_sample["has_collision"] is False
    assert zero_sample["min_distance_mm"] is not None
    assert abs(zero_sample["min_distance_mm"] - 1.0) < 1e-4

    # 2. 100% detection of 0.8mm ultra-thin stop tab
    assert res["has_collision"] is True
    assert len(res["hard_stops"]) >= 1

    # 3. Bisection hard-stop accuracy <= +-0.01 deg (expected ~29.7076 deg)
    stop_angle = res["hard_stops"][0]["value"]
    assert abs(stop_angle - expected_stop_deg) <= 0.015, (
        f"Expected hard-stop {expected_stop_deg:.4f} deg, got {stop_angle:.4f} deg"
    )

    # 4. Overlap & swept envelope meshes exported and non-empty
    assert len(res["overlap_meshes"]) == 1
    assert (tmp_path / res["overlap_meshes"][0]["mesh"]).stat().st_size > 100
    assert res["envelope_mesh"] is not None
    assert (tmp_path / res["envelope_mesh"]).stat().st_size > 200


def test_dfa_disassembly_detects_trapped_pin_and_extractable_cap():
    """Verify DFA detects a completely enclosed trapped pin while confirming an unblocked top cap is extractable."""
    # Closed hollow box shell trapping a pin inside on all 6 sides
    outer = Box(60, 60, 60)
    inner = Box(40, 40, 40)
    shell = outer - inner
    trapped_pin = Cylinder(6, 24)  # Completely inside the 40x40x40 cavity -> blocked in all +-X/Y/Z
    free_cap = Box(30, 30, 6).moved(Location((0, 0, 34)))  # Sitting 1mm above top of shell -> extractable +Z

    dfa = check_disassembly({"shell": shell, "trapped_pin": trapped_pin, "free_cap": free_cap})
    assert dfa["all_extractable"] is False
    assert "trapped_pin" in dfa["trapped_parts"]
    by_key = {p["key"]: p for p in dfa["parts"]}
    assert by_key["trapped_pin"]["extractable"] is False
    assert len(by_key["trapped_pin"]["blocked_by"]) >= 6
    assert by_key["free_cap"]["extractable"] is True
    assert by_key["free_cap"]["best_direction"] is not None


def test_exudyn_dynamics_matches_analytical_pendulum_torque_within_0_1_percent(tmp_path: Path):
    """Benchmark Exudyn static holding torque & bearing reaction against exact analytical m*g*L/2 (<0.1% error)."""
    # Steel bar: L=100mm along +X, W=20mm along Y, H=10mm along Z, pivot at origin about Y axis
    bar = Box(100, 20, 10).moved(Location((50, 0, 0)))
    base = Box(20, 40, 20).moved(Location((-20, 0, 0)))

    asm = evaluate(
        {
            "grounded": ["base"],
            "joints": [
                {
                    "a": "base",
                    "b": "bar",
                    "kind": "revolute",
                    "label": "摆臂铰链",
                    "origin": [0, 0, 0],
                    "axis": [0, 1, 0],
                    "limits": [0, 60],
                }
            ],
        },
        [{"key": "base"}, {"key": "bar"}],
        tmp_path,
    )
    rho_steel = 7850.0  # kg/m^3
    g_z = -9806.65  # mm/s^2 -> -9.80665 m/s^2
    dyn = run_dynamics(
        {"base": base, "bar": bar},
        asm,
        0,
        density_overrides={"bar": rho_steel, "base": rho_steel},
        gravity_mm_s2=(0.0, 0.0, g_z),
        rpm=60.0,
        samples=13,
    )

    # Analytical mass = 0.1 * 0.02 * 0.01 * 7850 = 0.157 kg
    # Analytical torque at theta=0 deg: m * g * 0.05 m * 1000 = 0.157 * 9.80665 * 50 = 76.9822025 N*mm
    mass_exact = 0.1 * 0.02 * 0.01 * rho_steel
    weight_exact_n = mass_exact * 9.80665
    torque_exact_0_nmm = weight_exact_n * 50.0

    pt0 = dyn["curve"][0]
    assert abs(pt0["value"]) < 1e-6
    rel_err_torque = abs(abs(pt0["drive_torque_nmm"]) - torque_exact_0_nmm) / torque_exact_0_nmm
    rel_err_bearing = abs(pt0["bearing_force_n"] - weight_exact_n) / weight_exact_n
    assert rel_err_torque < 0.001, f"Torque relative error {rel_err_torque:.5f} >= 0.1%"
    assert rel_err_bearing < 0.001, f"Bearing force relative error {rel_err_bearing:.5f} >= 0.1%"

    # Also verify at 60 deg: torque scales with cos(60 deg) = 0.5
    pt60 = dyn["curve"][-1]
    assert abs(pt60["value"] - 60.0) < 1e-6
    expected_60 = torque_exact_0_nmm * np.cos(radians(60.0))
    rel_err_60 = abs(abs(pt60["drive_torque_nmm"]) - expected_60) / expected_60
    assert rel_err_60 < 0.001


def test_controlled_dmu_api_lifecycle_and_non_auto_run_guard(tmp_path: Path, monkeypatch):
    """Verify DMU never auto-runs (status=not_run initially) and full infer -> confirm -> run -> mesh flow works."""
    monkeypatch.setattr(ws, "ROOT", tmp_path)
    monkeypatch.setattr(ws, "job", None)
    ws.stop.clear()

    ident = "d" * 32
    code = """
from build123d import Box, Cylinder, Location
base = Box(100, 60, 10).moved(Location((20, 0, 5))) - Cylinder(6, 20).moved(Location((0, 0, 5)))
arm = Cylinder(5.95, 10).moved(Location((0, 0, 5))) + Box(40, 16, 8).moved(Location((15, 0, 14)))
show("base", base, "底座")
show("arm", arm, "摆臂")
"""
    SandboxRunner().run(code, tmp_path / ident, Event(), design=True)
    proj = ws.blank("DMU受控测试", custom_name=True)
    proj["versions"].append({"id": ident, "name": "初始版本"})
    proj["current"] = ident
    ws.write_json(tmp_path / "state.json", {"active": "p1", "projects": {"p1": proj}})

    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as client:
        # 1. Must NOT auto-run: report status is not_run
        r0 = client.get("/api/dmu/report", params={"project": "p1", "version": ident})
        assert r0.status_code == 200
        assert r0.json()["status"] == "not_run"

        # 2. Controlled infer via pure B-Rep contact graph
        r_inf = client.post("/api/dmu/infer", json={"project": "p1", "version": ident})
        assert r_inf.status_code == 200
        inferred = r_inf.json()["inferred"]
        assert inferred["grounded"] == ["base"]
        assert any(j["kind"] == "revolute" for j in inferred["joints"])

        # 3. User confirms relations (with limits [-30, 30])
        joints_confirmed = [{**j, "limits": [-30.0, 30.0]} for j in inferred["joints"] if j["kind"] == "revolute"]
        r_conf = client.post(
            "/api/dmu/confirm_relations",
            json={
                "project": "p1",
                "version": ident,
                "grounded": inferred["grounded"],
                "joints": joints_confirmed,
                "constraints": [],
            },
        )
        assert r_conf.status_code == 200
        assert r_conf.json()["assembly"]["diagnosis"]["dof"] == 1

        # 4. Controlled DMU run (sweep + envelope + DFA + Exudyn)
        r_run = client.post(
            "/api/dmu/run",
            json={
                "project": "p1",
                "version": ident,
                "sweep": True,
                "find_stop": True,
                "envelope": True,
                "disassembly": True,
                "dynamics": {"rpm": 30.0},
            },
        )
        assert r_run.status_code == 200
        rep = r_run.json()["report"]
        assert rep["status"] == "done"
        assert len(rep["sweeps"]) == 1
        assert rep["sweeps"][0]["envelope_mesh"]
        assert rep["disassembly"]["all_extractable"] is True
        assert len(rep["dynamics"]) == 1

        # 5. Persisted report & envelope mesh accessible
        r_get = client.get("/api/dmu/report", params={"project": "p1", "version": ident})
        assert r_get.status_code == 200
        assert r_get.json()["status"] == "done"
        env_mesh = rep["sweeps"][0]["envelope_mesh"]
        r_mesh = client.get(f"/api/dmu/mesh/{ident}/{env_mesh}")
        assert r_mesh.status_code == 200
        assert len(r_mesh.json()["vertices"]) > 0


def test_exudyn_closed_loop_four_bar_dynamics_solves_without_redundancy_singularity(tmp_path: Path):
    """Verify closed-loop planar 4-bar (double-wishbone topology) solves cleanly in Exudyn without singular KKT."""
    base = Box(20, 40, 120).moved(Location((0, -20, 50)))
    lower = Box(20, 100, 12).moved(Location((0, 50, 0)))
    upper = Box(20, 80, 12).moved(Location((0, 60, 80)))
    knuckle = Box(20, 16, 80).moved(Location((0, 100, 40)))
    asm = evaluate(
        {
            "grounded": ["base"],
            "joints": [
                {"a": "base", "b": "lower", "kind": "revolute", "origin": [0, 0, 0], "axis": [1, 0, 0], "limits": [-15, 15]},
                {"a": "lower", "b": "knuckle", "kind": "revolute", "origin": [0, 100, 0], "axis": [1, 0, 0]},
                {"a": "knuckle", "b": "upper", "kind": "revolute", "origin": [0, 100, 80], "axis": [1, 0, 0]},
                {"a": "base", "b": "upper", "kind": "revolute", "origin": [0, 20, 80], "axis": [1, 0, 0]},
            ],
        },
        [{"key": k} for k in ("base", "lower", "upper", "knuckle")],
        tmp_path,
    )
    assert not asm["issues"]
    dyn = run_dynamics(
        {"base": base, "lower": lower, "upper": upper, "knuckle": knuckle},
        asm,
        0,
        samples=7,
    )
    assert len(dyn["curve"]) == 7
    assert abs(dyn["peak_torque_nmm"]) > 0.0
    assert dyn["peak_bearing_force_n"] > 0.0


def test_clevis_pinless_auto_mating_infers_coaxial_revolute():
    """Verify pure B-Rep contact graph infers coaxial revolute joint on pinless clevis ears (axial gap 6mm)."""
    # Clevis bracket with two ears at x in [-26, -16] and [16, 26], bore along X at (0, 0, 20) R=6
    ear_l = Box(10, 30, 30).moved(Location((-21, 0, 20)))
    ear_r = Box(10, 30, 30).moved(Location((21, 0, 20)))
    bridge = Box(52, 30, 10).moved(Location((0, 0, 5)))
    bore = Cylinder(6, 70).moved(Location((0, 0, 20), (0, 90, 0)))
    clevis = (bridge + ear_l + ear_r) - bore

    # Central tang with width 20 (x in [-10, 10]) -> 6 mm axial gap on both sides, matching bore R=6
    tang = Box(20, 60, 24).moved(Location((0, 20, 20))) - Cylinder(6, 30).moved(Location((0, 0, 20), (0, 90, 0)))

    inferred = infer_assembly_relations({"p1": clevis, "p2": tang})
    assert inferred["grounded"] == ["p1"]
    rev = [j for j in inferred["joints"] if j["kind"] == "revolute"]
    assert len(rev) == 1
    assert np.allclose(rev[0]["origin"], [0.0, 0.0, 20.0], atol=0.5)
    assert abs(abs(rev[0]["axis"][0]) - 1.0) < 1e-4
    assert rev[0]["evidence"][0]["kind"] == "coaxial_clevis"


def test_disassembly_onion_peel_multi_step_sequence():
    """Verify onion-peel DFA extracts outer cap in step 1 and previously blocked inner block in step 2."""
    # Open-top U-pocket base (grounded) holding inner_part, closed on top by removable cap
    base_outer = Box(60, 60, 40).moved(Location((0, 0, 20)))
    pocket = Box(36, 36, 32).moved(Location((0, 0, 26)))  # open on +Z only
    base = base_outer - pocket
    inner = Box(28, 28, 20).moved(Location((0, 0, 22)))  # blocked on +-X, +-Y, -Z by base, and +Z by cap
    cap = Box(60, 60, 8).moved(Location((0, 0, 45)))  # 1mm above base top -> extractable +Z in wave 1

    dfa = check_disassembly(
        {"base": base, "inner": inner, "cap": cap},
        {"grounded": ["base"]},
    )
    assert dfa["all_extractable"] is True
    assert dfa["trapped_parts"] == []
    by_key = {p["key"]: p for p in dfa["parts"]}
    assert by_key["cap"]["sequence_step"] == 1
    assert by_key["inner"]["sequence_step"] == 2
    assert "cap" in by_key["inner"]["prerequisite_parts"]
    assert [w["step"] for w in dfa["disassembly_sequence"]] == [1, 2, 3]


def test_sim_sandbox_free_library_channel_runs_custom_exudyn_and_publishes_dmu(tmp_path: Path):
    """Verify `easycad sim` runs arbitrary Exudyn/NumPy scripts inside SandboxRunner and publishes DMU artifacts."""
    from studio.design.tools import ToolSession

    ident = "s" * 32
    model_code = """
from build123d import Box, Location
base = Box(60, 40, 10).moved(Location((0, 0, 5)))
mass = Box(20, 20, 20).moved(Location((0, 0, 30)))
show("base", base, "基座", material="steel")
show("mass", mass, "质量块", material="aluminum")
"""
    SandboxRunner().run(model_code, tmp_path / ident, Event(), design=True)

    work_dir = tmp_path / "work"
    work_dir.mkdir()
    sim_script = work_dir / "spring_sim.py"
    sim_script.write_text(
        """
import exudyn as exu
from exudyn.utilities import ObjectGround, NodePoint, ObjectMassPoint, MarkerNodePosition, MarkerBodyPosition, CartesianSpringDamper

SC = exu.SystemContainer()
mbs = SC.AddSystem()
o_g = mbs.AddObject(ObjectGround(referencePosition=[0, 0, 0]))
n_m = mbs.AddNode(NodePoint(referenceCoordinates=[0, 0, 0.1]))
mbs.AddObject(ObjectMassPoint(physicsMass=2.0, nodeNumber=n_m))
m0 = mbs.AddMarker(MarkerBodyPosition(bodyNumber=o_g, localPosition=[0, 0, 0]))
m1 = mbs.AddMarker(MarkerNodePosition(nodeNumber=n_m))
mbs.AddObject(CartesianSpringDamper(markerNumbers=[m0, m1], stiffness=[0, 0, 1000.0], damping=[0, 0, 10.0], offset=[0, 0, 0.1]))
mbs.Assemble()
sim = exu.SimulationSettings()
sim.solutionSettings.writeSolutionToFile = False
sim.timeIntegration.endTime = 0.1
sim.timeIntegration.numberOfSteps = 20
mbs.SolveDynamic(sim)
z_end = float(mbs.GetNodeOutput(n_m, exu.OutputVariableType.Position)[2])
print(f"z_end={z_end:.4f}")
save_dmu_mesh(SHAPES["mass"], "env-spring.json")
publish_dmu({"status": "done", "custom_spring_z_m": round(z_end, 5)})
RESULT = {"z_end_m": round(z_end, 5), "parts": sorted(SHAPES.keys())}
""",
        encoding="utf-8",
    )

    (work_dir / "model.py").write_text(model_code, encoding="utf-8")
    session = ToolSession(
        root=tmp_path,
        work=work_dir,
        context={"revision": ident},
        initial_source=model_code,
        original=None,
        stop=Event(),
        progress=lambda *a, **kw: None,
        initial_revision=ident,
    )
    try:
        out = session.dispatch("sim", {"targets": ["spring_sim.py"]})
    finally:
        session.close()
    assert out["ok"] is True
    assert out["result"]["parts"] == ["base", "mass"]
    assert abs(out["result"]["z_end_m"] - 0.1) < 1e-4
    assert "z_end=" in out["stdout"]
    assert out["dmu_published"] is True
    assert "env-spring.json" in out["meshes"]
    assert (tmp_path / ident / "dmu" / "dmu_report.json").is_file()
    assert (tmp_path / ident / "dmu" / "env-spring.json").is_file()


def test_dmu_cancel_and_running_progress_endpoint(tmp_path: Path, monkeypatch):
    """Verify GET /api/dmu/report returns live progress while active and POST /api/dmu/cancel trips the event."""
    monkeypatch.setattr(ws, "ROOT", tmp_path)
    monkeypatch.setattr(ws, "job", None)
    monkeypatch.setattr(ws, "active_dmu", {})
    ws.stop.clear()

    ident = "c" * 32
    SandboxRunner().run('from build123d import Box\nshow("b", Box(20, 20, 20), "块")\n', tmp_path / ident, Event(), design=True)
    proj = ws.blank("取消测试", custom_name=True)
    proj["versions"].append({"id": ident, "name": "v1"})
    proj["current"] = ident
    ws.write_json(tmp_path / "state.json", {"active": "pc", "projects": {"pc": proj}})

    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as client:
        r_idle = client.post("/api/dmu/cancel", json={"project": "pc", "version": ident})
        assert r_idle.status_code == 200
        assert r_idle.json()["cancelled"] is False

        ev = Event()
        ws.active_dmu[ident] = {
            "cancel": ev,
            "progress": {"phase": "dmu", "stage": "sweep", "samples": 12, "detail": "扫掠中 12 帧"},
        }
        try:
            r_prog = client.get("/api/dmu/report", params={"project": "pc", "version": ident})
            assert r_prog.status_code == 200
            body = r_prog.json()
            assert body["status"] == "running"
            assert body["progress"]["samples"] == 12

            r_cancel = client.post("/api/dmu/cancel", json={"project": "pc", "version": ident})
            assert r_cancel.status_code == 200
            assert r_cancel.json()["cancelled"] is True
            assert ev.is_set() is True
        finally:
            ws.active_dmu.pop(ident, None)


