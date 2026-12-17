"""Regression tests for selections, user decisions and incremental geometry."""

import json
import shutil
import sys
from threading import Event
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from studio.app import app as server
from studio.design import conversation
from studio.geometry.runner import SandboxRunner
from studio.projects import workspace as app


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS local geometry runner")
def test_progress_and_real_intersection(tmp_path):
    counts = []
    source = """
from build123d import Box, Pos
show("a",Box(10,10,10))
show("b",Pos(8,0,0)*Box(10,10,10))
"""
    report = SandboxRunner().run(
        source, tmp_path / "model", Event(), lambda r: counts.append(len(r["parts"]))
    )
    assert counts[-1] == 2
    assert report["exchange"] == {"expected": 2, "read": 2, "valid": True}
    assert report["pairs"][0]["overlap"] == pytest.approx(200)
    assert (tmp_path / "model" / "geometry" / report["pairs"][0]["mesh"]).is_file()


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "ROOT", tmp_path)
    monkeypatch.setattr(app, "data", {})
    monkeypatch.setattr(app, "stop", Event())
    monkeypatch.setattr(shutil, "which", lambda _: "/test/codex")
    part = tmp_path / "saved-v1" / "geometry"
    part.mkdir(parents=True)
    (part.parent / "model.py").write_text("original")
    app.write_json(
        part / "report.json", {"parts": [{"key": "a", "label": "环"}], "pairs": [], "complete": True}
    )
    app.write_json(part / "p-a.json", {"faces": [[20, {"type": "CYLINDER", "diameter": 22}]]})
    saved = app.blank("已保存的设计")
    saved["current"] = "saved-v1"
    saved["versions"] = [{"id": "saved-v1", "name": "初始版本"}]
    app.write_json(tmp_path / "state.json", {"active": "example", "projects": {"example": saved}})
    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as client:
        yield client


def finished(client):
    start = monotonic()
    while monotonic() - start < 3:
        current = client.get("/api/state").json()
        if not current["job"]:
            return current["project"]
        sleep(0.02)
    pytest.fail("worker did not exit")


request = {
    "project": "example",
    "version": "saved-v1",
    "text": "把这个孔改大",
    "picks": [{"key": "a", "face": 0, "point": [1, 2, 3]}],
}


def test_actual_face_is_bound_to_revision(client, monkeypatch):
    assert client.get("/geometry/saved-v1/report.json").status_code == 200
    assert client.get("/geometry/unknown/report.json").status_code == 404
    captured = {}

    def design(root, text, context, source, photo, stop, progress):
        captured.update(context)
        assert source == "original"
        folder = root / ("1" * 32) / "geometry"
        folder.mkdir(parents=True)
        app.write_json(folder / "report.json", {"parts": [{"key": "a", "label": "环"}], "complete": True})
        return "请确认", "1" * 32

    monkeypatch.setattr(conversation, "run_design", design)
    assert client.post("/api/design/send", json={**request, "version": "stale"}).status_code == 409
    assert (
        client.post("/api/design/send", json={**request, "picks": [{"key": "a", "face": 9}]}).status_code
        == 422
    )
    assert client.post("/api/design/send", json=request).status_code == 200
    project = finished(client)
    assert captured["selected"][0]["surface"]["diameter"] == 22
    assert project["current"] == "saved-v1" and project["draft"]["id"] == "1" * 32
    assert client.post("/api/accept", json=request).status_code == 409
    assert client.post("/api/discard", json={"project": "example", "version": "1" * 32}).status_code == 200
    assert finished(client)["current"] == "saved-v1"
    assert json.loads((app.ROOT / "state.json").read_text())["projects"]["example"]["draft"] is None


def test_stop_keeps_current_version(client, monkeypatch):
    def wait(root, text, context, source, photo, stop, progress):
        stop.wait(2)
        return "stale", "2" * 32

    monkeypatch.setattr(conversation, "run_design", wait)
    assert (
        client.post("/api/design/send", json=request, headers={"Origin": "https://example.org"}).status_code
        == 403
    )
    assert client.post("/api/design/send", json=request).status_code == 200
    assert client.post("/api/stop", json=request).status_code == 200
    project = finished(client)
    assert project["current"] == "saved-v1" and project["draft"] is None
    assert "已停止" in project["messages"][-1]["text"]


def test_fresh_project_has_no_product_seed(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "ROOT", tmp_path)
    monkeypatch.setattr(app, "data", {})
    monkeypatch.setattr(app, "stop", Event())
    with TestClient(server, base_url="http://localhost") as client:
        project = client.get("/api/state").json()["project"]
        assert project["versions"] == [] and project["current"] is None


def test_selected_relation_uses_saved_endpoints(client, monkeypatch):
    target = app.ROOT / "saved-v1" / "geometry" / "report.json"
    doc = json.loads(target.read_bytes())
    doc["parts"].append({"key": "b", "label": "轴"})
    doc["assembly"] = {
        "grounded": ["a"],
        "joints": [{"a": "a", "b": "b", "kind": "revolute", "limits": [-60, 60]}],
        "constraints": [],
    }
    app.write_json(target, doc)
    captured = {}

    def answer(root, text, context, source, photo, stop, progress):
        captured.update(context)
        return "已查看", None

    monkeypatch.setattr(conversation, "run_design", answer)
    view = {
        "projection": "orthographic",
        "style": "edges",
        "eye": [5, 5, 5],
        "target": [0, 0, 0],
        "transparent": False,
        "relation": "j0",
        "drive_value": 24,
    }
    ask = {**request, "picks": [], "view": view, "text": "这个连接哪两件？"}
    assert (
        client.post("/api/design/send", json={**ask, "view": {**view, "relation": "j9"}}).status_code == 422
    )
    assert client.post("/api/design/send", json=ask).status_code == 200
    assert finished(client)["draft"] is None
    assert captured["relation"] == doc["assembly"]["joints"][0]
    assert captured["view"]["drive_value"] == 24
