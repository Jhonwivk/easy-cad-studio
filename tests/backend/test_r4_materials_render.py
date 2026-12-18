"""Tests for R4 material presets, build.py material tagging, appearance overrides and API routes."""

import json
import sys
from threading import Event

import pytest
from fastapi.testclient import TestClient

from studio.app import app as server
from studio.geometry.materials import (
    DEFAULT_MATERIAL_ID,
    MATERIAL_PRESET_LIST,
    MATERIAL_PRESETS,
    resolve_material,
)
from studio.geometry.runner import SandboxRunner
from studio.projects import workspace as ws


def test_material_presets_table_and_no_name_inference():
    assert DEFAULT_MATERIAL_ID == "aluminum"
    assert len(MATERIAL_PRESET_LIST) == 14
    assert len(MATERIAL_PRESETS) == 14
    required_keys = {"id", "name", "category", "color", "metalness", "roughness", "clearcoat", "opacity", "ior", "density"}
    for preset in MATERIAL_PRESET_LIST:
        assert required_keys <= set(preset)
    assert MATERIAL_PRESETS["acrylic"]["opacity"] == pytest.approx(0.45)
    assert MATERIAL_PRESETS["steel"]["metalness"] > 0.8
    assert MATERIAL_PRESETS["abs"]["metalness"] == 0.0
    assert resolve_material(None)["id"] == "aluminum"
    assert resolve_material("brass")["color"] == "#d4a84f"
    with pytest.raises(ValueError):
        resolve_material("unknown_material")
    # Even if a caller has a function or label like "brass_gear", resolve_material never infers from arbitrary strings.
    with pytest.raises(ValueError):
        resolve_material("brass_gear")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS local geometry runner")
def test_build_show_material_and_open_viewer_step(tmp_path):
    source = """
from build123d import Box, Pos
show("housing", Box(20, 20, 10), "外壳", material="brass")
show("cover", Pos(0, 0, 12) * Box(20, 20, 4), "盖板", material="abs")
show("custom", Pos(30, 0, 0) * Box(10, 10, 10), "自定义", color="#123456")
"""
    report = SandboxRunner().run(source, tmp_path / "model", Event())
    by_key = {p["key"]: p for p in report["parts"]}
    assert by_key["housing"]["material"] == "brass"
    assert by_key["housing"]["color"] == "#d4a84f"
    assert by_key["cover"]["material"] == "abs"
    assert by_key["cover"]["color"] == "#e2e8f0"
    assert by_key["custom"]["material"] == "aluminum"
    assert by_key["custom"]["color"] == "#123456"

    # Unknown explicit material raises an error in the sandbox worker.
    with pytest.raises(RuntimeError):
        SandboxRunner().run(
            'from build123d import Box\nshow("bad", Box(5, 5, 5), material="unobtanium")\n',
            tmp_path / "bad_model",
            Event(),
        )

    # open_viewer_step() always assigns default "aluminum" and never guesses from part labels.
    from build123d import Box, Compound, export_step

    step_path = tmp_path / "named.step"
    b1 = Box(10, 10, 10)
    b1.label = "brass_gear"
    b2 = Box(6, 6, 6)
    b2.label = "acrylic_window"
    export_step(Compound(label="root", children=[b1, b2]), step_path)
    step_report = SandboxRunner().run("", tmp_path / "step_view", Event(), snapshot=step_path, viewer=True)
    assert len(step_report["parts"]) == 2
    assert all(p["material"] == "aluminum" for p in step_report["parts"])


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "ROOT", tmp_path)
    monkeypatch.setattr(ws, "data", {})
    monkeypatch.setattr(ws, "job", None)
    monkeypatch.setattr(ws, "stop", Event())

    for rev_id, parts in (
        (
            "saved-v1",
            [
                {"key": "base", "label": "底座", "color": "#cbd5e1", "material": "aluminum", "role": "solid"},
                {"key": "lens", "label": "视窗", "color": "#bae6fd", "material": "acrylic", "role": "solid"},
            ],
        ),
        (
            "evo-step-1",
            [
                {"key": "base", "label": "底座", "color": "#8c96a3", "material": "steel", "role": "solid"},
            ],
        ),
    ):
        gdir = tmp_path / rev_id / "geometry"
        gdir.mkdir(parents=True)
        ws.write_json(gdir / "report.json", {"parts": parts, "pairs": [], "complete": True})

    proj = ws.blank("材质测试")
    proj["current"] = "saved-v1"
    proj["versions"] = [{"id": "saved-v1", "name": "初始版本"}]
    proj["evolution"] = [
        {
            "id": "evo-1",
            "seq": 1,
            "revision": "evo-step-1",
            "title": "步骤 1",
            "kind": "build",
            "parts_count": 1,
            "labels": ["底座"],
            "timestamp": 1.0,
        }
    ]
    ws.write_json(tmp_path / "state.json", {"active": "proj1", "projects": {"proj1": proj}})

    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as c:
        yield c


def test_materials_and_appearance_api(client):
    res = client.get("/api/materials")
    assert res.status_code == 200
    presets = res.json()["presets"]
    assert len(presets) == 14
    assert [p["id"] for p in presets] == [p["id"] for p in MATERIAL_PRESET_LIST]

    # Invalid material and invalid color return 422.
    assert (
        client.post(
            "/api/geometry/appearance",
            json={"project": "proj1", "version": "saved-v1", "key": "base", "material": "mythril"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/geometry/appearance",
            json={"project": "proj1", "version": "saved-v1", "key": "base", "color": "red"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/geometry/appearance",
            json={"project": "proj1", "version": "saved-v1", "key": "missing", "material": "brass"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/geometry/appearance",
            json={"project": "other", "version": "saved-v1", "key": "base", "material": "brass"},
        ).status_code
        == 409
    )

    # Valid appearance update persists to appearance.json without mutating immutable geometry/report.json.
    update = client.post(
        "/api/geometry/appearance",
        json={
            "project": "proj1",
            "version": "saved-v1",
            "key": "base",
            "material": "copper",
            "color": "#c87551",
        },
    )
    assert update.status_code == 200
    body = update.json()
    assert body["ok"] is True
    assert body["part"]["material"] == "copper"
    assert body["part"]["color"] == "#c87551"

    appearance_file = ws.ROOT / "saved-v1" / "appearance.json"
    assert appearance_file.is_file()
    assert json.loads(appearance_file.read_bytes()) == {"base": {"material": "copper", "color": "#c87551"}}

    # Original geometry/report.json remains intact on disk.
    raw_report = json.loads((ws.ROOT / "saved-v1" / "geometry" / "report.json").read_bytes())
    assert raw_report["parts"][0]["material"] == "aluminum"

    # ws.read_report and GET /geometry/{ident}/report.json both return overlaid appearance with no-store.
    overlaid = ws.read_report("saved-v1")
    assert overlaid["parts"][0]["material"] == "copper"
    assert overlaid["parts"][0]["color"] == "#c87551"

    rep_res = client.get("/geometry/saved-v1/report.json")
    assert rep_res.status_code == 200
    assert rep_res.headers.get("cache-control") == "no-store"
    assert rep_res.json()["parts"][0]["material"] == "copper"
    assert rep_res.json()["parts"][0]["color"] == "#c87551"

    # Evolution revision report.json is also served with appearance overlay.
    evo_upd = client.post(
        "/api/geometry/appearance",
        json={
            "project": "proj1",
            "version": "evo-step-1",
            "key": "base",
            "material": "brass",
            "color": "#d4a84f",
        },
    )
    assert evo_upd.status_code == 200
    evo_res = client.get("/geometry/evo-step-1/report.json")
    assert evo_res.status_code == 200
    assert evo_res.headers.get("cache-control") == "no-store"
    assert evo_res.json()["parts"][0]["material"] == "brass"


def test_appearance_updates_live_preview_in_memory(client):
    preview_id = "f" * 32
    preview_report = {
        "parts": [
            {"key": "shaft", "label": "主轴", "color": "#cbd5e1", "material": "aluminum", "role": "solid"}
        ],
        "pairs": [],
        "complete": False,
    }
    ws.job = {
        "id": "job-1",
        "status": "建模中",
        "changing": True,
        "preview": {"id": preview_id, "report": preview_report},
    }
    try:
        res = client.post(
            "/api/geometry/appearance",
            json={
                "project": "proj1",
                "version": preview_id,
                "key": "shaft",
                "material": "titanium",
                "color": "#9ca3af",
            },
        )
        assert res.status_code == 200
        assert res.json()["part"]["material"] == "titanium"
        assert ws.job["preview"]["report"]["parts"][0]["material"] == "titanium"
        assert ws.job["preview"]["report"]["parts"][0]["color"] == "#9ca3af"
    finally:
        ws.job = None
