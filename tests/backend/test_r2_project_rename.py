"""Tests for R2 project rename (`POST /api/rename`), custom_name persistence, and AI auto-name guard."""

import json
import shutil
from threading import Event
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from studio.app import app as server
from studio.design import conversation
from studio.projects import workspace as ws


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "ROOT", tmp_path)
    monkeypatch.setattr(ws, "data", {})
    monkeypatch.setattr(ws, "job", None)
    monkeypatch.setattr(ws, "last_timeline", None)
    monkeypatch.setattr(ws, "stop", Event())
    monkeypatch.setattr(shutil, "which", lambda _: "/test/codex")
    initial = ws.blank("新设计 1", custom_name=False)
    ws.write_json(tmp_path / "state.json", {"active": "p1", "projects": {"p1": initial}})
    return tmp_path


def _wait_job_done(client: TestClient) -> dict:
    deadline = monotonic() + 3.0
    while monotonic() < deadline:
        snap = client.get("/api/state").json()
        if not snap["job"]:
            return snap
        sleep(0.02)
    pytest.fail("design worker did not exit in time")


def test_rename_updates_name_sets_custom_name_and_persists_across_reload(env):
    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as client:
        res = client.post("/api/rename", json={"project": "p1", "title": "  行星减速器装配  "})
        assert res.status_code == 200

        snap = client.get("/api/state").json()
        assert snap["model"]["name"] == "行星减速器装配"
        assert next(p for p in snap["projects"] if p["id"] == "p1")["name"] == "行星减速器装配"

    persisted = json.loads((env / "state.json").read_bytes())
    assert persisted["projects"]["p1"]["name"] == "行星减速器装配"
    assert persisted["projects"]["p1"]["custom_name"] is True

    # Simulate backend restart / reload from state.json
    ws.data = {}
    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as reloaded:
        snap2 = reloaded.get("/api/state").json()
        assert snap2["model"]["name"] == "行星减速器装配"
        assert next(p for p in snap2["projects"] if p["id"] == "p1")["name"] == "行星减速器装配"


def test_rename_validation_and_missing_project(env):
    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as client:
        assert client.post("/api/rename", json={"project": "p1", "title": ""}).status_code == 422
        assert client.post("/api/rename", json={"project": "p1", "title": "   \t\n "}).status_code == 422
        assert client.post("/api/rename", json={"project": "nonexistent", "title": "新名称"}).status_code == 404

        snap = client.get("/api/state").json()
        assert snap["model"]["name"] == "新设计 1"


def test_new_project_custom_name_flag_and_rename_while_job_running(env, monkeypatch):
    release = Event()
    entered = Event()

    def slow_design(root, text, context, source, photo, stop, progress):
        entered.set()
        release.wait(timeout=3.0)
        return "完成", None

    monkeypatch.setattr(conversation, "run_design", slow_design)

    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as client:
        # Blank new project without title -> custom_name=False
        assert client.post("/api/new", json={"project": "p1", "title": ""}).status_code == 200
        auto_id = client.get("/api/state").json()["active"]
        persisted = json.loads((env / "state.json").read_bytes())
        assert persisted["projects"][auto_id]["custom_name"] is False

        # Blank new project with explicit title -> custom_name=True
        assert client.post("/api/new", json={"project": auto_id, "title": "支架方案"}).status_code == 200
        named_id = client.get("/api/state").json()["active"]
        persisted = json.loads((env / "state.json").read_bytes())
        assert persisted["projects"][named_id]["name"] == "支架方案"
        assert persisted["projects"][named_id]["custom_name"] is True

        # Rename remains permitted while a design job is active
        assert (
            client.post("/api/design/send", json={"project": named_id, "version": None, "text": "画一个底座"}).status_code
            == 200
        )
        assert entered.wait(timeout=2.0)
        assert (
            client.post("/api/rename", json={"project": named_id, "title": "并发重命名支架"}).status_code == 200
        )
        release.set()
        done = _wait_job_done(client)
        assert done["model"]["name"] == "并发重命名支架"


def test_renamed_blank_project_not_clobbered_on_first_ai_turn(env, monkeypatch):
    revs = iter(["a" * 32, "b" * 32])

    def fake_design(root, text, context, source, photo, stop, progress):
        ident = next(revs)
        geo = root / ident / "geometry"
        geo.mkdir(parents=True)
        (root / ident / "model.py").write_text("# " + text)
        ws.write_json(geo / "report.json", {"parts": [{"key": "body", "label": "壳体"}], "complete": True})
        return "已生成", ident

    monkeypatch.setattr(conversation, "run_design", fake_design)
    monkeypatch.setattr(conversation.review, "schedule", lambda *a, **kw: None)

    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as client:
        # 1. Renamed blank "新设计 1" must keep its custom name after first AI turn
        assert client.post("/api/rename", json={"project": "p1", "title": "定制减速箱"}).status_code == 200
        assert (
            client.post(
                "/api/design/send",
                json={"project": "p1", "version": None, "text": "创建一个带四个安装孔的法兰底座"},
            ).status_code
            == 200
        )
        done = _wait_job_done(client)
        assert done["project"]["draft"]["id"] == "a" * 32
        assert done["model"]["name"] == "定制减速箱"

        # 2. Unrenamed blank project ("新设计 2", custom_name=False) still gets auto-named on first AI turn
        assert client.post("/api/new", json={"project": "p1", "title": ""}).status_code == 200
        p2_id = client.get("/api/state").json()["active"]
        assert (
            client.post(
                "/api/design/send",
                json={"project": p2_id, "version": None, "text": "六角螺母 M10"},
            ).status_code
            == 200
        )
        done2 = _wait_job_done(client)
        assert done2["project"]["draft"]["id"] == "b" * 32
        assert done2["model"]["name"] == "六角螺母 M10"
