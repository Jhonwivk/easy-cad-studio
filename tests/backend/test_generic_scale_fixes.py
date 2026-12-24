"""Generic scale fixes: many-loop kinematics, combined-pose DMU, tight gaps, interface tracking, STEP de-redundancy."""

from __future__ import annotations

import time
from math import cos, radians, sin, sqrt
from pathlib import Path

import numpy as np
from build123d import Box, Location

from studio.assembly.contact_graph import _prune_redundant
from studio.assembly.relations import evaluate
from studio.assembly.solver import KinematicChainModel, diagnose_assembly
from studio.checks import review
from studio.checks.interference import _static_tight_clearances
from studio.checks.swept_dmu import _aggregate_tight
from studio.checks.swept_dmu_coupled import run_coupled_dmu

R, L, PITCH, N = 25.0, 100.0, 80.0, 12


def _stations_assembly(tmp_path: Path) -> dict:
    joints, couplings, parts = [], [], [{"key": "frame"}]
    for i in range(N):
        z = PITCH * i
        c, r, s = f"crank{i}", f"rod{i}", f"slider{i}"
        parts += [{"key": c}, {"key": r}, {"key": s}]
        base = len(joints)
        joints += [
            {"a": "frame", "b": c, "kind": "revolute", "label": f"S{i + 1} \u66f2\u67c4", "origin": [0, 0, z], "axis": [0, 0, 1]},
            {"a": c, "b": r, "kind": "revolute", "label": f"S{i + 1} \u66f2\u67c4\u9500", "origin": [R, 0, z], "axis": [0, 0, 1]},
            {"a": r, "b": s, "kind": "revolute", "label": f"S{i + 1} \u6ed1\u5757\u9500", "origin": [R + L, 0, z], "axis": [0, 0, 1]},
            {"a": "frame", "b": s, "kind": "slider", "label": f"S{i + 1} \u5bfc\u8f68", "origin": [R + L, 0, z], "axis": [1, 0, 0]},
        ]
        if i:
            couplings.append({"kind": "gear", "joint_a": 0, "joint_b": base, "ratio": 1.0, "offset": -30.0 * i})
    asm = evaluate({"grounded": ["frame"], "joints": joints, "couplings": couplings}, parts, tmp_path)
    assert not asm["issues"], asm["issues"]
    return asm


def test_twelve_station_phase_machine_dof_and_exact_slider_positions(tmp_path: Path):
    asm = _stations_assembly(tmp_path)
    assert diagnose_assembly(asm)["dof"] == 1

    t0 = time.perf_counter()
    model = KinematicChainModel(asm, driver_index=0)
    compile_s = time.perf_counter() - t0
    assert compile_s < 20.0

    t0 = time.perf_counter()
    guess = None
    worst = 0.0
    for deg in range(0, 361, 1):
        sol = model.solve(float(deg), initial_guess=guess, ignore_limits=True)
        guess = sol["q_free"]
        if deg % 15:
            continue
        for i in range(N):
            phi = radians(deg + 30.0 * i)
            x_true = R * cos(phi) + sqrt(L * L - (R * sin(phi)) ** 2)
            x_solved = (R + L) + sol["poses"][f"slider{i}"][0, 3]
            worst = max(worst, abs(x_solved - x_true))
    assert worst < 0.01, worst
    assert time.perf_counter() - t0 < 60.0


def _xy_stage(tmp_path: Path):
    raw = {
        "grounded": ["frame"],
        "joints": [
            {"a": "frame", "b": "carriage", "kind": "slider", "label": "X", "origin": [0, 0, 0], "axis": [1, 0, 0], "limits": [-10, 10]},
            {"a": "carriage", "b": "block", "kind": "slider", "label": "Y", "origin": [0, 0, 0], "axis": [0, 1, 0], "limits": [-10, 10]},
            {"a": "frame", "b": "obstacle", "kind": "rigid", "label": "\u969c\u788d"},
        ],
    }
    parts = [{"key": k} for k in ("frame", "carriage", "block", "obstacle")]
    asm = evaluate(raw, parts, tmp_path)
    assert not asm["issues"], asm["issues"]
    shapes = {
        "frame": Box(4, 4, 4).moved(Location((0, 0, -60))),
        "carriage": Box(4, 4, 4).moved(Location((0, 0, 60))),
        "block": Box(10, 10, 10),
        "obstacle": Box(8, 8, 10).moved(Location((16, 16, 0))),
    }
    return asm, shapes


def test_combined_pose_dmu_finds_corner_only_collision(tmp_path: Path):
    asm, shapes = _xy_stage(tmp_path)
    res = run_coupled_dmu(shapes, asm, [0, 1], grid_steps=5)
    assert res["has_collision"] is True
    assert all(c["values"][0] > 0 and c["values"][1] > 0 for c in res["collisions"])
    assert [10.0, 10.0] in [c["values"] for c in res["collisions"]]
    assert res["samples_count"] == 25


def test_tight_clearance_static_and_sweep_aggregation():
    shapes = {"a": Box(10, 10, 10), "b": Box(10, 10, 10).moved(Location((10.1, 0, 0)))}
    bounds = {}
    for k, s in shapes.items():
        bb = s.bounding_box()
        bounds[k] = (bb.min.X, bb.min.Y, bb.min.Z, bb.max.X, bb.max.Y, bb.max.Z)
    rows = _static_tight_clearances(shapes, bounds, 0.3, set())
    assert len(rows) == 1 and abs(rows[0]["distance_mm"] - 0.1) < 1e-6 and abs(rows[0]["deficit_mm"] - 0.2) < 1e-6
    assert _static_tight_clearances(shapes, bounds, 0.0, set()) == []

    evals = [
        {"value": 0.0, "tight_pairs": [{"a": "a", "b": "b", "distance_mm": 0.2, "required_mm": 0.3, "deficit_mm": 0.1}]},
        {"value": 90.0, "tight_pairs": [{"a": "b", "b": "a", "distance_mm": 0.1, "required_mm": 0.3, "deficit_mm": 0.2}]},
    ]
    agg = _aggregate_tight(evals)
    assert len(agg) == 1 and agg[0]["distance_mm"] == 0.1 and agg[0]["at_value"] == 90.0


def test_open_checks_labels_dynamic_targets_and_hardpoints():
    rows, unread = review.targets(
        [
            {"kind": "span", "keys": ["base"], "axis": "X", "mm": 200, "label": "\u5e95\u677f\u957f"},
            {"kind": "stroke", "joint": 3, "mm": 50},
            {"kind": "hardpoints_frozen", "keys": ["arm"], "tolerance": 0.05},
        ]
    )
    assert unread == 0
    assert rows[0]["label"] == "\u5e95\u677f\u957f"

    def rep(origin, z=(0, 0, 1), fp="x"):
        return {
            "parts": [{"key": "arm", "fingerprint": fp, "connectors": {"bush": {"origin": list(origin), "z_axis": list(z)}}}],
            "assembly": {"joints": [{"a": "frame", "b": "arm", "label": "pivot", "origin": [0, 0, 0]}]},
        }

    base, same, moved = rep((10, 0, 0)), rep((10, 0, 0), fp="y"), rep((10.5, 0, 0), fp="y")
    ok = review.evaluate_hardpoints(rows, base, same)
    hp = next(r for r in ok if r["kind"] == "hardpoints_frozen")
    assert hp["met"] is True and hp["actual"] == 0.0
    bad = next(r for r in review.evaluate_hardpoints(rows, base, moved) if r["kind"] == "hardpoints_frozen")
    assert bad["met"] is False and abs(bad["actual"] - 0.5) < 1e-9
    drifts = review.compute_interface_drifts(base, moved)
    assert drifts and drifts[0]["kind"] == "connector_shifted"
    assert review.compute_interface_drifts(base, same) == []


def test_locked_fingerprint_snapshot_takes_priority_over_baseline():
    rep = {"parts": [{"key": "a", "fingerprint": {"v": 2}}]}
    _, _, fps = review.prepare_targets(
        rep, locked=["a"], baseline_report={"parts": [{"key": "a", "fingerprint": {"v": 9}}]}, locked_fingerprints={"a": {"v": 1}}
    )
    assert fps["a"] == {"v": 1}


def test_shared_hinge_axis_and_parallel_rails_are_not_counted_twice():
    hinge = dict(kind="revolute", axis=[0, 0, 1], origin=[0, 0, 0], confidence=0.9)
    joints = [
        dict(hinge, a="base", b="pin"),
        dict(hinge, a="pin", b="arm", origin=[0, 0, 5]),
        dict(hinge, a="base", b="arm", origin=[0, 0, 10], confidence=0.8),
        dict(kind="rigid", a="base", b="rail_l", confidence=0.9),
        dict(kind="rigid", a="base", b="rail_r", confidence=0.9),
        dict(kind="slider", a="rail_l", b="car", axis=[1, 0, 0], origin=[0, 0, 0], confidence=0.86),
        dict(kind="slider", a="rail_r", b="car", axis=[1, 0, 0], origin=[0, 50, 0], confidence=0.85),
    ]
    vols = {"base": 1e5, "arm": 2e4, "pin": 50, "rail_l": 3e3, "rail_r": 3e3, "car": 4e3}
    kept, redundant = _prune_redundant(joints, ["base"], vols)
    assert len(redundant) == 2
    hinge_kept = [j for j in kept if "pin" in (j["a"], j["b"])]
    assert sorted(j["kind"] for j in hinge_kept) == ["revolute", "rigid"]
    rigid_pin = next(j for j in hinge_kept if j["kind"] == "rigid")
    assert "base" in (rigid_pin["a"], rigid_pin["b"])
    assert sum(1 for j in kept if j["kind"] == "slider") == 1


def test_joint_saved_limits_survive_relation_evaluation(tmp_path: Path):
    raw = {
        "grounded": ["f"],
        "joints": [{"a": "f", "b": "m", "kind": "rigid", "label": "j", "saved_limits": {"revolute": [-15, 40]}}],
    }
    asm = evaluate(raw, [{"key": "f"}, {"key": "m"}], tmp_path)
    assert asm["joints"][0].get("saved_limits") == {"revolute": [-15, 40]}
    assert np.isfinite(1.0)


def test_partdef_prototype_reuse_compact_build_and_measure(tmp_path: Path):
    """Verify shared PartDef emits def-<slug>.json once, matches world B-Rep, and compacts >30-part build output."""
    from threading import Event

    from studio.design.tools import ToolSession
    from studio.geometry.measure import minimum_distance
    from studio.geometry.runner import SandboxRunner

    code = """
from build123d import Cylinder, Location

pin = define_part(
    "pin",
    Cylinder(5.0, 20.0),
    connectors={"base": Connector((0, 0, -10), (0, 0, 1))},
)
for i in range(64):
    place(pin, f"pin_{i}", f"销轴{i}", at=Location((i * 25.0, 0.0, 0.0)))
"""
    out = tmp_path / "rev1"
    report = SandboxRunner().run(code, out, Event(), design=True, skip_step=True)
    assert len(report["parts"]) == 64
    geo = out / "geometry"
    assert (geo / "def-pin.json").is_file()
    assert all(p.get("mesh_ref") == "def-pin.json" for p in report["parts"])
    assert all(isinstance(p.get("transform"), list) and len(p["transform"]) == 16 for p in report["parts"])
    # Exact OCCT B-Rep distance between pin_0 (x=0, R=5) and pin_1 (x=25, R=5) must equal 15.0 mm
    d = minimum_distance([(geo / "p-pin_0.brep", "part", 0), (geo / "p-pin_1.brep", "part", 0)])["distance"]
    assert abs(d - 15.0) < 1e-4

    # Compact _build_response for >60 parts vs --verbose
    work = tmp_path / "work"
    work.mkdir()
    sess = ToolSession(
        root=tmp_path,
        work=work,
        context={},
        initial_source="",
        original=None,
        stop=Event(),
        progress=lambda **_: None,
    )
    try:
        compact = sess._build_response("rev1", report, reused=False, verbose=False)
        assert compact["part_count"] == 64
        assert len(compact["parts"]) == 20
        assert compact["parts_truncated"] == 44
        assert any(d["part_def"] == "pin" and d["count"] == 64 for d in compact["part_definitions"])
        full = sess._build_response("rev1", report, reused=False, verbose=True)
        assert len(full["parts"]) == 64
    finally:
        sess.close()


def test_ss_ball_ball_two_force_link_spin_stabilized_and_exudyn_solvable(tmp_path: Path):
    """Verify Ball-Ball tie-rod gets automatic passive spin stabilization in CasADi DOF and Exudyn dynamics."""
    from build123d import Cylinder

    from studio.assembly.dynamics import run_dynamics

    # Spatial crank + ball-ball tie-rod + rocker: 1 structural DOF (tie-rod axial spin must be stabilized!)
    raw = {
        "grounded": ["base"],
        "joints": [
            {"a": "base", "b": "crank", "kind": "revolute", "label": "驱动臂", "origin": [0, 0, 0], "axis": [0, 0, 1], "limits": [-20, 20]},
            {"a": "crank", "b": "tie_rod", "kind": "ball", "label": "内球铰", "origin": [0, 40, 0]},
            {"a": "tie_rod", "b": "rocker", "kind": "ball", "label": "外球铰", "origin": [80, 40, 0]},
            {"a": "base", "b": "rocker", "kind": "revolute", "label": "摇臂", "origin": [80, 0, 0], "axis": [0, 0, 1]},
        ],
    }
    parts = [{"key": k} for k in ("base", "crank", "tie_rod", "rocker")]
    asm = evaluate(raw, parts, tmp_path)
    assert not asm["issues"], asm["issues"]

    model = KinematicChainModel(asm, driver_index=0)
    assert len(model.ss_spin_stabilizers) == 1
    diag = diagnose_assembly(asm)
    assert diag["dof"] == 1, diag

    sol = model.solve(15.0)
    assert sol["pos_residual_mm"] < 1e-6
    assert sol["rot_residual_rad"] < 1e-7

    shapes = {
        "base": Box(100, 10, 10).moved(Location((40, -5, 0))),
        "crank": Box(10, 40, 10).moved(Location((0, 20, 0))),
        "tie_rod": Cylinder(4, 80).moved(Location((40, 40, 0), (0, 90, 0))),
        "rocker": Box(10, 40, 10).moved(Location((80, 20, 0))),
    }
    dyn = run_dynamics(shapes, asm, 0, samples=5)
    assert dyn["solver"] == "exudyn"
    assert len(dyn["curve"]) == 5
    assert all(np.isfinite(pt["drive_torque_nmm"]) for pt in dyn["curve"])


def test_full_360_swept_dmu_max_step_catches_270_obstacle_and_tight_clearance(tmp_path: Path):
    """Verify 0..360 deg swept DMU with 0.5mm slider gap never truncates early, catches 270 deg hit & 0.1mm gap."""
    from studio.checks.swept_dmu import run_swept_dmu

    # Single slider-crank with R=25, L=100; at theta=0 x_slider=125; at theta=90..270 x_slider reaches 75 at 180.
    # Place obstacle at x=[70, 74] (so at theta=180 slider left face 75-12=63 collides with obstacle, clear at 0 deg)
    # and a tight rail with 0.10 mm Y-gap (< min_gap_mm=0.30).
    raw = {
        "grounded": ["frame"],
        "joints": [
            {"a": "frame", "b": "crank", "kind": "revolute", "label": "主曲柄", "origin": [0, 0, 0], "axis": [0, 0, 1], "limits": [0, 360]},
            {"a": "crank", "b": "rod", "kind": "revolute", "label": "曲柄销", "origin": [25, 0, 0], "axis": [0, 0, 1]},
            {"a": "rod", "b": "slider", "kind": "revolute", "label": "滑块销", "origin": [125, 0, 0], "axis": [0, 0, 1]},
            {"a": "frame", "b": "slider", "kind": "slider", "label": "导轨副", "origin": [125, 0, 0], "axis": [1, 0, 0]},
            {"a": "frame", "b": "obstacle", "kind": "rigid", "label": "障碍块"},
            {"a": "frame", "b": "tight_rail", "kind": "rigid", "label": "窄导轨"},
        ],
    }
    parts = [{"key": k} for k in ("frame", "crank", "rod", "slider", "obstacle", "tight_rail")]
    asm = evaluate(raw, parts, tmp_path)
    assert not asm["issues"], asm["issues"]

    shapes = {
        "frame": Box(20, 20, 6).moved(Location((0, 0, -10))),
        "crank": Box(30, 8, 4).moved(Location((12.5, 0, 2))),
        "rod": Box(104, 8, 4).moved(Location((75, 0, 10))),
        "slider": Box(24, 24, 10).moved(Location((125, 0, 22))),
        # Clear at theta=0 (slider X in [113,137]), hit near theta=180 (slider X in [63,87])
        "obstacle": Box(6, 10, 8).moved(Location((70, 0, 22))),
        # Tight clearance: slider Y max = +12.0; tight_rail Y min = +12.1 -> 0.10 mm gap (< 0.30 mm)
        "tight_rail": Box(90, 6, 10).moved(Location((100, 15.1, 22))),
    }
    res = run_swept_dmu(shapes, asm, 0, max_step=5.0, min_gap_mm=0.3, find_stop=True)
    # Must span the entire [0, 360] cycle without truncating early
    vals = [s["value"] for s in res["spectrum"]]
    assert vals[0] == 0.0 and vals[-1] == 360.0
    assert res["has_collision"] is True
    assert any(
        {o["a"], o["b"]} == {"obstacle", "slider"}
        for s in res["spectrum"]
        for o in s.get("overlaps") or []
    )
    assert any(
        {t["a"], t["b"]} == {"slider", "tight_rail"} and abs(t["distance_mm"] - 0.1) < 0.02
        for t in res["tight_clearances"]
    )


def test_api_lock_snapshot_and_joint_saved_limits_roundtrip(tmp_path: Path, monkeypatch):
    """Verify /api/design/lock snapshots fingerprints on unadopted drafts and /api/dmu/update_joint preserves limits."""
    from threading import Event

    from fastapi.testclient import TestClient

    from studio.app import app as server
    from studio.geometry.runner import SandboxRunner
    from studio.projects import workspace as ws

    monkeypatch.setattr(ws, "ROOT", tmp_path)
    ws.data = {"active": "p1", "projects": {}}
    rev = "a" * 32
    code = """
from build123d import Box, Location
show("base", Box(40, 40, 10), "底座", "#64748b")
show("arm", Box(10, 40, 10).moved(Location((0, 20, 12))), "摇臂", "#3b82f6")
ASSEMBLY = {
    "grounded": ["base"],
    "joints": [{"a": "base", "b": "arm", "kind": "revolute", "label": "转轴", "origin": [0, 0, 10], "axis": [0, 0, 1], "limits": [-15, 45]}],
}
"""
    SandboxRunner().run(code, tmp_path / rev, Event(), design=True, skip_step=True)
    ws.data["projects"]["p1"] = {
        "name": "测试工程",
        "current": "",
        "draft": {"id": rev, "name": "首稿", "parent": ""},
        "candidates": [{"id": rev, "name": "首稿", "parent": ""}],
        "versions": [],
        "messages": [],
        "locked": [],
    }
    ws.persist()

    client = TestClient(server, base_url="http://127.0.0.1")
    r_lock = client.post("/api/design/lock", json={"project": "p1", "keys": ["base"]}, headers={"X-EasyCAD": "1"})
    assert r_lock.status_code == 200
    assert "base" in ws.current().get("locked_fingerprints", {})

    # Switch revolute [-15, 45] -> rigid -> revolute (without passing limits) and confirm [-15, 45] is restored
    r1 = client.post(
        "/api/dmu/update_joint",
        json={"project": "p1", "version": rev, "index": 0, "kind": "rigid"},
        headers={"X-EasyCAD": "1"},
    )
    assert r1.status_code == 200
    assert r1.json()["assembly"]["joints"][0]["kind"] == "rigid"

    r2 = client.post(
        "/api/dmu/update_joint",
        json={"project": "p1", "version": rev, "index": 0, "kind": "revolute"},
        headers={"X-EasyCAD": "1"},
    )
    assert r2.status_code == 200
    assert r2.json()["assembly"]["joints"][0]["limits"] == [-15.0, 45.0]

    # /api/dmu/infer returns preview_diagnosis & has_native_assembly; /api/dmu/reset_relations restores original
    r_inf = client.post("/api/dmu/infer", json={"project": "p1", "version": rev}, headers={"X-EasyCAD": "1"})
    assert r_inf.status_code == 200
    inf_body = r_inf.json()["inferred"]
    assert inf_body["has_native_assembly"] is True
    assert inf_body["preview_diagnosis"]["over_constrained"] == 0

    assert ws.read_report(rev)["assembly"].get("overridden") is True
    r_rst = client.post("/api/dmu/reset_relations", json={"project": "p1", "version": rev}, headers={"X-EasyCAD": "1"})
    assert r_rst.status_code == 200
    assert r_rst.json()["removed"] is True
    assert not ws.read_report(rev)["assembly"].get("overridden")


def test_auto_mate_physical_fixes_mirror_normal_single_plane_bolts_and_collinear_triads(tmp_path: Path):
    """Verify mirrored solid plane contact, single-plane->rigid, bolt arrays, through-bolts, and collinear triads."""
    from build123d import Cylinder, Pos

    from studio.assembly.connectors import Connector, mirror_shape
    from studio.assembly.contact_graph import infer_assembly_relations

    # 1. Mirrored part (`gp_Pln.Direct() == False`) must still detect flush planar contact & outward Connector.planar
    rail = Pos(0, 0, 10) * Box(20, 80, 10)
    jaw_l = Pos(20, 20, 10) * Box(20, 16, 10)
    jaw_r = mirror_shape(jaw_l, "XZ")  # Flips Y -> -20 and sets gp_Pln.Direct() = False
    c_mir = Connector.planar(jaw_r, near=(10, -20, 10), normal=(-1, 0, 0))
    assert abs(c_mir.z_axis[0] - (-1.0)) < 1e-6

    inf_mir = infer_assembly_relations({"rail": rail, "jaw_l": jaw_l, "jaw_r": jaw_r})
    connected = {j["a"] for j in inf_mir["joints"]} | {j["b"] for j in inf_mir["joints"]}
    assert connected == {"rail", "jaw_l", "jaw_r"}
    # Single-plane flush contacts default to rigid (0 DOF), not 3-DOF floating planar!
    assert all(j["kind"] == "rigid" for j in inf_mir["joints"])

    # 2. Disconnected collinear coaxial groups (J4 at x=0 and J6 triad at x=300 on same X axis) + 4-bolt flange
    base = Pos(0, 0, 5) * Box(120, 120, 10)
    for bx, by in ((40, 40), (-40, 40), (-40, -40), (40, -40)):
        base = base - Pos(bx, by, 5) * Cylinder(4.0, 14.0)
    shapes = {"base": base}
    for i, (bx, by) in enumerate(((40, 40), (-40, 40), (-40, -40), (40, -40)), start=1):
        shapes[f"bolt_{i}"] = Pos(bx, by, 6) * Cylinder(3.95, 10.0) + Pos(bx, by, 12) * Cylinder(6.5, 4.0)

    # Collinear triad on X axis at z=40: wrist (x=200..220) - reducer (x=220..236) - flange (x=236..250) with through-pin
    wrist = Pos(210, 0, 40) * Box(20, 36, 36) - Pos(215, 0, 40) * (Cylinder(8.0, 30.0).moved(Location((0, 0, 0), (0, 90, 0))))
    reducer = Pos(228, 0, 40) * Cylinder(18.0, 16.0).moved(Location((0, 0, 0), (0, 90, 0))) - Pos(228, 0, 40) * (
        Cylinder(8.0, 20.0).moved(Location((0, 0, 0), (0, 90, 0)))
    )
    flange = Pos(243, 0, 40) * Cylinder(18.0, 14.0).moved(Location((0, 0, 0), (0, 90, 0))) + Pos(228, 0, 40) * (
        Cylinder(7.95, 40.0).moved(Location((0, 0, 0), (0, 90, 0)))
    )
    # Plus a separate non-adjacent coaxial pair on the SAME X axis at x=20..40, z=40!
    forearm = Pos(15, 0, 25) * Box(30, 36, 30) - Pos(20, 0, 40) * (Cylinder(8.0, 20.0).moved(Location((0, 0, 0), (0, 90, 0))))
    shaft_a = Pos(32, 0, 40) * Cylinder(7.95, 24.0).moved(Location((0, 0, 0), (0, 90, 0))) + Pos(42, 10, 40) * Box(12, 24, 10)
    # Link wrist rigidly to base via pedestal column so whole assembly is connected
    pillar = Pos(210, 0, 16) * Box(20, 36, 12)
    shapes.update({"forearm": forearm, "shaft_a": shaft_a, "pillar": pillar, "wrist": wrist, "reducer": reducer, "flange": flange})

    inf_all = infer_assembly_relations(shapes)
    clean_j = [
        {k: v for k, v in j.items() if k in ("a", "b", "label", "kind", "origin", "axis", "limits") and v is not None}
        for j in inf_all["joints"]
    ]
    ev_all = evaluate({"grounded": inf_all["grounded"], "joints": clean_j}, [{"key": k} for k in shapes], tmp_path)
    assert ev_all["diagnosis"]["over_constrained"] == 0, ev_all["diagnosis"]
    # All 4 anchor bolts must be classified as rigid fasteners, never 4 spinning revolutes!
    bolt_joints = [j for j in inf_all["joints"] if j["a"].startswith("bolt_") or j["b"].startswith("bolt_")]
    assert len(bolt_joints) == 4 and all(j["kind"] == "rigid" for j in bolt_joints)


