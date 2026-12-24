"""Verification suite for Level-2 Benchmark generic kernel readiness (M1–M4 + V0 evaluator):
- M1: Prototype-level Coal BVH reuse across repeated part_defs, Fault A peak overlap refinement
  (exact angle / volume / axial bbox span) coexisting with Fault B tight clearance, per-part
  motion extrema, per-joint trajectories, and component-aware default DMU driver selection.
- M2: Non-zero coupling offset on-manifold diagnosis & Fault C blocking-joint attribution.
- M3: Pure B-Rep bilateral clearance-guide slider inference (0.5 mm gap), repeated subgraph
  isomorphism summary, non-destructive `easycad relations set` mounting on imported geometry.
- M4: Structured BOM + global parameter AST extraction via CLI & `/api/projects/bom`.
- V0: Independent 4,332-point analytical benchmark evaluator (passes valid 12-station model &
  pinpoints Fault D 15 deg phase anomaly on Station 11).
"""

from __future__ import annotations

import json
import sys
from math import sqrt
from pathlib import Path
from threading import Event

import numpy as np
import pytest
from build123d import Box, Cylinder, Location
from fastapi.testclient import TestClient

from studio.app import app as server
from studio.assembly.contact_graph import infer_assembly_relations
from studio.assembly.relations import evaluate
from studio.assembly.solver import diagnose_assembly
from studio.checks.interference import _select_default_dmu_drivers
from studio.checks.swept_dmu import build_coal_bvhs, coal_pair_distance, run_swept_dmu
from studio.design.tools import ToolSession
from studio.geometry.runner import SandboxRunner
from studio.projects import workspace as ws

# Ensure tests/benchmarks is importable for V0 self-test
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from benchmarks.eval_12station_benchmark import evaluate_12station_assembly  # noqa: E402


def _make_12station_asm(tmp_path: Path, *, fault_c_station: int | None = None, fault_d_station11_deg: float = 300.0):
    R, L, PITCH, N = 25.0, 100.0, 80.0, 12
    joints, couplings, parts = [], [], [{"key": "frame", "lo": [-60, -60, -20], "hi": [160, 60, 960]}]
    for i in range(N):
        z = PITCH * i
        c, r, s = f"crank{i}", f"rod{i}", f"slider{i}"
        parts += [
            {"key": c, "lo": [-40, -40, z], "hi": [40, 40, z + 8]},
            {"key": r, "lo": [25, -10, z + 10], "hi": [125, 10, z + 16]},
            {"key": s, "lo": [113, -12, z + 18], "hi": [137, 12, z + 30]},
        ]
        base = len(joints)
        joints += [
            {"a": "frame", "b": c, "kind": "revolute", "label": f"S{i + 1} 曲柄", "origin": [0, 0, z], "axis": [0, 0, 1], "limits": [0, 360]},
            {"a": c, "b": r, "kind": "revolute", "label": f"S{i + 1} 偏心销", "origin": [R, 0, z], "axis": [0, 0, 1]},
            {"a": r, "b": s, "kind": "revolute", "label": f"S{i + 1} 滑块销", "origin": [R + L, 0, z], "axis": [0, 0, 1]},
            {"a": "frame", "b": s, "kind": "slider", "label": f"S{i + 1} 导轨", "origin": [R + L, 0, z], "axis": [1, 0, 0]},
        ]
        if i:
            phase = fault_d_station11_deg if i == 10 else (30.0 * i)
            couplings.append({"kind": "phase", "joint_a": 0, "joint_b": base, "ratio": 1.0, "offset": -phase})
    if fault_c_station is not None:
        s_key = f"slider{fault_c_station - 1}"
        joints.append({"a": "frame", "b": s_key, "kind": "rigid", "label": f"S{fault_c_station} 滑块意外锁死"})
    asm = evaluate({"grounded": ["frame"], "joints": joints, "couplings": couplings}, parts, tmp_path)
    assert not asm["issues"], asm["issues"]
    return asm, parts


def test_m1_prototype_bvh_reuse_and_default_driver_dedup(tmp_path: Path):
    """Repeated part_def instances share 1 Coal BVH prototype and 12-station 1-DOF picks 1 default driver."""
    proto = Box(24, 24, 12)
    raw_shapes = {}
    parts_meta = []
    for i in range(12):
        loc = Location((125.0, 0.0, 80.0 * i))
        shp = proto.moved(loc)
        raw_shapes[f"slider_{i}"] = shp.wrapped
        mat = np.eye(4)
        mat[:3, 3] = [125.0, 0.0, 80.0 * i]
        parts_meta.append(
            {
                "key": f"slider_{i}",
                "part_def": "std_slider",
                "transform": mat.flatten().tolist(),
                "volume": float(shp.volume),
            }
        )
    metas = build_coal_bvhs(raw_shapes, parts_meta=parts_meta)
    unique_bvh_ids = {id(m["bvh"]) for m in metas.values()}
    assert len(unique_bvh_ids) == 1
    # Exact distance between adjacent stations (80 mm pitch - 12 mm height = 68 mm) matches through bvh_offset
    d01 = coal_pair_distance(metas["slider_0"], np.eye(4), metas["slider_1"], np.eye(4))
    assert d01 == pytest.approx(68.0, abs=1e-4)

    # 12-station 1-DOF coupled assembly selects only 1 driver (joint 0), never 48 redundant sweeps
    asm, _ = _make_12station_asm(tmp_path)
    assert _select_default_dmu_drivers(asm) == [0]


def test_m1_fault_a_exact_48mm3_coexisting_with_fault_b_tight_gap_and_extrema(tmp_path: Path):
    """Verify exact Fault A peak (270 deg, 6 mm axial overlap, 48 mm3) AND simultaneous Fault B (0.1 mm < 0.3 mm)."""
    R, L = 25.0, 100.0
    # Model Station 4 already physically positioned at initial phase +90 deg (crank along +Y -> slider X = sqrt(100^2-25^2))
    x0 = sqrt(L * L - R * R)
    raw = {
        "grounded": ["frame"],
        "joints": [
            {"a": "frame", "b": "crank4", "kind": "revolute", "label": "主驱动", "origin": [0, 0, 0], "axis": [0, 0, 1], "limits": [0, 360]},
            {"a": "crank4", "b": "rod4", "kind": "revolute", "label": "偏心销", "origin": [0, R, 0], "axis": [0, 0, 1]},
            {"a": "rod4", "b": "slider4", "kind": "revolute", "label": "滑块销", "origin": [x0, 0, 0], "axis": [0, 0, 1]},
            {"a": "frame", "b": "slider4", "kind": "slider", "label": "导轨", "origin": [x0, 0, 0], "axis": [1, 0, 0]},
            {"a": "frame", "b": "obstacle", "kind": "rigid", "label": "障碍块"},
            {"a": "frame", "b": "tight_rail", "kind": "rigid", "label": "窄导轨"},
        ],
    }
    parts = [{"key": k} for k in ("frame", "crank4", "rod4", "slider4", "obstacle", "tight_rail")]
    asm = evaluate(raw, parts, tmp_path)
    assert not asm["issues"], asm["issues"]

    shapes = {
        "frame": Box(20, 20, 6).moved(Location((0, 0, -15))),
        "crank4": Box(8, 30, 6).moved(Location((0, 12.5, 4))),
        "rod4": Box(10, 10, 4).moved(Location((0.5 * x0, 0.5 * R, 12))),
        # Exact benchmark slider: 24(X) x 24(Y) x 12(Z) covering local Z in [18, 30]
        "slider4": Box(24, 24, 12).moved(Location((x0, 0, 24))),
        # Exact Fault A obstacle: X in [131, 141], Y in [8, 10], Z in [22, 26]
        "obstacle": Box(10, 2, 4).moved(Location((136, 9, 24))),
        # Exact Fault B tight rail on -Y side: slider Y min = -12.0, rail Y max = -12.1 -> 0.1 mm clearance (< 0.3 mm)
        "tight_rail": Box(110, 6, 12).moved(Location((100, -15.1, 24))),
    }
    res = run_swept_dmu(shapes, asm, 0, max_step=2.0, min_gap_mm=0.3, find_stop=True)
    assert res["has_collision"] is True

    # Worst overlap peak refined accurately to 270 deg, 6 mm X-overlap, 48 mm3 volume!
    wo = res["worst_overlap"]
    assert wo is not None
    assert {wo["a"], wo["b"]} == {"slider4", "obstacle"}
    assert abs(wo["value"] - 270.0) <= 0.15
    assert abs(wo["overlap_mm3"] - 48.0) <= 0.05
    assert wo["bbox_span_mm"] is not None
    assert abs(wo["bbox_span_mm"][0] - 6.0) <= 0.02

    # Fault B tight clearance is STILL detected even during frames where Fault A overlaps
    assert any(
        {t["a"], t["b"]} == {"slider4", "tight_rail"}
        and abs(t["distance_mm"] - 0.1) < 0.01
        and abs(t["deficit_mm"] - 0.2) < 0.01
        for t in res["tight_clearances"]
    )

    # Per-part motion extrema reports exact 75..125 mm / 50 mm stroke for slider4
    s_ext = next(e for e in res["part_motion_extrema"] if e["key"] == "slider4")
    assert s_ext["min_center_mm"][0] == pytest.approx(75.0, abs=0.05)
    assert s_ext["max_center_mm"][0] == pytest.approx(125.0, abs=0.05)
    assert s_ext["stroke_mm"][0] == pytest.approx(50.0, abs=0.05)
    assert any(jt["joint"] == 0 and jt["span"] == pytest.approx(360.0, abs=1e-3) for jt in res["joint_trajectories"])


def test_m2_coupling_offset_diagnosis_and_fault_c_attribution(tmp_path: Path):
    """Non-zero phase offsets diagnose cleanly as ok, and Fault C rigid lock on Station 9 is pinpointed."""
    asm_ok, _ = _make_12station_asm(tmp_path)
    diag_ok = diagnose_assembly(asm_ok)
    assert diag_ok["dof"] == 1
    assert diag_ok["coupling_offset_active"] is True
    assert diag_ok["zero_residual"] < 1e-5
    assert diag_ok["status"] != "conflict"
    assert diag_ok["blocking_joints"] == []
    assert diag_ok["singularities"] == []

    # Fault C: lock Station 9 slider to frame
    asm_fault_c, _ = _make_12station_asm(tmp_path, fault_c_station=9)
    diag_c = diagnose_assembly(asm_fault_c)
    assert diag_c["dof"] == 0
    assert diag_c["status"] == "conflict"
    assert any(
        b["a"] == "frame" and b["b"] == "slider8" and b["restored_dof"] == 1
        for b in diag_c["blocking_joints"]
    ), diag_c["blocking_joints"]


def test_m3_bilateral_clearance_slider_inference_and_repeated_subgraphs():
    """Pure B-Rep contact graph infers 0.5 mm bilateral guide rail sliders and clusters repeated sub-mechanisms."""
    # Two identical crank-slider stations stacked along Z on a single base frame, opaque part keys
    base = Box(160, 80, 10).moved(Location((60, 0, -5)))
    shapes = {"p_00": base}
    for s_idx in range(2):
        z0 = 10.0 + 80.0 * s_idx
        # Left & right guide rails rigidly seated on base pillars with 25 mm inner gap (slider width 24 -> 0.5 mm/side)
        pillar = Box(110, 44, z0).moved(Location((100, 0, z0 * 0.5)))
        l_rail = Box(110, 8, 12).moved(Location((100, 16.5, z0 + 6)))
        r_rail = Box(110, 8, 12).moved(Location((100, -16.5, z0 + 6)))
        # Slider centered between rails at Y in [-12, 12], elevated 1 mm above pillar so ONLY bilateral Y walls guide it
        slider = Box(24, 24, 12).moved(Location((100, 0, z0 + 6)))
        # Rotating shaft coaxial with a bore on the pillar
        shaft = Cylinder(5, 16).moved(Location((0, 0, z0 + 4)))
        hub = (Box(24, 24, 8) - Cylinder(5.05, 12)).moved(Location((0, 0, z0 + 4)))
        # Merge pillar + rails via multi-pin or contact to base
        shapes[f"p_{s_idx}_pil"] = pillar
        shapes[f"p_{s_idx}_lr"] = l_rail
        shapes[f"p_{s_idx}_rr"] = r_rail
        shapes[f"p_{s_idx}_sl"] = slider
        shapes[f"p_{s_idx}_sh"] = shaft
        shapes[f"p_{s_idx}_hb"] = hub

    # Simplify: make base + rails a single grounded frame body to isolate bilateral 0.5 mm clearance guide test
    frame_union = base
    for s_idx in range(2):
        z0 = 10.0 + 80.0 * s_idx
        frame_union = frame_union + Box(110, 8, 12).moved(Location((100, 16.5, z0 + 6)))
        frame_union = frame_union + Box(110, 8, 12).moved(Location((100, -16.5, z0 + 6)))
        frame_union = frame_union + (Box(24, 24, 8) - Cylinder(5.05, 12)).moved(Location((0, 0, z0 + 4)))

    pure_shapes = {"k_base": frame_union}
    for s_idx in range(2):
        z0 = 10.0 + 80.0 * s_idx
        pure_shapes[f"k_sl_{s_idx}"] = Box(24, 24, 12).moved(Location((100, 0, z0 + 6)))
        pure_shapes[f"k_sh_{s_idx}"] = Cylinder(5, 16).moved(Location((0, 0, z0 + 4)))

    inferred = infer_assembly_relations(pure_shapes)
    assert inferred["grounded"] == ["k_base"]
    sliders = [j for j in inferred["joints"] if j["kind"] == "slider"]
    assert len(sliders) == 2, inferred["joints"]
    for s_j in sliders:
        assert s_j["fit_type"] == "clearance_guide"
        assert abs(abs(s_j["axis"][0]) - 1.0) < 1e-3
        assert all(abs(ev["gap_mm"] - 0.5) < 0.05 for ev in s_j["evidence"])
    assert len(inferred["repeated_mechanisms"]) >= 1
    assert any(g["count"] == 2 for g in inferred["repeated_mechanisms"])


def test_m3_m4_relations_cli_mount_and_bom_api(tmp_path: Path, monkeypatch):
    """Verify non-destructive `easycad relations set`, `_load_report` overlay, `easycad bom`, and `/api/projects/bom`."""
    monkeypatch.setattr(ws, "ROOT", tmp_path)
    ws.data = {"active": "p1", "projects": {}}

    work = tmp_path / "work"
    work.mkdir()
    (work / "skeleton.py").write_text("STATIONS = 12\nCRANK_R = 25.0\nCONROD_L = 100.0\n", encoding="utf-8")
    code = """
from build123d import Box, Location
show("base", Box(60, 60, 10), "底座", material="steel", part_def="std_base")
show("slider_1", Box(24, 24, 12).moved(Location((0, 0, 16))), "滑块1", material="aluminum", part_def="std_slider")
show("slider_2", Box(24, 24, 12).moved(Location((40, 0, 16))), "滑块2", material="aluminum", part_def="std_slider")
"""
    rev = "b" * 32
    SandboxRunner().run(code, tmp_path / rev, Event(), design=True, skip_step=True)
    (tmp_path / rev / "skeleton.py").write_text("STATIONS = 12\nCRANK_R = 25.0\nCONROD_L = 100.0\n", encoding="utf-8")

    session = ToolSession(
        root=tmp_path,
        work=work,
        context={"revision": rev},
        initial_source=code,
        original=None,
        stop=Event(),
        progress=lambda **kw: None,
    )
    try:
        rel_doc = {
            "grounded": ["base"],
            "joints": [
                {"a": "base", "b": "slider_1", "kind": "slider", "label": "导轨1", "origin": [0, 0, 16], "axis": [1, 0, 0], "limits": [-25, 25]},
                {"a": "base", "b": "slider_2", "kind": "slider", "label": "导轨2", "origin": [40, 0, 16], "axis": [1, 0, 0], "limits": [-25, 25]},
            ],
            "couplings": [{"kind": "phase", "joint_a": 0, "joint_b": 1, "ratio": 1.0, "offset": 0.0}],
        }
        (work / "relations.json").write_text(json.dumps(rel_doc), encoding="utf-8")
        mounted = session.relations(action="set", file="relations.json")
        assert mounted["diagnosis"]["dof"] == 1

        # Drive immediately works through the mounted override without rebuilding geometry!
        driven = session.drive(joint=0, value=15.0)
        moved = {m["key"]: m["translation_mm"] for m in driven["moved_parts"]}
        assert moved["slider_1"][0] == pytest.approx(15.0, abs=1e-4)
        assert moved["slider_2"][0] == pytest.approx(15.0, abs=1e-4)

        bom = session.bom()
        assert bom["total_instances"] == 3
        assert bom["unique_definitions"] == 2
        assert bom["parameters"]["CRANK_R"] == 25.0
        assert bom["parameters"]["STATIONS"] == 12
        by_def = {it["part_def"]: it for it in bom["items"]}
        assert by_def["std_slider"]["count"] == 2
        assert by_def["std_slider"]["total_mass_kg"] > 0
    finally:
        session.close()

    # Verify HTTP /api/projects/bom matches
    ws.data["projects"]["p1"] = {
        "name": "BOM测试",
        "current": rev,
        "draft": None,
        "candidates": [],
        "versions": [{"id": rev, "name": "v1"}],
        "messages": [],
        "locked": [],
    }
    ws.persist()
    client = TestClient(server, base_url="http://127.0.0.1")
    resp = client.get(f"/api/projects/bom?project=p1&version={rev}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["total_instances"] == 3
    assert body["parameters"]["CONROD_L"] == 100.0


def test_v0_independent_4332_point_evaluator_passes_and_catches_fault_d(tmp_path: Path):
    """Independent 4,332-point evaluator verifies exact kinematics and flags Fault D (15 deg phase error on S11)."""
    asm_ok, base_parts = _make_12station_asm(tmp_path)
    # Build synthetic 156-part report structure (36 moving rigid groups + 120 auxiliary instances, 3 tree levels)
    parts = list(base_parts)
    roots = [{"key": "@root", "label": "12-Station Machine", "children": []}]
    # Attach 10 extra rigid/auxiliary instances per station (120 extra -> 157 total)
    extra_joints = list(asm_ok["joints"])
    for i in range(12):
        z = 80.0 * i
        station_node = {
            "key": f"@station_{i + 1:02d}",
            "label": f"Station_{i + 1:02d}",
            "children": [
                {"key": f"@s{i + 1}_crank_grp", "label": "CrankSub", "children": [{"key": f"crank{i}", "children": []}]},
                {"key": f"@s{i + 1}_rod_grp", "label": "RodSub", "children": [{"key": f"rod{i}", "children": []}]},
                {"key": f"@s{i + 1}_slider_grp", "label": "SliderSub", "children": [{"key": f"slider{i}", "children": []}]},
            ],
        }
        for k_idx in range(3):
            mk = f"s{i}_mv_{k_idx}"
            parts.append({"key": mk, "lo": [0, 0, z], "hi": [10, 10, z + 5]})
            extra_joints.append({"a": f"crank{i}", "b": mk, "kind": "rigid", "label": "随动辅件"})
            station_node["children"][0]["children"].append({"key": mk, "children": []})
        for k_idx in range(7):
            fk = f"s{i}_fx_{k_idx}"
            parts.append({"key": fk, "lo": [0, 0, z], "hi": [10, 10, z + 5]})
            extra_joints.append({"a": "frame", "b": fk, "kind": "rigid", "label": "固定辅件"})
            station_node["children"][2]["children"].append({"key": fk, "children": []})
        roots[0]["children"].append(station_node)

    full_asm = evaluate(
        {"grounded": ["frame"], "joints": extra_joints, "couplings": asm_ok["couplings"]},
        parts,
        tmp_path,
    )
    assert not full_asm["issues"]
    rep = {"parts": parts, "roots": roots, "assembly": full_asm}
    ev = evaluate_12station_assembly(rep)
    assert ev["passed"] is True, ev
    assert ev["kinematics"]["total_points"] == 4332
    assert ev["kinematics"]["passed_points"] == 4332
    assert ev["kinematics"]["worst_abs_err_mm"] < 0.01
    assert ev["kinematics"]["phase_anomalies"] == []

    # Fault D: Station 11 phase shifted from 300 deg -> 285 deg (15 deg error)
    asm_bad, _ = _make_12station_asm(tmp_path, fault_d_station11_deg=285.0)
    ev_bad = evaluate_12station_assembly({"parts": base_parts, "roots": roots, "assembly": asm_bad})
    assert ev_bad["passed"] is False
    anoms = ev_bad["kinematics"]["phase_anomalies"]
    assert len(anoms) == 1
    assert anoms[0]["station"] == 11
    assert abs(abs(anoms[0]["phase_error_deg"]) - 15.0) < 0.1


def test_generic_live_acceptance_fixes_prim_clusters_bom_units_fast_cli_and_timeout(tmp_path: Path, monkeypatch):
    """Regression coverage for the 4 generic product defects exposed during live acceptance."""
    from studio.assembly.solver import KinematicChainModel
    from studio.design import agent
    from studio.projects.bom import build_bom_report

    # 1. Prim-style rigid-first spanning tree condenses multi-part moving links into exact 3 rigid clusters
    raw_link = {
        "grounded": ["frame"],
        "joints": [
            {"a": "frame", "b": "crank", "kind": "revolute", "origin": [0, 0, 0], "axis": [0, 0, 1]},
            {"a": "crank", "b": "bush_a", "kind": "revolute", "origin": [25, 0, 0], "axis": [0, 0, 1]},
            {"a": "bush_a", "b": "conrod", "kind": "rigid"},
            {"a": "conrod", "b": "bush_b", "kind": "rigid"},
            {"a": "bush_b", "b": "slider", "kind": "revolute", "origin": [125, 0, 0], "axis": [0, 0, 1]},
            {"a": "frame", "b": "slider", "kind": "slider", "origin": [125, 0, 0], "axis": [1, 0, 0]},
        ],
    }
    asm_link = evaluate(
        raw_link,
        [{"key": k} for k in ("frame", "crank", "bush_a", "conrod", "bush_b", "slider")],
        tmp_path,
    )
    model = KinematicChainModel(asm_link, driver_index=0)
    assert len(model.moving_leaders) == 3
    assert len(model.loop_joints) == 1
    assert model.cluster_of["bush_a"] == model.cluster_of["conrod"] == model.cluster_of["bush_b"]

    # 2. BOM mass unit conversion: 100 mm cube (1e6 mm^3) of steel (7.85 g/cm^3) == 7.85 kg (not 0.00785 kg!)
    bom = build_bom_report(
        {
            "parts": [
                {"key": "cube", "label": "钢块", "part_def": "steel_cube", "material": "steel", "volume": 1_000_000.0},
            ]
        }
    )
    assert bom["estimated_mass_kg"] == pytest.approx(7.85, abs=1e-4)
    assert bom["items"][0]["unit_mass_kg"] == pytest.approx(7.85, abs=1e-4)

    # 3. CLI `easycad build` defaults to fast draft (deferred STEP), while `--step` forces full STEP export
    work = tmp_path / "cli_work"
    work.mkdir()
    (work / "model.py").write_text('from build123d import Box\nshow("b", Box(20, 20, 10), "块")\n', encoding="utf-8")
    sess = ToolSession(
        root=tmp_path,
        work=work,
        context={},
        initial_source="",
        original=None,
        stop=Event(),
        progress=lambda **kw: None,
    )
    try:
        r_default = sess.dispatch("build", {})
        assert r_default["ok"] is True
        assert (r_default.get("exchange") or {}).get("deferred") is True

        r_step = sess.dispatch("build", {"step": True})
        assert r_step["ok"] is True
        assert not (r_step.get("exchange") or {}).get("deferred")
        assert (r_step.get("exchange") or {}).get("valid") is True
    finally:
        sess.close()

    # 4. Agent timeout preserves already-built valid draft revision instead of discarding it!
    class _FakeProc:
        pid = 999999
        stdin = None
        returncode = None

        def poll(self):
            return None

        def wait(self):
            self.returncode = -9
            return -9

    monkeypatch.setenv("EASYCAD_AGENT_TIMEOUT_S", "120")
    # Simulate immediate timeout right after live/existing build revision is present
    ticks = iter([0.0, 200.0, 200.0, 200.0])
    monkeypatch.setattr(agent.time, "monotonic", lambda: next(ticks, 200.0))
    monkeypatch.setattr(agent.subprocess, "Popen", lambda *a, **kw: _FakeProc())
    monkeypatch.setattr(agent.os, "killpg", lambda *a, **kw: None)
    monkeypatch.setattr(agent, "resolve_engine_bin", lambda name: "/bin/echo")

    built_rev = r_step["revision"]
    fake_context = {
        "engine": "agy",
        "revision": built_rev,
        "preview_complete": True,
        "geometry": {"exchange": {"valid": True, "expected": 1, "read": 1}},
        "continuing": [{"version": "other-prev"}],
    }
    reply, returned_rev = agent.run_design(
        tmp_path,
        "测试超时保留草稿",
        fake_context,
        'from build123d import Box\nshow("b", Box(20, 20, 10), "块")\n',
        None,
        Event(),
        lambda **kw: None,
    )
    assert returned_rev == built_rev
    assert "时长上限" in reply and "已保留" in reply

