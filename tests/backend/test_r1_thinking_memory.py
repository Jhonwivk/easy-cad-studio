"""R1 tests: modeling memory store, multi-entry thinking accumulation, and design memory API."""

from __future__ import annotations

import json
import shutil
import time
from threading import Event

import pytest
from fastapi.testclient import TestClient

from studio.app import app as server
from studio.design import conversation
from studio.design.memory import delete_memory, list_memories, save_memory, search_memories
from studio.projects import workspace as ws


def test_memory_store_crud_and_search_with_explicit_root(tmp_path):
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    root_a.mkdir()
    root_b.mkdir()

    assert list_memories(root_a) == []
    assert not (root_a / "memories.json").exists()

    with pytest.raises(ValueError):
        save_memory(root_a, title="  ", problem="p", solution="s")

    m1 = save_memory(
        root_a,
        title="圆角半径过大导致布尔失败",
        problem="边长 2mm 处使用 fillet(3.0) 触发 BRep_API 异常",
        solution="先检查最小相邻边长，将倒角控制在最小边长的 40% 以内",
        tags=["fillet", "拓扑稳定性", "fillet"],
        project_id="proj-1",
        project_name="支架工程",
        source_version="rev1",
    )
    time.sleep(0.01)
    m2 = save_memory(
        root_a,
        title="旋转扫描截面需与路径首切线正交",
        problem="sweep 时草图平面未对齐路径切线导致自交",
        solution="使用 Plane(origin=path @ 0, z_dir=path % 0) 定位轮廓平面",
        tags=["sweep", "截面定位"],
        project_id="proj-1",
    )

    assert (root_a / "memories.json").is_file()
    assert not (root_b / "memories.json").exists()
    assert list_memories(root_b) == []

    listed = list_memories(root_a, limit=10)
    assert [m["id"] for m in listed] == [m2["id"], m1["id"]]
    assert m1["tags"] == ["fillet", "拓扑稳定性"]

    # Keyword + tag + CJK bigram search
    res_fillet = search_memories(root_a, "fillet 倒角")
    assert len(res_fillet) >= 1
    assert res_fillet[0]["id"] == m1["id"]

    res_sweep = search_memories(root_a, "截面定位")
    assert len(res_sweep) >= 1
    assert res_sweep[0]["id"] == m2["id"]

    assert search_memories(root_a, "完全不存在的关键词xyz999") == []
    assert [m["id"] for m in search_memories(root_a, "   ")] == [m2["id"], m1["id"]]

    assert delete_memory(root_a, m1["id"]) is True
    assert delete_memory(root_a, m1["id"]) is False
    assert [m["id"] for m in list_memories(root_a)] == [m2["id"]]


def test_workspace_upsert_job_thinking_preserves_multi_entry_chronological_order(monkeypatch):
    monkeypatch.setattr(ws, "job", {"id": "j1", "thinking": "", "thinking_active": False, "thinking_ms": 0})
    try:
        ws.upsert_job_thinking({"id": "t0-think-1", "seq": 1, "title": "步骤1", "text": "分析输入几何", "active": True})
        ws.upsert_job_thinking({"id": "t0-think-1", "seq": 1, "text": "分析输入几何并检查干涉", "active": False, "duration_ms": 320})
        ws.upsert_job_thinking({"id": "t0-think-2", "seq": 2, "title": "步骤2", "text": "调整壁厚与倒角", "active": True})
        ws.upsert_job_thinking({"id": "t1-think-1", "seq": 3, "title": "补充转向", "text": "按用户补充缩小外径", "active": True})

        entries = ws.job["thinking_entries"]
        assert [e["id"] for e in entries] == ["t0-think-1", "t0-think-2", "t1-think-1"]
        assert entries[0]["text"] == "分析输入几何并检查干涉"
        assert entries[0]["active"] is False
        assert entries[1]["text"] == "调整壁厚与倒角"
        assert entries[2]["text"] == "按用户补充缩小外径"
        assert ws.job["thinking_active"] is True
        assert "分析输入几何并检查干涉" in ws.job["thinking"]
        assert "调整壁厚与倒角" in ws.job["thinking"]
        assert "按用户补充缩小外径" in ws.job["thinking"]

        ws.finalize_job_thinking()
        assert ws.job["thinking_active"] is False
        assert all(e["active"] is False for e in ws.job["thinking_entries"])
        assert len(ws.job["thinking_entries"]) == 3
    finally:
        monkeypatch.setattr(ws, "job", None)


def test_memory_api_lifecycle_requires_explicit_confirm_and_injects_context(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "ROOT", tmp_path)
    monkeypatch.setattr(ws, "data", {})
    monkeypatch.setattr(ws, "job", None)
    monkeypatch.setattr(ws, "stop", Event())
    monkeypatch.setattr(shutil, "which", lambda _: "/test/codex")

    v0 = tmp_path / "v0" / "geometry"
    v0.mkdir(parents=True)
    (v0.parent / "model.py").write_text("# v0")
    ws.write_json(v0 / "report.json", {"parts": [{"key": "body", "label": "主体"}], "complete": True})

    proj = ws.blank("记忆闭环工程")
    proj["current"] = "v0"
    proj["versions"] = [{"id": "v0", "name": "初始"}]
    proj["messages"] = [
        {"role": "user", "text": "优化法兰壁厚"},
        {
            "role": "ai",
            "text": "已完成参数调整并生成候选。",
            "version": "v0",
            "memory_proposals": [
                {
                    "id": "prop-1",
                    "title": "薄壁拉伸避免零厚度边",
                    "problem": "孔边距小于壁厚导致 Boolean 退化",
                    "solution": "保持孔中心到外缘距离 >= 1.5 倍壁厚",
                    "tags": ["薄壁", "孔距"],
                    "status": "pending",
                    "memory_id": None,
                },
                {
                    "id": "prop-2",
                    "title": "临时调试方案",
                    "problem": "临时测试记录",
                    "solution": "不需要长期保存",
                    "tags": ["tmp"],
                    "status": "pending",
                    "memory_id": None,
                },
            ],
        },
    ]
    ws.write_json(tmp_path / "state.json", {"active": "p1", "projects": {"p1": proj}})

    captured_contexts: list[dict] = []

    def fake_design(root, text, context, source, photo, stop, progress):
        captured_contexts.append(context)
        ident = "a" * 32
        geo = root / ident / "geometry"
        geo.mkdir(parents=True)
        (root / ident / "model.py").write_text("# v1")
        ws.write_json(geo / "report.json", {"parts": [{"key": "body", "label": "主体"}], "complete": True})
        return "完成", ident

    monkeypatch.setattr(conversation, "run_design", fake_design)
    monkeypatch.setattr(conversation.review, "schedule", lambda *a, **kw: None)

    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as client:
        # 1. Dismiss must NOT write memories.json
        r_dismiss = client.post(
            "/api/design/memory/dismiss",
            json={"project": "p1", "message_index": 1, "proposal_id": "prop-2"},
        )
        assert r_dismiss.status_code == 200
        assert r_dismiss.json() == {"ok": True}
        assert not (tmp_path / "memories.json").exists()
        assert client.get("/api/design/memories").json() == {"items": []}

        # Re-dismissing returns 409
        r_dismiss_dup = client.post(
            "/api/design/memory/dismiss",
            json={"project": "p1", "message_index": 1, "proposal_id": "prop-2"},
        )
        assert r_dismiss_dup.status_code == 409

        # 2. Missing message/proposal -> 404, wrong project -> 409
        assert (
            client.post(
                "/api/design/memory/confirm",
                json={"project": "other", "message_index": 1, "proposal_id": "prop-1"},
            ).status_code
            == 409
        )
        assert (
            client.post(
                "/api/design/memory/confirm",
                json={"project": "p1", "message_index": 99, "proposal_id": "prop-1"},
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/design/memory/confirm",
                json={"project": "p1", "message_index": 1, "proposal_id": "missing"},
            ).status_code
            == 404
        )

        # 3. Confirm prop-1 with edited title -> writes memories.json & updates state
        r_confirm = client.post(
            "/api/design/memory/confirm",
            json={
                "project": "p1",
                "message_index": 1,
                "proposal_id": "prop-1",
                "title": "薄壁孔边距规范",
            },
        )
        assert r_confirm.status_code == 200
        saved = r_confirm.json()["memory"]
        assert saved["title"] == "薄壁孔边距规范"
        assert saved["project_id"] == "p1"
        assert saved["project_name"] == "记忆闭环工程"
        assert saved["source_version"] == "v0"
        assert (tmp_path / "memories.json").is_file()

        disk_data = json.loads((tmp_path / "memories.json").read_bytes())
        assert len(disk_data["items"]) == 1
        assert disk_data["items"][0]["id"] == saved["id"]

        # Duplicate confirm -> 409
        r_dup = client.post(
            "/api/design/memory/confirm",
            json={"project": "p1", "message_index": 1, "proposal_id": "prop-1"},
        )
        assert r_dup.status_code == 409

        # Search endpoint returns confirmed memory
        r_search = client.get("/api/design/memories", params={"query": "薄壁"})
        assert r_search.status_code == 200
        assert [x["id"] for x in r_search.json()["items"]] == [saved["id"]]

        # 4. Sending a new design request injects confirmed memories into context["memories"]
        r_send = client.post(
            "/api/design/send",
            json={"project": "p1", "version": "v0", "text": "继续优化法兰"},
        )
        assert r_send.status_code == 200
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if not client.get("/api/state").json()["job"]:
                break
            time.sleep(0.02)
        assert len(captured_contexts) == 1
        assert [m["id"] for m in captured_contexts[0]["memories"]] == [saved["id"]]

        # 5. Delete endpoint removes memory from memories.json
        r_del = client.post("/api/design/memory/delete", json={"id": saved["id"]})
        assert r_del.status_code == 200
        assert client.get("/api/design/memories").json() == {"items": []}


def test_tool_session_memory_cli_and_multi_attempt_thinking_preservation(tmp_path, monkeypatch):
    from threading import Event

    from studio.design.tools import ToolSession

    events: list[dict] = []
    work = tmp_path / "work"
    work.mkdir()
    session = ToolSession(
        root=tmp_path,
        work=work,
        context={},
        initial_source="",
        original=None,
        stop=Event(),
        progress=lambda **kw: events.append(kw),
    )
    try:
        # Propose must NOT write memories.json directly
        prop_res = session.dispatch(
            "memory",
            {
                "targets": ["propose"],
                "title": "倒角顺序经验",
                "problem": "布尔减后直接大半径倒角易失败",
                "solution": "先布尔再对目标边做小半径倒角",
                "tags": "fillet,boolean",
            },
        )
        assert prop_res["ok"] is True
        assert prop_res["saved"] is False
        assert prop_res["proposal"]["status"] == "pending"
        assert not (tmp_path / "memories.json").exists()
        assert any("memory_proposal" in ev for ev in events)

        # Save explicitly then verify search & list return it
        saved = save_memory(
            tmp_path,
            title="倒角顺序经验",
            problem="布尔减后直接大半径倒角易失败",
            solution="先布尔再对目标边做小半径倒角",
            tags=["fillet", "boolean"],
        )
        list_res = session.dispatch("memory", {"targets": ["list"]})
        assert [x["id"] for x in list_res["items"]] == [saved["id"]]
        search_res = session.dispatch("memory", {"targets": ["search", "倒角"]})
        assert [x["id"] for x in search_res["items"]] == [saved["id"]]
    finally:
        session.close()

    # Multi-attempt steer preserves earlier thinking_entries without overwriting
    monkeypatch.setattr(ws, "ROOT", tmp_path)
    monkeypatch.setattr(ws, "job", None)
    monkeypatch.setattr(ws, "last_timeline", None)
    ws.stop.clear()
    project = ws.blank("多轮思考测试")
    ws.data = {"active": "p1", "projects": {"p1": project}}
    ws.job = {
        "id": "job-1",
        "origin": "设计支架",
        "status": "准备中",
        "changing": False,
        "started_at": time.time(),
        "preview": None,
        "follow": None,
    }

    calls = 0

    def fake_steer_design(root, prompt, context, source, photo, stop, progress):
        nonlocal calls
        calls += 1
        attempt = context.get("_attempt", 0)
        progress(
            thinking_entry={
                "id": f"t{attempt}-think-1",
                "text": f"第 {attempt + 1} 次推演内容",
                "active": False,
                "seq": attempt * 10 + 1,
            }
        )
        if calls == 1:
            ws.job["follow"] = ("补充加厚 2mm", {"engine": "codex"}, "", None)
            return "", None
        return "完成修改", None

    monkeypatch.setattr(conversation, "run_design", fake_steer_design)
    conversation.design(project, ("设计支架", {"engine": "codex"}, "", None))
    assert calls == 2
    ai_msg = project["messages"][-1]
    assert ai_msg["role"] == "ai"
    assert [e["id"] for e in ai_msg["thinking_entries"]] == ["t0-think-1", "t1-think-1"]
    assert [e["text"] for e in ai_msg["thinking_entries"]] == ["第 1 次推演内容", "第 2 次推演内容"]

