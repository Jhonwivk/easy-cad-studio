"""End-to-end STEP measurement checks without a model service or a design session."""

import sys
from itertools import combinations
from threading import Event

import pytest
from fastapi.testclient import TestClient

from studio.geometry.runner import SandboxRunner
from studio.projects import viewer


@pytest.mark.skipif(sys.platform != "darwin", reason="local macOS STEP process")
def test_step_viewer(tmp_path, monkeypatch):
    monkeypatch.setattr(viewer, "CACHE", tmp_path / "cache")
    example = tmp_path / "known"
    source = """
from build123d import Box,Cylinder,Pos
show("plate",Box(40,30,10))
show("shaft",Pos(50,0,0)*Cylinder(5,12))
"""
    SandboxRunner().run(source, example, Event())
    step = (example / "geometry" / "model.step").read_bytes()
    headers = {"X-EasyCAD": "1"}
    with TestClient(viewer.app, base_url="http://localhost", headers=headers) as client:
        assert client.post("/api/view/open", content=b"invalid").status_code == 422
        res = client.post("/api/view/open", content=step)
        assert res.status_code == 200, res.text
        doc = res.json()
        assert len(doc["roots"]) == 1
        assert [c["key"] for c in doc["roots"][0]["children"]] == ["part1", "part2"]
        assert len(doc["parts"]) == 2
        ident = doc["id"]

        def part(i):
            return client.get(f"/geometry/{ident}/p-part{i}.json").json()

        def measure(a, b=None, area=False):
            refs = a if area else [a, b]
            return client.post(
                "/api/geometry/measure",
                json={
                    "version": ident,
                    "operation": "enclosed" if area else "distance",
                    "picks": [{"key": f"part{i}", k: n} for i, k, n in refs],
                },
            )

        box, shaft = part(1), part(2)
        assert len(box["nodes"]) == 8 and len(box["edges"]) == 12 and len(box["faces"]) == 6
        assert set(box["faceSolid"]) == {0}
        assert box["solids"][0]["volume"] == pytest.approx(12000)
        assert sorted(e["curve"]["length"] for e in box["edges"]) == pytest.approx(
            [10] * 4 + [30] * 4 + [40] * 4
        )
        assert sorted(f[1]["area"] for f in box["faces"]) == pytest.approx([300, 300, 400, 400, 1200, 1200])
        pt = (1, "vertex", 0)
        assert sorted(measure(pt, (1, "face", j)).json()["distance"] for j in range(6)) == pytest.approx(
            [0, 0, 0, 10, 30, 40]
        )
        assert sum(measure(pt, (1, "edge", j)).json()["distance"] == 0 for j in range(12)) == 3
        distances = [
            measure((1, "face", a), (1, "face", b)).json()["distance"] for a, b in combinations(range(6), 2)
        ]
        assert sorted(distances)[-3:] == pytest.approx([10, 30, 40])
        assert measure((1, "solid", 0), (2, "solid", 0)).json()["distance"] == pytest.approx(25)
        top = [
            (1, "edge", i) for i, e in enumerate(box["edges"]) if all(abs(v[2] - 5) < 1e-5 for v in e["path"])
        ]
        assert measure(top, area=True).json()["area"] == pytest.approx(1200)
        assert measure(top[:-1], area=True).status_code == 422
        circle = next(i for i, e in enumerate(shaft["edges"]) if e["curve"]["type"] == "CIRCLE")
        assert measure([(2, "edge", circle)], area=True).json()["area"] == pytest.approx(78.5398163)
        assert measure(pt, (1, "face", 100)).status_code == 422
        assert client.post("/api/design/send", json={}).status_code in {404, 405}
        assert (
            client.post("/api/view/open", content=step, headers={"Origin": "https://example.org"}).status_code
            == 403
        )


@pytest.mark.skipif(sys.platform != "darwin", reason="local macOS STEP process")
def test_step_without_assembly(tmp_path, monkeypatch):
    from build123d import Box, Compound, Pos
    from OCP.Interface import Interface_Static
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

    monkeypatch.setattr(viewer, "CACHE", tmp_path / "cache")
    first = Box(20, 10, 5)
    second = Pos(30, 0, 0) * Box(20, 10, 5)
    cases = [
        ("single", [first], [1]),
        ("multibody", [Compound([first, second])], [2]),
        ("independent", [first, second], [1, 1]),
    ]
    for name, shapes, solids in cases:
        path = tmp_path / (name + ".step")
        writer = STEPControl_Writer()
        setting = "write.step.assembly"
        previous = Interface_Static.IVal_s(setting)
        try:
            Interface_Static.SetIVal_s(setting, 0)
            for shape in shapes:
                writer.Transfer(shape.wrapped, STEPControl_AsIs)
            writer.Write(str(path))
        finally:
            Interface_Static.SetIVal_s(setting, previous)
        doc = viewer.read_step(path, name)
        assert [p["solids"] for p in doc["parts"]] == solids
        assert [n["key"] for n in doc["roots"]] == [p["key"] for p in doc["parts"]]
        assert not any(n["children"] for n in doc["roots"])


@pytest.mark.skipif(sys.platform != "darwin", reason="local macOS STEP process")
def test_group_instances_retain_hierarchy(tmp_path, monkeypatch):
    from build123d import Box, Compound, Pos, export_step

    monkeypatch.setattr(viewer, "CACHE", tmp_path / "cache")

    def subassembly(x):
        first = Box(10, 10, 10)
        second = Pos(0, 0, 12) * Box(4, 4, 4)
        return Pos(x, 0, 0) * Compound(label="Module", children=[first, second])

    path = tmp_path / "parts.step"
    export_step(Compound(label="Table", children=[subassembly(-30), subassembly(30)]), path)
    doc = viewer.read_step(path, "nested")
    first, second = doc["roots"][0]["children"]
    assert first["label"] == second["label"] and first["key"] != second["key"]
    assert [n["key"] for n in first["children"]] == ["part1", "part2"]
    assert [n["key"] for n in second["children"]] == ["part3", "part4"]
    assert [p["lo"][0] for p in doc["parts"]] == pytest.approx([-35, -32, 25, 28])


@pytest.mark.skipif(sys.platform != "darwin", reason="local macOS STEP process")
def test_example_preserves_all_instances(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(viewer, "CACHE", tmp_path / "cache")
    doc = viewer.example()
    raw = json.loads((viewer.CACHE / "example" / "report.json").read_bytes())
    assert [p["key"] for p in doc["parts"]] == [p["key"] for p in raw["parts"]]
    assert doc["roots"][0]["children"] == raw["roots"][0]["children"]
