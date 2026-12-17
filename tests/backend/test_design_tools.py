"""Regression tests for task-local synchronous verification tools, RPC bridge and renderer."""

import json
import os
import subprocess
import sys
from pathlib import Path
from threading import Event

import pytest
from build123d import Box, Cylinder, Pos
from PIL import Image

from studio.assembly.relations import evaluate
from studio.design import agent, tools
from studio.geometry.mesh import mesh
from studio.geometry.render import render_views
from studio.projects.storage import write_json


def _write_part_assets(geo: Path, key: str, shape, *, label: str, color: str = "#6d8aa3") -> dict:
    geo.mkdir(parents=True, exist_ok=True)
    old = os.getcwd()
    os.chdir(geo)
    try:
        diameters = mesh(shape, f"p-{key}.json")
    finally:
        os.chdir(old)
    box = shape.bounding_box()
    return {
        "key": key,
        "label": label,
        "color": color,
        "lo": list(box.min),
        "hi": list(box.max),
        "volume": shape.volume,
        "diameters": diameters,
        "solids": len(shape.solids()),
        "topology": 2,
    }


def _seed_revision(root: Path, ident: str, *, with_assembly: bool = True) -> dict:
    geo = root / ident / "geometry"
    a = _write_part_assets(geo, "base", Box(20, 20, 10), label="底座", color="#4f7cac")
    b = _write_part_assets(geo, "pin", Pos(15, 0, 0) * Cylinder(4, 14), label="销轴", color="#c97d60")
    parts = [a, b]
    report = {
        "parts": parts,
        "roots": [{"key": "base", "children": []}, {"key": "pin", "children": []}],
        "pairs": [],
        "exchange": {"expected": 2, "read": 2, "valid": True},
        "complete": True,
        "requirements": [{"keys": ["base", "pin"], "mm": 1.0}],
    }
    if with_assembly:
        report["assembly"] = evaluate(
            {
                "grounded": ["base"],
                "joints": [
                    {
                        "kind": "revolute",
                        "a": "base",
                        "b": "pin",
                        "label": "销铰",
                        "origin": [15, 0, 0],
                        "axis": [0, 0, 1],
                        "limits": [-45, 45],
                    }
                ],
            },
            parts,
            geo,
        )
    write_json(geo / "report.json", report)
    return report


def test_cli_help_and_unknown_command(tmp_path):
    bin_dir = tools.install_cli(tmp_path)
    exe = str(bin_dir / "easycad")

    all_help = subprocess.run([exe, "help"], capture_output=True, text=True, check=True)
    doc = json.loads(all_help.stdout)
    assert doc["ok"] is True
    assert set(doc["commands"]) == set(tools.TOOL_SPECS)
    assert set(doc["topics"]) == set(tools.HELP_TOPICS)

    one_help = subprocess.run([exe, "help", "measure"], capture_output=True, text=True, check=True)
    measure_doc = json.loads(one_help.stdout)
    assert measure_doc["ok"] is True
    assert measure_doc["command"] == "measure"
    assert "distance_mm" in measure_doc["output"]

    topic_help = subprocess.run([exe, "help", "assembly"], capture_output=True, text=True, check=True)
    topic_doc = json.loads(topic_help.stdout)
    assert topic_doc["ok"] is True
    assert topic_doc["topic"] == "assembly"
    assert "joints" in topic_doc["schema"]

    bad = subprocess.run([exe, "nonexistent"], capture_output=True, text=True)
    assert bad.returncode == 1
    assert json.loads(bad.stdout)["ok"] is False


def test_render_views_real_geometry_and_overlap(tmp_path):
    geo = tmp_path / "geometry"
    p1 = _write_part_assets(geo, "block", Box(20, 12, 8), label="底座", color="#4f7cac")
    p2 = _write_part_assets(geo, "peg", Pos(8, 0, 0) * Cylinder(5, 16), label="立柱", color="#c97d60")
    overlap_shape = Box(20, 12, 8) & (Pos(8, 0, 0) * Cylinder(5, 16))
    old = os.getcwd()
    os.chdir(geo)
    try:
        mesh(overlap_shape, "x-0.json")
    finally:
        os.chdir(old)

    out = tmp_path / "views.png"
    info = render_views(geo, {"parts": [p1, p2]}, out, overlap_files=[geo / "x-0.json"])
    assert out.is_file()
    assert info["views"] == ["iso", "front", "right", "top"]
    assert info["overlaps_highlighted"] == 1
    with Image.open(out) as img:
        assert img.size == (info["width"], info["height"])
        assert img.width == 1200


def test_synchronous_rpc_tools_end_to_end(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    root.mkdir()
    base_rev = "a" * 32
    _seed_revision(root, base_rev)

    def fake_run(self, source, folder, cancel, publish=lambda r: None, **kwargs):
        if kwargs.get("inspection"):
            _, spec = kwargs["inspection"]
            (folder / "geometry").mkdir(parents=True, exist_ok=True)
            overlap = Box(20, 20, 10) & (Pos(12, 0, 0) * Cylinder(4, 14))
            old = os.getcwd()
            os.chdir(folder / "geometry")
            try:
                mesh(overlap, "x-0.json")
            finally:
                os.chdir(old)
            return {
                "total": 1,
                "excluded": 0,
                "tested": 1,
                "unknown": 0,
                "invalid": [],
                "pairs": [
                    {
                        "a": "base",
                        "b": "pin",
                        "state": "overlap",
                        "overlap": 42.5,
                        "distance": 0,
                        "bounds": [[11, -4, -5], [10, 4, 5]],
                        "mesh": "x-0.json",
                    }
                ],
                "targets": [{"keys": ["base", "pin"], "mm": 1.0, "actual": 0.0, "met": False}],
                "recheck": {
                    "a": "base",
                    "b": "pin",
                    "state": "clear",
                    "distance": 1.0,
                }
                if spec.get("focus")
                else None,
            }
        report = _seed_revision(folder.parent, folder.name)
        publish(report)
        return report

    monkeypatch.setattr(tools.SandboxRunner, "run", fake_run)

    driver = """
import json, subprocess, sys
from pathlib import Path

sys.stdin.read()

def run(*args, expect_ok=True):
    res = subprocess.run(["easycad", *args], capture_output=True, text=True)
    data = json.loads(res.stdout)
    assert data["ok"] is expect_ok, (args, res.returncode, data)
    return data

# 1. Inspect existing revision before editing model.py
pre = run("inspect")
assert len(pre["parts"]) == 2

# 2. Edit model.py and synchronously build + check + inspect + measure + drive + render
Path("model.py").write_text("# updated design\\nshow('base', None)\\n", encoding="utf-8")
built = run("build")
assert built["reused"] is False
assert len(built["parts"]) == 2

checked = run("check")
assert checked["overlap_count"] == 1
assert checked["overlaps"][0]["overlap_mm3"] == 42.5
assert checked["recheck"]["previous_overlap_mm3"] == 99.0

faces = run("inspect", "--part", "pin", "--kind", "faces", "--limit", "10")
assert faces["counts"]["faces"] > 0

dist = run("measure", "base", "pin")
assert abs(dist["distance_mm"] - 1.0) < 1e-4, dist

driven = run("drive", "--joint", "0", "--value", "30")
assert driven["unit"] == "deg"
assert any(p["key"] == "pin" and abs(p["rotation_deg"] - 30.0) < 1e-3 for p in driven["moved_parts"])

rendered = run("render", "--views", "iso,top", "--overlaps", "--out", "check.png")
assert rendered["overlaps_highlighted"] == 1
assert Path("check.png").is_file()

# 3. Path traversal must be rejected
run("render", "--out", "../escape.png", expect_ok=False)

# 4. Out-of-range joint limit must be rejected with ok=False
run("drive", "--joint", "0", "--value", "90", expect_ok=False)

print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "已自检完成"}}))
"""

    original_popen = subprocess.Popen
    statuses = []

    def fake_popen(cmd, **options):
        assert cmd[:2] == ["codex", "exec"]
        return original_popen([sys.executable, "-IB", "-c", driver], **options)

    monkeypatch.setattr(agent.subprocess, "Popen", fake_popen)
    reply, rev = agent.run_design(
        root,
        "修改并自检",
        {
            "name": "测试",
            "revision": base_rev,
            "issue": {"a": "base", "b": "pin", "overlap": 99.0},
        },
        "# initial",
        None,
        Event(),
        lambda **kw: statuses.append(kw.get("status")),
    )
    assert reply == "已自检完成"
    assert rev is not None and rev != base_rev
    assert "已完成轮中核验" in statuses


def test_fallback_build_when_agent_edits_without_calling_cli(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    root.mkdir()

    def fake_run(self, source, folder, cancel, publish=lambda r: None, **kwargs):
        report = _seed_revision(folder.parent, folder.name)
        publish(report)
        return report

    monkeypatch.setattr(tools.SandboxRunner, "run", fake_run)

    driver = """
import json, sys
from pathlib import Path
sys.stdin.read()
Path("model.py").write_text("# edited directly without calling easycad build\\n", encoding="utf-8")
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "已保存源码"}}))
"""
    original_popen = subprocess.Popen

    def fake_popen(cmd, **options):
        return original_popen([sys.executable, "-IB", "-c", driver], **options)

    monkeypatch.setattr(agent.subprocess, "Popen", fake_popen)
    reply, rev = agent.run_design(
        root, "生成模型", {"name": "测试"}, "", None, Event(), lambda **kw: None
    )
    assert reply == "已保存源码"
    assert rev is not None


def test_readonly_inspect_does_not_create_candidate(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    root.mkdir()
    base_rev = "b" * 32
    _seed_revision(root, base_rev)

    driver = """
import json, subprocess, sys
sys.stdin.read()
res = subprocess.run(["easycad", "measure", "base", "pin"], capture_output=True, text=True, check=True)
data = json.loads(res.stdout)
assert data["ok"] is True
assert data["revision"] == "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
assert abs(data["distance_mm"] - 1.0) < 1e-4
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "最小距离 1 mm"}}))
"""
    original_popen = subprocess.Popen

    def fake_popen(cmd, **options):
        return original_popen([sys.executable, "-IB", "-c", driver], **options)

    monkeypatch.setattr(agent.subprocess, "Popen", fake_popen)
    reply, rev = agent.run_design(
        root,
        "这两个零件有间隙吗？",
        {"name": "测试", "revision": base_rev},
        "# unchanged",
        None,
        Event(),
        lambda **kw: None,
    )
    assert reply == "最小距离 1 mm"
    assert rev is None


def test_gemini_engine_stream_json_and_rpc(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    root.mkdir()
    base_rev = "c" * 32
    _seed_revision(root, base_rev)

    driver = """
import json, subprocess, sys
sys.stdin.read()
print(json.dumps({"type": "init", "model": "gemini-2.5-pro"}), flush=True)
print(json.dumps({"type": "message", "role": "assistant", "content": "先检查一下", "delta": True}), flush=True)
print(json.dumps({"type": "tool_use", "tool_name": "run_shell_command"}), flush=True)
res = subprocess.run(["easycad", "measure", "base", "pin"], capture_output=True, text=True, check=True)
assert json.loads(res.stdout)["ok"] is True
print(json.dumps({"type": "message", "role": "assistant", "content": "实测最小距离 ", "delta": True}), flush=True)
print(json.dumps({"type": "message", "role": "assistant", "content": "1.0 mm。", "delta": True}), flush=True)
print(json.dumps({"type": "result", "status": "success"}), flush=True)
"""
    original_popen = subprocess.Popen
    captured_cmd = []

    def fake_popen(cmd, **options):
        captured_cmd.extend(cmd)
        return original_popen([sys.executable, "-IB", "-c", driver], **options)

    monkeypatch.setattr(agent.subprocess, "Popen", fake_popen)
    reply, rev = agent.run_design(
        root,
        "最小距离多少？",
        {"name": "测试", "engine": "gemini", "revision": base_rev},
        "# unchanged",
        None,
        Event(),
        lambda **kw: None,
    )
    assert captured_cmd[0] == "gemini"
    assert "--output-format" in captured_cmd and "stream-json" in captured_cmd
    assert reply == "实测最小距离 1.0 mm。"
    assert rev is None


def test_agy_engine_stream_json_and_rpc(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    root.mkdir()
    base_rev = "d" * 32
    _seed_revision(root, base_rev)

    driver = """
import json, subprocess, sys
print(json.dumps({"event": "init", "conversation_id": "abc"}), flush=True)
res = subprocess.run(["easycad", "measure", "base", "pin"], capture_output=True, text=True, check=True)
assert json.loads(res.stdout)["ok"] is True
print(json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": "已核对 "}}), flush=True)
print(json.dumps({"event": "result", "status": "SUCCESS", "response": "已核对最小距离 1.0 mm。"}), flush=True)
"""
    original_popen = subprocess.Popen
    captured_cmd = []

    def fake_popen(cmd, **options):
        captured_cmd.extend(cmd)
        return original_popen([sys.executable, "-IB", "-c", driver], **options)

    monkeypatch.setattr(agent.subprocess, "Popen", fake_popen)
    reply, rev = agent.run_design(
        root,
        "最小距离多少？",
        {"name": "测试", "engine": "agy", "revision": base_rev},
        "# unchanged",
        None,
        Event(),
        lambda **kw: None,
    )
    assert Path(captured_cmd[0]).name == "agy"
    assert any(arg.startswith("--print=") and "最小距离多少？" in arg for arg in captured_cmd)
    assert "stream-json" in captured_cmd
    assert reply == "已核对最小距离 1.0 mm。"
    assert rev is None


def test_posed_measure_and_clearance_parsing(tmp_path):
    root = tmp_path / "projects"
    work = tmp_path / "work"
    root.mkdir()
    work.mkdir()
    rev = "e" * 32
    geo = root / rev / "geometry"
    geo.mkdir(parents=True)

    arm = Pos(30, 0, 10) * Box(60, 10, 8)
    stop = Pos(50, 50, 10) * Box(12, 12, 12)
    base = Box(20, 20, 10)
    old = os.getcwd()
    os.chdir(geo)
    try:
        mesh(base, "p-base.json")
        mesh(arm, "p-arm.json")
        mesh(stop, "p-stop.json")
    finally:
        os.chdir(old)

    parts = [
        {"key": "base", "label": "底座", "lo": [-10, -10, -5], "hi": [10, 10, 5]},
        {"key": "arm", "label": "摆臂", "lo": [0, -5, 6], "hi": [60, 5, 14]},
        {"key": "stop", "label": "挡块", "lo": [44, 44, 4], "hi": [56, 56, 16]},
    ]
    assembly = evaluate(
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
        geo,
    )
    (geo / "report.json").write_text(
        json.dumps({"parts": parts, "assembly": assembly, "complete": True}, ensure_ascii=False),
        encoding="utf-8",
    )

    session = tools.ToolSession(
        root=root,
        work=work,
        context={"revision": rev},
        initial_source="",
        original=None,
        stop=Event(),
        progress=lambda **kw: None,
    )
    try:
        d0 = session.measure(op="distance", raw_targets=["arm", "stop"])
        d45 = session.measure(op="distance", raw_targets=["arm", "stop"], joint=0, value=45.0)
        assert "pose" not in d0
        assert d45["pose"]["joint"] == 0
        assert d45["pose"]["value"] == 45.0
        assert d45["pose"]["unit"] == "deg"
        assert 0.5 < d45["distance_mm"] < d0["distance_mm"]

        # CLI-style dispatch with --joint and --value
        dispatched = session.dispatch("measure", {"op": "distance", "joint": "0", "value": "45", "targets": ["arm", "stop"]})
        assert dispatched["ok"] is True
        assert dispatched["distance_mm"] == pytest.approx(d45["distance_mm"], abs=1e-6)

        with pytest.raises(ValueError, match="同时提供"):
            session.measure(op="distance", raw_targets=["arm", "stop"], joint=0)
        with pytest.raises(ValueError, match="仅配合 --sweep"):
            session.drive(joint=0, value=30.0, clearance="arm:stop")

        assert tools._parse_clearance_pairs("arm:stop,base:stop", {"base", "arm", "stop"}) == [
            ("arm", "stop"),
            ("base", "stop"),
        ]
        assert tools._parse_clearance_pairs("arm,stop", {"base", "arm", "stop"}) == [("arm", "stop")]
        with pytest.raises(ValueError, match="同一零件"):
            tools._parse_clearance_pairs("arm:arm", {"arm", "stop"})
        with pytest.raises(ValueError, match="找不到实体零件"):
            tools._parse_clearance_pairs("arm:missing", {"arm", "stop"})
    finally:
        session.close()


def test_agy_thinking_and_action_steps_separation(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    root.mkdir()
    base_rev = "f" * 32
    _seed_revision(root, base_rev)

    long_answer = "已完成全部几何核验。" + ("详细尺寸满足公差要求。" * 45)
    driver = f"""
import json, sys
print(json.dumps({{"event": "init", "conversation_id": "t1"}}), flush=True)
print(json.dumps({{"event": "step_update", "step_update": {{"step_index": 1, "state": "ACTIVE", "step_type": "thinking", "text_delta": "先分析底板 140x90 约束\\n"}}}}), flush=True)
print(json.dumps({{"event": "step_update", "step_update": {{"step_index": 1, "state": "DONE", "step_type": "thinking", "text_delta": "再检查支耳对称性", "duration_seconds": 2.4}}}}), flush=True)
print(json.dumps({{"event": "step_update", "step_update": {{"step_index": 2, "state": "ACTIVE", "step_type": "tool", "tool_name": "edit_file", "tool_info": {{"name": "edit_file", "parameters": {{"Path": "model.py"}}}}}}}}), flush=True)
print(json.dumps({{"event": "step_update", "step_update": {{"step_index": 2, "state": "DONE", "step_type": "tool", "tool_name": "edit_file"}}}}), flush=True)
print(json.dumps({{"event": "step_update", "step_update": {{"step_index": 3, "state": "ACTIVE", "step_type": "agent_response", "text_delta": {json.dumps(long_answer)}}}}}), flush=True)
print(json.dumps({{"event": "result", "status": "SUCCESS", "response": {json.dumps(long_answer)}}}), flush=True)
"""
    original_popen = subprocess.Popen
    updates: list[dict] = []

    def fake_popen(cmd, **options):
        return original_popen([sys.executable, "-IB", "-c", driver], **options)

    monkeypatch.setattr(agent.subprocess, "Popen", fake_popen)
    reply, rev = agent.run_design(
        root,
        "分析约束",
        {"name": "测试", "engine": "agy", "revision": base_rev},
        "# unchanged",
        None,
        Event(),
        lambda **kw: updates.append(kw),
    )
    assert reply == long_answer
    assert rev is None
    think_updates = [u for u in updates if "thinking" in u]
    assert think_updates
    assert "先分析底板 140x90 约束" in think_updates[-1]["thinking"]
    assert "再检查支耳对称性" in think_updates[-1]["thinking"]
    assert think_updates[-1]["thinking_ms"] >= 2400
    # Thinking text must never leak into answer note, and note must not be truncated to 400 chars
    note_updates = [u["note"] for u in updates if "note" in u]
    assert note_updates and len(note_updates[-1]) > 450
    assert all("先分析底板" not in n for n in note_updates)
    step_kinds = [u["step"]["kind"] for u in updates if "step" in u]
    assert "intent" in step_kinds and "think" in step_kinds and "code" in step_kinds


def test_live_draft_watcher_streams_preview_and_reuses_on_build(tmp_path, monkeypatch):
    import time

    root = tmp_path / "projects"
    work = tmp_path / "work"
    root.mkdir()
    work.mkdir()
    run_calls = []

    def fake_run(self, source, folder, cancel, publish=lambda r: None, **kwargs):
        run_calls.append(source)
        partial = {"parts": [{"key": "base", "label": "底座"}], "roots": [], "pairs": [], "complete": False}
        publish(partial)
        report = _seed_revision(folder.parent, folder.name)
        publish(report)
        return report

    monkeypatch.setattr(tools.SandboxRunner, "run", fake_run)
    events: list[dict] = []
    session = tools.ToolSession(
        root=root,
        work=work,
        context={"name": "实时建模"},
        initial_source="",
        original=None,
        stop=Event(),
        progress=lambda **kw: events.append(kw),
    )
    try:
        # 1. Incomplete syntax mid-edit must be silently ignored without spawning SandboxRunner
        (work / "model.py").write_text("def broken(:\n", encoding="utf-8")
        session.tick_live_preview()
        session._observed_since = time.monotonic() - 0.5
        session.tick_live_preview()
        assert run_calls == []
        assert session.build_error == ""

        # 2. Valid Python save triggers background live preview after debounce
        valid_code = "show('base', Box(10, 10, 5))\n"
        (work / "model.py").write_text(valid_code, encoding="utf-8")
        session.tick_live_preview()
        session._observed_since = time.monotonic() - 0.5
        session.tick_live_preview()
        assert session._live_thread is not None
        session._live_thread.join(timeout=5.0)

        assert len(run_calls) == 1
        assert any("preview" in e for e in events)
        assert any(e.get("step", {}).get("kind") == "preview" for e in events)

        # 3. Subsequent explicit easycad build adopts the already-built live preview without running twice
        built = session.build()
        assert len(run_calls) == 1
        assert built["reused"] is False
        assert built["revision"] == session.revision
    finally:
        session.close()
