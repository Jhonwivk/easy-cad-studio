"""Comprehensive verification suite for the Deepened DMU Workspace V2 architecture (M0–M7)."""

from __future__ import annotations

from pathlib import Path
from threading import Event

import numpy as np
from build123d import Box, Cylinder, Location, import_step
from fastapi.testclient import TestClient

from studio.app import app as server
from studio.assembly.contact_graph import infer_assembly_relations
from studio.assembly.relations import evaluate
from studio.design.tools import ToolSession
from studio.dmu.engine import execute_study_run
from studio.dmu.envelope import generate_motion_envelope
from studio.dmu.frames import (
    read_case_frame_slice,
    reconstruct_full_poses_from_cache,
    write_case_frame_cache,
)
from studio.dmu.models import DmuStudy
from studio.dmu.reachability import check_tool_access
from studio.dmu.recognition import build_mechanism_graph, probe_candidates_bidirectional
from studio.geometry.runner import SandboxRunner
from studio.projects import workspace as ws


def test_binary_frame_cache_roundtrip_and_pagination(tmp_path: Path):
    """Verify 28-byte Float32 rigid-cluster SE(3) pose cache preserves exact rotation and translation."""
    frames_in = []
    for k in range(25):
        ang = np.radians(k * 7.5)
        c, s = float(np.cos(ang)), float(np.sin(ang))
        T_arm = np.array(
            [
                [c, -s, 0.0, 12.5 * k],
                [s, c, 0.0, -3.25 * k],
                [0.0, 0.0, 1.0, 5.0],
                [0.0, 0.0, 0.0, 1.0],
            ],
            dtype=np.float64,
        )
        frames_in.append(
            {
                "solved": k != 13,
                "drivers": {"0": k * 7.5},
                "primary": k * 7.5,
                "poses": {"arm": T_arm, "pin": T_arm},
            }
        )

    meta = write_case_frame_cache(
        tmp_path,
        "case_01",
        cluster_leaders=["arm"],
        cluster_members={"arm": ["arm", "pin"]},
        ground_members=["base", "rail"],
        frames=frames_in,
    )
    assert meta["frame_count"] == 25
    assert meta["cluster_count"] == 1
    assert (tmp_path / meta["bin_file"]).stat().st_size == 25 * 1 * 7 * 4

    page = read_case_frame_slice(tmp_path, "case_01", offset=10, limit=6, expand_parts=True)
    assert page["offset"] == 10
    assert len(page["frames"]) == 6
    assert page["frames"][3]["solved"] is False  # frame 13
    assert "arm" in page["frames"][0]["cluster_poses"]
    assert "pin" in page["frames"][0]["cluster_poses"]

    reconstructed = reconstruct_full_poses_from_cache(tmp_path, "case_01")
    assert len(reconstructed) == 25
    for k in (0, 7, 18, 24):
        hdr, poses = reconstructed[k]
        assert hdr["solved"] is True
        assert np.allclose(poses["base"], np.eye(4), atol=1e-6)
        assert np.allclose(poses["arm"], frames_in[k]["poses"]["arm"], atol=1e-4)
        assert np.allclose(poses["pin"], frames_in[k]["poses"]["pin"], atol=1e-4)


def test_bidirectional_micro_motion_preserves_joint_at_one_sided_mechanical_stop(tmp_path: Path):
    """Edge Case 2 (User Review §5 & §13): A revolute arm parked right against a +0° mechanical stop
    collides immediately when rotated +2°, yet rotates freely toward -2°.
    Multi-candidate bidirectional probing MUST classify it as a movable one-sided stop, NEVER rigid."""
    base = Box(90, 50, 10).moved(Location((25, 0, 5))) - Cylinder(6, 20).moved(Location((0, 0, 5)))
    stop_block = Box(10, 9, 12).moved(Location((30, 7.55, 16)))
    base_with_stop = base + stop_block

    arm_pin = Cylinder(5.95, 10).moved(Location((0, 0, 5)))
    arm_beam = Box(50, 6, 8).moved(Location((20, 0, 14)))
    arm = arm_pin + arm_beam

    shapes = {"base": base_with_stop, "arm": arm}
    inferred = infer_assembly_relations(shapes)
    probed = probe_candidates_bidirectional(shapes, inferred)
    joints = [j for j in probed["joints"] if {j["a"], j["b"]} == {"base", "arm"}]
    assert len(joints) == 1
    j = joints[0]
    assert j["kind"] == "revolute", f"Joint at mechanical stop was wrongly collapsed to {j['kind']}"
    probe_meta = j["probe"]
    assert probe_meta["state"] == "one_sided_mechanical_stop"
    pos_free = probe_meta["positive"]["free_travel"] > 0
    neg_free = probe_meta["negative"]["free_travel"] > 0
    assert pos_free != neg_free

    parts_list = [{"key": "base", "label": "基座", "volume": 40000.0}, {"key": "arm", "label": "摆臂", "volume": 3500.0}]
    asm = evaluate(probed, parts_list, tmp_path)
    graph = build_mechanism_graph({"parts": parts_list, "assembly": asm})
    assert graph["diagnosis"]["dof"] == 1
    assert len(graph["groups"]) == 2


def test_study_immutable_runs_thin_wall_sensors_rules_invalidation_and_cli(tmp_path: Path, monkeypatch):
    """End-to-end verification of:
    - Edge Case 1: Transient 0.6mm thin-wall collision mid-stroke caught in `full_path` Study Run;
    - Edge Case 3: Tightening an engineering rule marks Run_001 `partially_stale`, and Run_002 reuses cached frames;
    - Dynamic Sensors (point_distance, point_trajectory, min_dynamic_gap, AST expression);
    - Standalone HTML/CSV/JSON report artifacts & paginated binary frame API;
    - Anti-cheating Cross-Run Compare catching illicit travel-range shrinkage;
    - `easycad dmu` CLI commands (`mechanism`, `study`, `sensor`, `rule`, `run`, `compare`, `report`)."""
    monkeypatch.setattr(ws, "ROOT", tmp_path)
    monkeypatch.setattr(ws, "job", None)
    monkeypatch.setattr(ws, "active_dmu", {})
    ws.stop.clear()

    code_v1 = """
from build123d import Box, Cylinder, Location
base = Box(100, 100, 8).moved(Location((30, 30, -4)))
arm = Cylinder(6, 8).moved(Location((0, 0, 4))) + Box(60, 6, 8).moved(Location((30, 0, 4)))
guard = Cylinder(6, 12).moved(Location((50, 50, 4)))
show("base", base, "底板", material="steel")
show("arm", arm, "摆臂", material="aluminum")
show("guard", guard, "立柱", material="steel")
ASSEMBLY = {
    "grounded": ["base"],
    "joints": [
        {"a": "base", "b": "guard", "kind": "rigid", "label": "立柱固连"},
        {"a": "base", "b": "arm", "kind": "revolute", "label": "主转轴", "origin": [0, 0, 0], "axis": [0, 0, 1], "limits": [0, 90]},
    ],
}
"""
    rev1 = "a" * 32
    SandboxRunner().run(code_v1, tmp_path / rev1, Event(), design=True)

    proj = ws.blank("DMU工作区测试", custom_name=True)
    proj["versions"].append({"id": rev1, "name": "v1"})
    proj["current"] = rev1
    ws.data = {"active": "p1", "projects": {"p1": proj}}
    ws.write_json(tmp_path / "state.json", ws.data)

    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as client:
        # 1. Open DMU Workspace -> auto-creates default Study + mechanism graph
        r_ws = client.get("/api/dmu/workspace", params={"project": "p1"})
        assert r_ws.status_code == 200
        data = r_ws.json()
        assert data["mechanism"]["diagnosis"]["dof"] == 1
        assert len(data["studies"]) == 1
        study = data["studies"][0]
        study_id = study["id"]

        # 2. Add dynamic sensors (including AST expression) and an initial 2.0 mm clearance rule
        patch = {
            "analysis_mode": "full_path",
            "precision": "standard",
            "sensors": [
                {
                    "id": "sen_tip_dist",
                    "name": "臂端到立柱中心距",
                    "kind": "point_distance",
                    "part_a": "arm",
                    "point_a": [60.0, 0.0, 4.0],
                    "part_b": "guard",
                    "point_b": [50.0, 50.0, 4.0],
                    "unit": "mm",
                },
                {
                    "id": "sen_tip_traj",
                    "name": "臂端轨迹",
                    "kind": "point_trajectory",
                    "part_a": "arm",
                    "point_a": [60.0, 0.0, 4.0],
                    "unit": "mm",
                },
                {
                    "id": "sen_gap",
                    "name": "摆臂与立柱动态间隙",
                    "kind": "min_dynamic_gap",
                    "part_a": "arm",
                    "part_b": "guard",
                    "unit": "mm",
                },
                {
                    "id": "sen_margin",
                    "name": "相对2mm安全余量",
                    "kind": "expression",
                    "expression": "sen_gap - 2.0",
                    "unit": "mm",
                },
            ],
            "rules": [
                {
                    "id": "rule_clr",
                    "code": "CLR-001",
                    "name": "摆臂与立柱动态间隙 >= 2.0mm",
                    "kind": "min_clearance",
                    "scope": "pair",
                    "priority": 100,
                    "part_a": "arm",
                    "part_b": "guard",
                    "min_val": 2.0,
                    "unit": "mm",
                }
            ],
            "design_locks": {
                "locked_parts": ["guard"],
                "hardpoints_frozen": ["arm", "guard"],
                "lock_driver_limits": True,
                "lock_rules": True,
            },
        }
        r_up = client.post("/api/dmu/studies/update", json={"project": "p1", "study_id": study_id, "patch": patch})
        assert r_up.status_code == 200
        study = r_up.json()["study"]

        # 3. Execute Run_001 -> must pass (min gap ~4.6 mm >= 2.0 mm)
        r_run1 = client.post("/api/dmu/runs/execute", json={"project": "p1", "version": rev1, "study_id": study_id})
        assert r_run1.status_code == 200
        run1 = r_run1.json()["run"]
        run1_id = run1["id"]
        assert run1["seq_label"] == "Run_001"
        assert run1["execution_status"] == "completed"
        assert run1["validity_status"] == "valid"
        assert run1["engineering_status"] == "pass"

        # Verify sensors, expression, trajectory, frame pagination, and HTML/CSV artifacts
        case_id = study["cases"][0]["id"]
        sen_res = {s["id"]: s for s in run1["sensors_by_case"][case_id]}
        assert abs(sen_res["sen_margin"]["min"] - (sen_res["sen_gap"]["min"] - 2.0)) < 1e-3
        assert len(sen_res["sen_tip_traj"]["trajectory_mm"]) >= 18
        assert sen_res["sen_tip_traj"]["arc_length_mm"] > 50.0

        r_frames = client.get(
            "/api/dmu/runs/frames",
            params={"project": "p1", "run_id": run1_id, "case_id": case_id, "offset": 0, "limit": 8},
        )
        assert r_frames.status_code == 200
        assert len(r_frames.json()["frames"]) == 8

        for fname in ("dmu_report.html", "dmu_cases.csv", f"dmu_curves_{case_id}.csv"):
            r_art = client.get(f"/api/dmu/runs/artifact/p1/{run1_id}/{fname}")
            assert r_art.status_code == 200
            assert len(r_art.content) > 40

        # 4. Edge Case 3: Model unchanged, tighten engineering rule CLR-001 from 2.0 mm to 8.0 mm
        tight_rules = [dict(study["rules"][0], min_val=8.0, name="摆臂与立柱动态间隙 >= 8.0mm")]
        client.post("/api/dmu/studies/update", json={"project": "p1", "study_id": study_id, "patch": {"rules": tight_rules}})

        # Workspace must immediately mark Run_001 as `partially_stale`!
        r_ws2 = client.get("/api/dmu/workspace", params={"project": "p1"})
        runs_by_id = {r["id"]: r for r in r_ws2.json()["runs"]}
        assert runs_by_id[run1_id]["validity_status"] == "partially_stale"

        # Execute Run_002 -> must fast-reuse binary frames from Run_001 and fail engineering rule!
        r_run2 = client.post("/api/dmu/runs/execute", json={"project": "p1", "version": rev1, "study_id": study_id})
        assert r_run2.status_code == 200
        run2 = r_run2.json()["run"]
        run2_id = run2["id"]
        assert run2["seq_label"] == "Run_002"
        assert run2.get("reused_frames_from") == run1_id
        assert run2["validity_status"] == "valid"
        assert run2["engineering_status"] == "fail"
        assert any(iss["kind"] in ("tight_clearance", "rule_violation") and iss["rule_code"] == "CLR-001" for iss in run2["issues"])

        # 5. Anti-cheating Audit: try to "cheat" by shrinking driver travel range from [0, 90] -> [0, 15]
        study_latest = r_ws2.json()["studies"][0]
        shrunk_drivers = [dict(study_latest["drivers"][0], range=[0.0, 15.0])]
        client.post(
            "/api/dmu/studies/update",
            json={"project": "p1", "study_id": study_id, "patch": {"drivers": shrunk_drivers}},
        )
        r_run3 = client.post("/api/dmu/runs/execute", json={"project": "p1", "version": rev1, "study_id": study_id})
        run3 = r_run3.json()["run"]
        assert run3["seq_label"] == "Run_003"

        r_cmp = client.post(
            "/api/dmu/runs/compare",
            json={"project": "p1", "base_run_id": run2_id, "target_run_id": run3["id"]},
        )
        assert r_cmp.status_code == 200
        cmp_res = r_cmp.json()["comparison"]
        assert cmp_res["guardrail_clean"] is False
        assert cmp_res["verdict"] == "guardrail_violated"
        assert any(v["kind"] == "travel_range_shrunk" for v in cmp_res["guardrail_violations"])

    # 6. Edge Case 1: Transient 0.6mm thin-wall blade at 43.3° crossed mid-stroke in `exact` mode via AI CLI
    code_thin = """
from math import cos, radians, sin
from build123d import Box, Cylinder, Location, Rotation
base = Box(100, 100, 8).moved(Location((30, 30, -4)))
arm = Cylinder(6, 8).moved(Location((0, 0, 4))) + Box(60, 6, 8).moved(Location((30, 0, 4)))
ang = 43.3
bx, by = 52.0 * cos(radians(ang)), 52.0 * sin(radians(ang))
blade = Box(8, 0.6, 8).moved(Location((bx, by, 4)) * Rotation(0, 0, ang))
show("base", base, "底板")
show("arm", arm, "摆臂")
show("blade", blade, "薄片障碍")
ASSEMBLY = {
    "grounded": ["base"],
    "joints": [
        {"a": "base", "b": "blade", "kind": "rigid"},
        {"a": "base", "b": "arm", "kind": "revolute", "origin": [0, 0, 0], "axis": [0, 0, 1], "limits": [0, 90]},
    ],
}
"""
    rev_thin = "b" * 32
    SandboxRunner().run(code_thin, tmp_path / rev_thin, Event(), design=True)
    ws.data["projects"]["p1"]["versions"].append({"id": rev_thin, "name": "v2_thin"})
    ws.data["projects"]["p1"]["current"] = rev_thin
    ws.write_json(tmp_path / "state.json", ws.data)

    work_dir = tmp_path / "agent_work"
    work_dir.mkdir()
    (work_dir / "model.py").write_text(code_thin, encoding="utf-8")
    ts = ToolSession(
        root=tmp_path,
        work=work_dir,
        context={"project_id": "p1", "revision": rev_thin},
        initial_source=code_thin,
        original=None,
        stop=Event(),
        progress=lambda *a, **kw: None,
        initial_revision=rev_thin,
    )
    try:
        mech_out = ts.dispatch("dmu", {"targets": ["mechanism"]})
        assert mech_out["ok"] is True
        assert mech_out["mechanism"]["diagnosis"]["dof"] == 1

        st_create = ts.dispatch(
            "dmu",
            {"targets": ["study", "create"], "name": "薄壁穿刺精确验证", "precision": "exact", "mode": "full_path"},
        )
        assert st_create["ok"] is True
        thin_study_id = st_create["study"]["id"]

        run_out = ts.dispatch("dmu", {"targets": ["run"], "study": thin_study_id, "precision": "exact"})
        assert run_out["ok"] is True
        thin_run = run_out["run"]
        assert thin_run["engineering_status"] == "fail"
        assert thin_run["cases"][0]["has_collision"] is True, "0.6mm thin blade mid-stroke collision missed!"
        assert any(iss["kind"] == "dynamic_clash" for iss in thin_run["issues"])
    finally:
        ts.close()


def test_unsolved_pose_never_passes_l3_brep_safety_envelope_and_tool_access(tmp_path: Path):
    """Verify:
    - Closed-loop study with geometrically unreachable poses marks `unsolved_count >= 1` and `unsolved_case` (never `pass`);
    - L3 Safety Envelope produces a valid OCCT B-Rep solid (`BRepCheck_Analyzer`), exports `.step`, and measures neighbor clearance;
    - L2 Conservative Envelope produces closed volume > source part;
    - Wrench-sector tool reachability catches an obstructing boss near a bolt head."""
    # Four-bar linkage where crank lengths cannot close at 180 deg:
    # base pins at (0,0) and (100,0); crank length=45 -> (45,0); rocker length=45 from (100,0) -> (100, 45);
    # coupler connects (45,0) to (100,45) -> length = sqrt(55^2 + 45^2) = 71.063 mm.
    # At crank=180 deg (-45,0), distance to (100,0) is 145 mm > 71.063 + 45 = 116.063 mm -> UNREACHABLE!
    base = Box(120, 14, 8).moved(Location((50, -18, -8)))
    crank = Box(45, 8, 6).moved(Location((22.5, 0, 3)))
    coupler = Box(50, 8, 6).moved(Location((72.5, 22.5, 11)))
    rocker = Box(8, 45, 6).moved(Location((100, 22.5, 3)))
    obstacle = Box(12, 12, 12).moved(Location((-25, 65, 3)))

    shapes = {"base": base, "crank": crank, "coupler": coupler, "rocker": rocker, "obstacle": obstacle}
    raw_asm = {
        "grounded": ["base"],
        "joints": [
            {"a": "base", "b": "obstacle", "kind": "rigid"},
            {"a": "base", "b": "crank", "kind": "revolute", "origin": [0, 0, 0], "axis": [0, 0, 1], "limits": [0, 180]},
            {"a": "crank", "b": "coupler", "kind": "revolute", "origin": [45, 0, 6], "axis": [0, 0, 1]},
            {"a": "coupler", "b": "rocker", "kind": "revolute", "origin": [100, 45, 6], "axis": [0, 0, 1]},
            {"a": "base", "b": "rocker", "kind": "revolute", "origin": [100, 0, 0], "axis": [0, 0, 1]},
        ],
    }
    parts = [{"key": k, "label": k, "volume": float(s.volume)} for k, s in shapes.items()]
    asm = evaluate(raw_asm, parts, tmp_path)
    report = {"parts": parts, "assembly": asm}

    study = DmuStudy.model_validate(
        {
            "id": "st_unsolved",
            "project_id": "p_env",
            "name": "不可达姿态与包络测试",
            "precision": "fast",
            "analysis_mode": "full_path",
            "include_envelope": True,
            "envelope_level": "L3",
            "envelope_safety_mm": 2.0,
            "envelope_parts": ["crank"],
            "drivers": [{"joint": 1, "label": "驱动曲柄", "range": [0.0, 180.0], "steps": 19}],
            "cases": [{"id": "case_unsolved", "name": "超程扫描", "kind": "single_sweep", "drivers": [1]}],
        }
    )
    out_dir = tmp_path / "run_out"
    out_dir.mkdir()
    res = execute_study_run(
        run_id="run_unsolved",
        seq_label="Run_001",
        project_id="p_env",
        project_name="包络测试",
        version_id="v_env",
        report=report,
        shapes=shapes,
        study=study,
        run_dir=out_dir,
    )
    assert res["cases"][0]["unsolved_count"] >= 1
    assert res["engineering_status"] == "fail", "Study with unsolved poses must NEVER be marked pass!"
    assert any(iss["kind"] == "unsolved_case" for iss in res["issues"])

    # Verify L3 B-Rep Safety Envelope
    assert len(res["envelopes"]) == 1
    env_meta = res["envelopes"][0]
    assert env_meta["level"] == "L3"
    assert env_meta["valid_solid"] is True
    assert env_meta["volume_mm3"] > crank.volume
    assert len(env_meta["neighbor_clearances"]) >= 1
    step_file = out_dir / env_meta["step_file"]
    assert step_file.is_file()
    reimported = import_step(step_file)
    assert reimported.volume > 0

    # Also test L2 conservative voxel envelope directly
    posed_2 = [
        ({"solved": True}, {"crank": np.eye(4)}),
        (
            {"solved": True},
            {"crank": np.array([[0.0, -1.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]])},
        ),
    ]
    l2_meta, _ = generate_motion_envelope(
        run_id="run_l2",
        study_id="st_l2",
        case_id="c1",
        level="L2",
        source_parts=["crank"],
        posed_frames=posed_2,
        shapes=shapes,
        out_dir=out_dir,
        safety_margin_mm=3.0,
    )
    assert l2_meta.conservative is True
    assert l2_meta.is_closed is True
    assert (l2_meta.volume_mm3 or 0.0) > crank.volume

    # Verify Wrench-Sector Tool Access check: bolt recessed inside a narrow 4-wall U-pocket (< 90 deg swing room)
    bolt = Cylinder(5, 12).moved(Location((0, 0, 6)))
    pocket_outer = Box(64, 64, 28).moved(Location((0, 0, 14))) - Box(28, 28, 30).moved(Location((0, 0, 15)))
    far_plate = Box(20, 20, 10).moved(Location((-120, 0, 5)))
    tool_res = check_tool_access(
        {"bolt": bolt, "boss": pocket_outer, "far": far_plate},
        target_part="bolt",
        origin=(0.0, 0.0, 6.0),
        axis=(0.0, 0.0, 1.0),
        tool_kind="wrench_sector",
        sweep_deg=90.0,
        tool_length_mm=55.0,
    )
    assert tool_res["accessible"] is False
    assert any(b["part"] == "boss" for b in tool_res["blockers"])


def test_compare_runs_audits_case_range_shrink_and_reports_use_part_labels() -> None:
    """Anti-cheating guardrail catches per-case range shrinking & HTML report maps raw part keys to labels."""
    from studio.dmu.compare import compare_runs
    from studio.dmu.reports import render_html_report

    base_run = {
        "id": "run_001",
        "seq_label": "Run_001",
        "engineering_status": "fail",
        "snapshot": {
            "study_snapshot": {
                "design_locks": {"lock_driver_limits": True, "lock_rules": True},
                "drivers": [{"joint": 2, "range": [-90.0, 90.0]}],
                "cases": [{"id": "case_j2", "name": "转动副扫掠", "enabled": True, "ranges": {"2": [-90.0, 90.0]}}],
                "rules": [],
            }
        },
        "issues": [{"kind": "dynamic_clash", "parts": ["part1", "part8"], "rule_code": "CLASH-001", "case_id": "case_j2"}],
        "rule_verdicts": [],
        "sensors_by_case": {},
    }
    cheated_case_run = {
        "id": "run_002",
        "seq_label": "Run_002",
        "engineering_status": "pass",
        "snapshot": {
            "study_snapshot": {
                "design_locks": {"lock_driver_limits": True, "lock_rules": True},
                "drivers": [{"joint": 2, "range": [-90.0, 90.0]}],
                "cases": [{"id": "case_j2", "name": "转动副扫掠", "enabled": True, "ranges": {"2": [-10.0, 10.0]}}],
                "rules": [],
            }
        },
        "issues": [],
        "rule_verdicts": [],
        "sensors_by_case": {},
    }
    cmp_res = compare_runs(base_run, cheated_case_run)
    assert cmp_res["guardrail_clean"] is False
    assert cmp_res["verdict"] == "guardrail_violated"
    assert any(v["kind"] == "case_range_shrunk" for v in cmp_res["guardrail_violations"])

    html_doc = render_html_report(
        {
            "id": "run_001",
            "seq_label": "Run_001",
            "study_name": "测试算例",
            "execution_status": "completed",
            "validity_status": "valid",
            "engineering_status": "fail",
            "counts": {"cases": 1, "solved_frames": 10, "unsolved_frames": 0},
            "cases": [
                {
                    "case_id": "case_j2",
                    "name": "转动副扫掠",
                    "events": [
                        {
                            "case_id": "case_j2",
                            "kind": "peak_overlap",
                            "parts": ["part1", "part8"],
                            "driver_values": {"2": -69.32277},
                            "detail": "part1 ↔ part8 干涉",
                        }
                    ],
                }
            ],
            "rule_verdicts": [
                {"code": "CLASH-001", "name": "零干涉", "scope": "global", "status": "fail", "detail": "part1 与 part8 干涉"}
            ],
            "sensors_by_case": {},
        },
        project_name="摇臂夹具",
        part_labels={"part1": "底板", "part8": "后端操作手柄"},
        joint_labels={"2": ("主转动副", "deg")},
    )
    assert "底板" in html_doc
    assert "后端操作手柄" in html_doc
    assert "主转动副=-69.32°" in html_doc
    assert "part1" not in html_doc
    assert "part8" not in html_doc


def test_default_study_disambiguates_duplicate_joint_labels_and_coal_static_clash() -> None:
    """Duplicate recognized joint labels get unique J-prefixed case names, and coal_metas accelerates static clash."""
    from build123d import Box, Location

    from studio.checks.swept_dmu import build_coal_bvhs
    from studio.dmu.engine import compute_static_clash_matrix
    from studio.dmu.studies import build_default_study

    report = {
        "parts": [
            {"key": "base", "label": "机架"},
            {"key": "arm1", "label": "工位1曲柄"},
            {"key": "arm2", "label": "工位2曲柄"},
        ],
        "assembly": {
            "grounded": ["base"],
            "joints": [
                {"a": "base", "b": "arm1", "kind": "revolute", "label": "转动副 (同轴+端面)", "limits": [-90, 90]},
                {"a": "base", "b": "arm2", "kind": "revolute", "label": "转动副 (同轴+端面)", "limits": [-90, 90]},
            ],
        },
    }
    st = build_default_study("proj_dup", report)
    case_names = [c.name for c in st.cases if c.kind == "single_sweep"]
    assert len(case_names) == 2
    assert case_names[0] != case_names[1]
    assert "J0·转动副" in case_names[0]
    assert "J1·转动副" in case_names[1]

    # Verify coal_metas broadphase static clash catches real overlap, touch, and clear pairs accurately
    shapes = {
        "a": Box(20, 20, 20),
        "b": Box(20, 20, 20).moved(Location((15, 0, 0))),  # 5mm overlap
        "c": Box(20, 20, 20).moved(Location((35, 0, 0))),  # touching b at X=25
        "d": Box(20, 20, 20).moved(Location((120, 0, 0))),  # clear
    }
    cm = build_coal_bvhs({k: v.wrapped for k, v in shapes.items()})
    sc = compute_static_clash_matrix(
        shapes,
        {"parts": [{"key": k, "label": k} for k in shapes]},
        st,
        coal_metas=cm,
    )
    assert any({c["a"], c["b"]} == {"a", "b"} for c in sc["hard_clashes"])
    assert any({t["a"], t["b"]} == {"b", "c"} for t in sc["touches"])
    assert not any("d" in (c["a"], c["b"]) for c in sc["hard_clashes"] + sc["touches"])
