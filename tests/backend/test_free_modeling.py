"""TDD regression suite for free-modeling foundation: fingerprints, complex distance, CHECKS,
rich topology, design ledger, swept interference, axis/angle measurements and multi-candidates.
"""

import json
import os
from pathlib import Path

import pytest
from build123d import Box, Circle, Cone, Cylinder, Face, Helix, Plane, Pos, Rot, Sphere, fillet, sweep
from fastapi.testclient import TestClient

from studio.app import app as server
from studio.assembly.relations import evaluate as evaluate_assembly
from studio.checks.interference import evaluate_targets, sweep_interference
from studio.checks.review import prepare_targets
from studio.checks.review import targets as parse_targets
from studio.design import conversation
from studio.geometry import build as geo_build
from studio.geometry.measure import (
    angle_between,
    axis_distance,
    minimum_distance,
    minimum_distance_shapes,
)
from studio.geometry.mesh import adaptive_deflection, classify_change, mesh, part_fingerprint
from studio.projects import workspace as ws


def test_part_fingerprint_distinguishes_unchanged_moved_and_changed():
    base = Box(20, 12, 8) - Pos(-5, 0, 2) * Cylinder(2, 6)
    same = Box(20, 12, 8) - Pos(-5, 0, 2) * Cylinder(2, 6)
    # 180-deg flip has identical AABB, volume, solids and diameters, but shifted center of mass!
    flipped = Rot(0, 0, 180) * base
    shifted = Pos(5, 0, 0) * base
    reshaped = Box(20, 12, 8) - Pos(-5, 0, 2) * Cylinder(2.5, 6)

    fp_base = part_fingerprint(base)
    fp_same = part_fingerprint(same)
    fp_flipped = part_fingerprint(flipped)
    fp_shifted = part_fingerprint(shifted)
    fp_reshaped = part_fingerprint(reshaped)

    assert classify_change(fp_base, fp_same) == "unchanged"
    assert classify_change(fp_base, fp_flipped) == "moved"
    assert classify_change(fp_base, fp_shifted) == "moved"
    assert classify_change(fp_base, fp_reshaped) == "changed"


def test_complex_helical_spring_minimum_distance_matches_exact_gap(tmp_path):
    # Multi-turn helical spring (radius 25, wire radius 3, height 60 -> Z in [0, 60] approx +/- 3)
    path = Helix(pitch=12, height=60, radius=25)
    section = Plane(origin=path @ 0, z_dir=path % 0) * Circle(3)
    spring = sweep(section, path=path)
    spring_hi_z = spring.bounding_box().max.Z
    # Place a flat upper spring seat exactly 2.0 mm above the spring's highest point
    seat = Pos(0, 0, spring_hi_z + 2.0 + 5.0) * Box(80, 80, 10)

    old = os.getcwd()
    os.chdir(tmp_path)
    try:
        mesh(spring, "p-spring.json")
        mesh(seat, "p-seat.json")
    finally:
        os.chdir(old)

    res = minimum_distance([(tmp_path / "p-spring.brep", "part", 0), (tmp_path / "p-seat.brep", "part", 0)])
    assert res["distance"] == pytest.approx(2.0, abs=0.05)

    direct = minimum_distance_shapes(spring.wrapped, seat.wrapped)
    assert direct["distance"] == pytest.approx(res["distance"], abs=1e-4)


def test_extended_checks_bore_axis_distance_and_frozen():
    plate = (
        Box(120, 64, 12)
        - Pos(-35, 0, 0) * Cylinder(9, 20)  # Ø18 hole at x=-35
        - Pos(35, 0, 0) * Cylinder(8, 20)  # Ø16 hole at x=+35
    )
    moved_block = Pos(2, 0, 0) * Box(10, 10, 10)
    orig_block = Box(10, 10, 10)

    raw_checks = [
        {"kind": "bore", "keys": ["plate"], "mm": 18.0, "tolerance": 0.05, "near": [-35, 0, 0]},
        {"kind": "bore", "keys": ["plate"], "mm": 16.0, "tolerance": 0.05, "near": [35, 0, 0]},
        {
            "kind": "axis_distance",
            "keys": ["plate", "plate"],
            "mm": 70.0,
            "tolerance": 0.05,
            "near_a": [-35, 0, 0],
            "near_b": [35, 0, 0],
        },
        {"kind": "frozen", "keys": ["plate"]},
        {"kind": "frozen", "keys": ["block"]},
    ]
    rows, unread = parse_targets(raw_checks)
    assert unread == 0
    assert len(rows) == 5

    baseline_fps = {
        "plate": part_fingerprint(plate),
        "block": part_fingerprint(orig_block),
    }
    evaluated = evaluate_targets(
        {"plate": plate, "block": moved_block},
        rows,
        baseline_fingerprints=baseline_fps,
    )
    assert evaluated[0]["actual"] == pytest.approx(18.0, abs=1e-3) and evaluated[0]["met"] is True
    assert evaluated[1]["actual"] == pytest.approx(16.0, abs=1e-3) and evaluated[1]["met"] is True
    assert evaluated[2]["actual"] == pytest.approx(70.0, abs=1e-3) and evaluated[2]["met"] is True
    assert evaluated[3]["actual"] == "unchanged" and evaluated[3]["met"] is True
    assert evaluated[4]["actual"] == "moved" and evaluated[4]["met"] is False

    # Non-matching explicit axis must NOT silently fall back to a Z-aligned bore
    miss_rows, _ = parse_targets(
        [{"kind": "bore", "keys": ["plate"], "mm": 18.0, "axis": [1, 0, 0]}]
    )
    miss_eval = evaluate_targets({"plate": plate}, miss_rows)
    assert "actual" not in miss_eval[0]

    # Malformed frozen target must count as unread and never crash prepare_targets
    rows2, unread2, _ = prepare_targets({"requirements": [{"kind": "frozen"}, {"kind": "frozen", "keys": []}]}, locked=["plate"])
    assert unread2 == 2
    assert len(rows2) == 1 and rows2[0]["keys"] == ["plate"]


def test_prepare_targets_computes_fingerprint_for_legacy_baseline_without_field(tmp_path):
    legacy = tmp_path / "arm0" / "geometry"
    legacy.mkdir(parents=True)
    pin = Cylinder(6.5, 45)
    old = os.getcwd()
    os.chdir(legacy)
    try:
        mesh(pin, "p-pin.json")
    finally:
        os.chdir(old)

    # Legacy report.json has NO 'fingerprint' field on parts
    legacy_report = {"parts": [{"key": "pin", "label": "球头销"}]}
    rows, unread, fps = prepare_targets(
        {"requirements": []},
        locked=["pin"],
        baseline_report=legacy_report,
        baseline_dir=tmp_path / "arm0",
    )
    assert unread == 0
    assert len(rows) == 1 and rows[0]["kind"] == "frozen"
    assert "pin" in fps
    evaluated = evaluate_targets({"pin": Cylinder(6.5, 45)}, rows, baseline_fingerprints=fps)
    assert evaluated[0]["actual"] == "unchanged"
    assert evaluated[0]["met"] is True


def test_rich_surface_topology_adjacency_and_adaptive_deflection(tmp_path):
    filleted_cyl = fillet(Cylinder(10, 20).edges(), 2.0)  # produces TORUS fillet faces!
    cone = Cone(8, 3, 12)
    ball = Sphere(6)

    old = os.getcwd()
    os.chdir(tmp_path)
    try:
        mesh(filleted_cyl, "p-fillet.json")
        mesh(cone, "p-cone.json")
        mesh(ball, "p-ball.json")
    finally:
        os.chdir(old)

    f_doc = json.loads((tmp_path / "p-fillet.json").read_bytes())
    torus_faces = [info for _, info in f_doc["faces"] if info["type"] == "TORUS"]
    assert torus_faces
    assert torus_faces[0]["minor_radius"] == pytest.approx(2.0, abs=1e-3)
    assert "bounds_mm" in torus_faces[0] and "center_mm" in torus_faces[0]
    assert len(torus_faces[0]["adjacent_faces"]) >= 2

    c_doc = json.loads((tmp_path / "p-cone.json").read_bytes())
    cone_faces = [info for _, info in c_doc["faces"] if info["type"] == "CONE"]
    assert cone_faces and cone_faces[0]["semi_angle_deg"] > 0 and "axis" in cone_faces[0]

    b_doc = json.loads((tmp_path / "p-ball.json").read_bytes())
    sphere_faces = [info for _, info in b_doc["faces"] if info["type"] == "SPHERE"]
    assert sphere_faces and sphere_faces[0]["diameter"] == pytest.approx(12.0, abs=1e-3)

    small_lin, _ = adaptive_deflection(Box(4, 4, 4))
    large_lin, _ = adaptive_deflection(Box(500, 400, 300))
    assert small_lin < 0.05
    assert large_lin > 0.25


def test_reference_shell_role_allowed_while_solid_role_strict(tmp_path):
    plane_face = Face.make_rect(40, 30)
    old = os.getcwd()
    os.chdir(tmp_path)
    geo_build.shapes.clear()
    geo_build.parts.clear()
    geo_build.paths.clear()
    geo_build.original_roots.clear()
    try:
        with pytest.raises(ValueError, match="未生成有效实体"):
            geo_build.show("bad_solid", plane_face)
        geo_build.show("keepout", plane_face, "参考基准面", role="reference")
        assert len(geo_build.parts) == 1
        assert geo_build.parts[0]["role"] == "reference"
        assert geo_build.parts[0]["solids"] == 0
    finally:
        geo_build.shapes.clear()
        geo_build.parts.clear()
        geo_build.paths.clear()
        os.chdir(old)


def test_design_ledger_records_accepted_and_discarded_diffs():
    fp_a = part_fingerprint(Box(10, 10, 10))
    fp_b1 = part_fingerprint(Cylinder(4, 12))
    fp_b2 = part_fingerprint(Cylinder(6, 12))
    prev = {"parts": [{"key": "a", "fingerprint": fp_a}, {"key": "b", "fingerprint": fp_b1}]}
    nxt = {"parts": [{"key": "a", "fingerprint": fp_a}, {"key": "b", "fingerprint": fp_b2}]}

    project = ws.blank("长对话工程")
    ws.record_ledger(
        project,
        decision="accepted",
        draft={"id": "v2", "name": "加粗销轴"},
        prev_report=prev,
        next_report=nxt,
    )
    ws.record_ledger(
        project,
        decision="discarded",
        draft={"id": "v3", "name": "减薄底板"},
        prev_report=nxt,
        next_report=prev,
    )

    assert len(project["ledger"]) == 2
    assert project["ledger"][0]["decision"] == "accepted"
    assert project["ledger"][0]["diff"]["changed"] == ["b"]
    assert project["ledger"][0]["diff"]["unchanged_count"] == 1
    assert project["ledger"][1]["decision"] == "discarded"


def test_sweep_interference_detects_collision_at_rotated_pose(tmp_path):
    # Arm pivots at origin around Z. At 0 deg it points along +X (clear of stop block at Y=+18).
    # Rotating +45 deg swings the arm straight into the stop block!
    base = Pos(-20, 0, -10) * Box(20, 20, 10)
    arm = Pos(15, 0, 0) * Box(30, 8, 8)
    stop_block = Pos(15, 18, 0) * Box(10, 10, 12)
    parts = [{"key": k} for k in ("base", "arm", "stop")]
    assembly = evaluate_assembly(
        {
            "grounded": ["base", "stop"],
            "joints": [
                {
                    "kind": "revolute",
                    "a": "base",
                    "b": "arm",
                    "label": "主铰",
                    "origin": [0, 0, 0],
                    "axis": [0, 0, 1],
                    "limits": [0, 60],
                }
            ],
        },
        parts,
        tmp_path,
    )
    result = sweep_interference(
        {"base": base, "arm": arm, "stop": stop_block},
        assembly,
        joint_index=0,
        steps=5,
    )
    assert result["has_collision"] is True
    # Zero pose (0 deg) must be clear, while 45 deg collides with stop
    zero = next(s for s in result["samples"] if abs(s["value"]) < 1e-6)
    hit = next(s for s in result["samples"] if abs(s["value"] - 45.0) < 1e-6)
    assert zero["overlap_count"] == 0
    assert hit["overlap_count"] >= 1
    assert any({o["a"], o["b"]} == {"arm", "stop"} for o in hit["overlaps"])
    assert not (Path.cwd() / "x-0.json").exists()


def test_sweep_interference_with_clearance_pairs(tmp_path):
    base = Box(20, 20, 10)
    arm = Pos(30, 0, 10) * Box(60, 10, 8)
    # Stop block placed near 45° swept tip so 0° has wide clearance and 45° stays clear with small gap
    stop_clear = Pos(50, 50, 10) * Box(12, 12, 12)
    stop_hit = Pos(35, 35, 10) * Box(12, 12, 12)
    parts = [
        {"key": "base", "label": "底座"},
        {"key": "arm", "label": "摆臂"},
        {"key": "stop", "label": "挡块"},
    ]
    assembly = evaluate_assembly(
        {
            "grounded": ["base", "stop"],
            "joints": [
                {
                    "kind": "revolute",
                    "a": "base",
                    "b": "arm",
                    "label": "主铰",
                    "origin": [0, 0, 0],
                    "axis": [0, 0, 1],
                    "limits": [0, 45],
                }
            ],
        },
        parts,
        tmp_path,
    )
    clear_res = sweep_interference(
        {"base": base, "arm": arm, "stop": stop_clear},
        assembly,
        joint_index=0,
        steps=5,
        clearance_pairs=[("arm", "stop")],
    )
    assert clear_res["has_collision"] is False
    assert clear_res["status"] == "done"
    assert len(clear_res["clearance_summary"]) == 1
    summary = clear_res["clearance_summary"][0]
    assert summary["a"] == "arm" and summary["b"] == "stop"
    assert summary["at_value"] == pytest.approx(45.0)
    assert summary["unit"] == "deg"
    assert summary["state"] == "clear"
    zero_gap = next(s for s in clear_res["samples"] if abs(s["value"]) < 1e-6)["clearances"][0]["distance_mm"]
    end_gap = next(s for s in clear_res["samples"] if abs(s["value"] - 45.0) < 1e-6)["clearances"][0]["distance_mm"]
    assert 0.5 < end_gap < zero_gap
    assert summary["min_distance_mm"] == pytest.approx(end_gap, abs=1e-6)

    hit_res = sweep_interference(
        {"base": base, "arm": arm, "stop": stop_hit},
        assembly,
        joint_index=0,
        steps=5,
        clearance_pairs=[("arm", "stop")],
    )
    assert hit_res["has_collision"] is True
    assert hit_res["clearance_summary"][0]["min_distance_mm"] == 0.0
    assert hit_res["clearance_summary"][0]["state"] == "overlap"


def test_axis_distance_and_angle_measurements(tmp_path):
    plate = Box(120, 60, 12) - Pos(-35, 0, 0) * Cylinder(8, 20) - Pos(35, 0, 0) * Cylinder(6, 20)
    wedge = Rot(0, 30, 0) * Box(20, 20, 10)
    old = os.getcwd()
    os.chdir(tmp_path)
    try:
        mesh(plate, "p-plate.json")
        mesh(wedge, "p-wedge.json")
    finally:
        os.chdir(old)

    p_doc = json.loads((tmp_path / "p-plate.json").read_bytes())
    cyl_idxs = [i for i, (_, info) in enumerate(p_doc["faces"]) if info["type"] == "CYLINDER"]
    assert len(cyl_idxs) == 2

    ax = axis_distance(
        [(tmp_path / "p-plate.brep", "face", cyl_idxs[0]), (tmp_path / "p-plate.brep", "face", cyl_idxs[1])]
    )
    assert ax["distance"] == pytest.approx(70.0, abs=1e-4)
    assert ax["wall_clearance"] == pytest.approx(56.0, abs=1e-4)
    assert ax["angle_deg"] == pytest.approx(0.0, abs=1e-4)

    w_doc = json.loads((tmp_path / "p-wedge.json").read_bytes())
    top_plate = next(
        i
        for i, (_, info) in enumerate(p_doc["faces"])
        if info["type"] == "PLANE" and info["normal"][2] > 0.99
    )
    top_wedge = next(
        i
        for i, (_, info) in enumerate(w_doc["faces"])
        if info["type"] == "PLANE" and info["normal"][2] > 0.8
    )
    ang = angle_between(
        [(tmp_path / "p-plate.brep", "face", top_plate), (tmp_path / "p-wedge.brep", "face", top_wedge)]
    )
    assert ang["angle_deg"] == pytest.approx(30.0, abs=1e-3)


def test_multi_candidate_switch_and_lock_endpoint(tmp_path, monkeypatch):
    import shutil
    from threading import Event
    from time import monotonic, sleep

    monkeypatch.setattr(ws, "ROOT", tmp_path)
    monkeypatch.setattr(ws, "data", {})
    monkeypatch.setattr(ws, "stop", Event())
    monkeypatch.setattr(shutil, "which", lambda _: "/test/codex")

    v0 = tmp_path / "v0" / "geometry"
    v0.mkdir(parents=True)
    (v0.parent / "model.py").write_text("base")
    ws.write_json(v0 / "report.json", {"parts": [{"key": "a", "label": "底座"}], "pairs": [], "complete": True})
    proj = ws.blank("多方案工程")
    proj["current"] = "v0"
    proj["versions"] = [{"id": "v0", "name": "初始"}]
    ws.write_json(tmp_path / "state.json", {"active": "p1", "projects": {"p1": proj}})

    revs = iter(["1" * 32, "2" * 32])

    def fake_design(root, text, context, source, photo, stop, progress):
        ident = next(revs)
        geo = root / ident / "geometry"
        geo.mkdir(parents=True)
        (root / ident / "model.py").write_text("# " + text)
        ws.write_json(geo / "report.json", {"parts": [{"key": "a", "label": "底座"}], "complete": True})
        return "完成 " + text, ident

    monkeypatch.setattr(conversation, "run_design", fake_design)
    monkeypatch.setattr(conversation.review, "schedule", lambda *a, **kw: None)

    def wait_done(client):
        t0 = monotonic()
        while monotonic() - t0 < 3:
            st = client.get("/api/state").json()
            if not st["job"]:
                return st["project"]
            sleep(0.02)
        pytest.fail("job did not finish")

    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as client:
        # Lock part 'a'
        lock_res = client.post("/api/design/lock", json={"project": "p1", "version": "v0", "keys": ["a"]})
        assert lock_res.status_code == 200
        assert client.get("/api/state").json()["project"]["locked"] == ["a"]

        # Create candidate A then candidate B
        assert client.post("/api/design/send", json={"project": "p1", "version": "v0", "text": "方案A"}).status_code == 200
        p = wait_done(client)
        assert p["draft"]["id"] == "1" * 32
        assert len(p["candidates"]) == 1

        assert (
            client.post("/api/design/send", json={"project": "p1", "version": "1" * 32, "text": "方案B"}).status_code
            == 200
        )
        p = wait_done(client)
        assert p["draft"]["id"] == "2" * 32
        assert [c["id"] for c in p["candidates"]] == ["1" * 32, "2" * 32]
        assert all(c["parent"] == "v0" for c in p["candidates"])
        assert all("metrics" in c and c["metrics"]["parts"] == 1 for c in p["candidates"])

        # Switch back to candidate A and accept it
        assert (
            client.post("/api/select_candidate", json={"project": "p1", "version": "1" * 32}).status_code == 200
        )
        assert client.get("/api/state").json()["project"]["draft"]["id"] == "1" * 32
        assert client.post("/api/accept", json={"project": "p1", "version": "1" * 32}).status_code == 200
        final = client.get("/api/state").json()["project"]
        assert final["current"] == "1" * 32
        assert final["draft"] is None
        assert final["candidates"] == []


def test_concurrent_lock_drive_measure_and_thinking_persistence_during_job(tmp_path, monkeypatch):
    import shutil
    from threading import Event
    from time import monotonic, sleep

    from studio.assembly.relations import evaluate as evaluate_assembly

    monkeypatch.setattr(ws, "ROOT", tmp_path)
    monkeypatch.setattr(ws, "data", {})
    monkeypatch.setattr(ws, "job", None)
    monkeypatch.setattr(ws, "last_timeline", None)
    monkeypatch.setattr(ws, "stop", Event())
    monkeypatch.setattr(shutil, "which", lambda _: "/test/agy")

    v0_geo = tmp_path / ("0" * 32) / "geometry"
    v0_geo.mkdir(parents=True)
    base = Box(30, 30, 10)
    arm = Pos(25, 0, 10) * Box(40, 10, 8)
    old = os.getcwd()
    os.chdir(v0_geo)
    try:
        mesh(base, "p-base.json")
        mesh(arm, "p-arm.json")
    finally:
        os.chdir(old)
    parts = [
        {"key": "base", "label": "底座", "lo": [-15, -15, -5], "hi": [15, 15, 5]},
        {"key": "arm", "label": "摇臂", "lo": [5, -5, 6], "hi": [45, 5, 14]},
    ]
    assembly = evaluate_assembly(
        {
            "grounded": ["base"],
            "joints": [
                {
                    "kind": "revolute",
                    "a": "base",
                    "b": "arm",
                    "label": "主铰",
                    "origin": [5, 0, 10],
                    "axis": [0, 1, 0],
                    "limits": [0, 45],
                }
            ],
        },
        parts,
        v0_geo,
    )
    (v0_geo.parent / "model.py").write_text("# v0")
    ws.write_json(v0_geo / "report.json", {"parts": parts, "assembly": assembly, "complete": True})

    proj = ws.blank("并发交互工程")
    proj["current"] = "0" * 32
    proj["versions"] = [{"id": "0" * 32, "name": "基准"}]
    ws.write_json(tmp_path / "state.json", {"active": "p1", "projects": {"p1": proj}})

    release_worker = Event()
    worker_ready = Event()

    def slow_design(root, text, context, source, photo, stop, progress):
        ident = "9" * 32
        geo = root / ident / "geometry"
        geo.mkdir(parents=True)
        (root / ident / "model.py").write_text("# v1")
        preview_rep = {"parts": parts, "assembly": assembly, "complete": False}
        progress(
            status="实时建模中",
            thinking="正在核对底座孔位与摇臂行程",
            thinking_active=True,
            thinking_ms=1250,
            preview={"id": ident, "report": preview_rep},
            step={"id": "live-1", "kind": "preview", "title": "实时生成三维几何", "detail": "2 件", "state": "running"},
        )
        worker_ready.set()
        release_worker.wait(timeout=3.0)
        ws.write_json(geo / "report.json", {"parts": parts, "assembly": assembly, "complete": True})
        progress(
            thinking_active=False,
            step={"id": "live-1", "kind": "preview", "title": "实时生成三维几何", "detail": "2 件完成", "state": "done"},
        )
        return "已完成修改", ident

    monkeypatch.setattr(conversation, "run_design", slow_design)
    monkeypatch.setattr(conversation.review, "schedule", lambda *a, **kw: None)

    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as client:
        assert (
            client.post("/api/design/send", json={"project": "p1", "version": "0" * 32, "text": "优化摇臂"}).status_code
            == 200
        )
        assert worker_ready.wait(timeout=2.0)

        # While AI job is actively running, inspect live state + stable fallback
        mid = client.get("/api/state").json()
        assert mid["job"] is not None
        assert mid["job"]["thinking"] == "正在核对底座孔位与摇臂行程"
        assert mid["job"]["thinking_active"] is True
        assert mid["job"]["steps"][0]["id"] == "live-1"
        assert mid["stable"]["id"] == "0" * 32
        assert mid["model"]["id"] == "9" * 32

        # Engineer can lock parts, edit brief, drive joints and measure WHILE AI is running!
        assert client.post("/api/design/lock", json={"project": "p1", "keys": ["base"]}).status_code == 200
        assert client.post("/api/design/brief", json={"project": "p1", "text": "底板不改"}).status_code == 200
        drv = client.post(
            "/api/assembly/drive", json={"project": "p1", "version": "0" * 32, "index": 0, "value": 20.0}
        )
        assert drv.status_code == 200 and "arm" in drv.json()["poses"]
        meas = client.post(
            "/api/geometry/measure",
            json={
                "project": "p1",
                "version": "0" * 32,
                "operation": "distance",
                "picks": [{"key": "base"}, {"key": "arm"}],
            },
        )
        assert meas.status_code == 200 and "distance" in meas.json()

        release_worker.set()
        t0 = monotonic()
        while monotonic() - t0 < 3.0:
            done_st = client.get("/api/state").json()
            if not done_st["job"]:
                break
            sleep(0.02)
        assert done_st["job"] is None
        last_msg = done_st["project"]["messages"][-1]
        assert last_msg["thinking"] == "正在核对底座孔位与摇臂行程"
        assert last_msg["thinking_ms"] == 1250
        assert last_msg["steps"][0]["state"] == "done"
        assert last_msg["steps"][0]["duration_ms"] >= 1
        assert done_st["timeline"]["steps"][0]["detail"] == "2 件完成"


def test_fast_clash_filter_exactness_and_containment():
    from build123d import Compound

    from studio.checks.interference import _prepare_clash_meta, inspect_pair

    # 1. Strict containment: inner 6mm cube floating strictly inside outer 40mm cube (surfaces 17mm apart!)
    outer = Box(40, 40, 40)
    inner = Box(6, 6, 6)
    # 2. Multi-solid part where one solid is outside and the second solid is strictly inside outer
    multi = Compound(children=[Pos(60, 0, 0) * Box(8, 8, 8), Box(4, 4, 4)])
    # 3. Curved cylinder pair with 0.20mm radial air gap (must be proven clear and still return exact distance)
    outer_ring = Cylinder(20, 15) - Cylinder(10.2, 20)
    inner_shaft = Cylinder(10.0, 20)
    # 4. Micro-overlap of 0.005mm between two boxes (must NEVER be missed as false negative)
    blk_a = Pos(-5.0, 0, 0) * Box(10, 10, 10)
    blk_b = Pos(4.995, 0, 0) * Box(10, 10, 10)

    shapes = {
        "outer": outer,
        "inner": inner,
        "multi": multi,
        "ring": outer_ring,
        "shaft": inner_shaft,
        "blk_a": blk_a,
        "blk_b": blk_b,
    }
    meta = {k: _prepare_clash_meta(v) for k, v in shapes.items()}

    r_nested = inspect_pair(shapes, "outer", "inner", 0, write_mesh=False, clash_meta=meta)
    assert r_nested["state"] == "overlap"
    assert r_nested["overlap"] == pytest.approx(216.0, rel=1e-3)

    r_multi = inspect_pair(shapes, "outer", "multi", 1, write_mesh=False, clash_meta=meta)
    assert r_multi["state"] == "overlap"
    assert r_multi["overlap"] == pytest.approx(64.0, rel=1e-3)

    r_ring = inspect_pair(shapes, "ring", "shaft", 2, measure=True, write_mesh=False, clash_meta=meta)
    assert r_ring["state"] == "clear"
    assert r_ring["distance"] == pytest.approx(0.2, abs=1e-3)

    r_micro = inspect_pair(shapes, "blk_a", "blk_b", 3, write_mesh=False, clash_meta=meta)
    assert r_micro["state"] == "overlap"
    assert r_micro["overlap"] == pytest.approx(0.5, rel=1e-2)
