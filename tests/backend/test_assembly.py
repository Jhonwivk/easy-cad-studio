"""Independent geometry and mechanism checks, with no design service or product-specific rules."""

import json
import sys
from threading import Event

import numpy as np
import pytest

from studio.assembly.relations import drive, evaluate
from studio.geometry.runner import SandboxRunner
from studio.projects import viewer
from studio.projects.storage import initialize


def pivot(a, b, x=0, y=0):
    return dict(kind="revolute", a=a, b=b, origin=[x, y, 0], axis=[0, 0, 3], limits=[-90, 90])


def define(tmp, links, fixed=("base",)):
    return evaluate(dict(grounded=fixed, joints=links), [dict(key=k) for k in ("base", "a", "b", "c")], tmp)


def matrix(poses, k):
    return np.array(poses[k]).reshape(4, 4)


def test_chain_and_limits(tmp_path):
    doc = define(
        tmp_path,
        [
            pivot("base", "a", 5),
            dict(kind="rigid", a="a", b="b"),
            dict(kind="slider", a="b", b="c", axis=[0, 4, 0]),
        ],
    )
    assert not doc["issues"]
    assert [j["dof"] for j in doc["joints"]] == [1, 0, 1]
    poses = drive(doc, 0, 90)
    assert matrix(poses, "base") == pytest.approx(np.eye(4))
    assert matrix(poses, "c") @ [15, 0, 0, 1] == pytest.approx([5, 10, 0, 1])
    assert matrix(drive(doc, 2, 4), "c")[:3, 3] == pytest.approx([0, 4, 0])
    assert matrix(drive(doc, 0, 0), "a") == pytest.approx(np.eye(4))
    with pytest.raises(ValueError, match="行程"):
        drive(doc, 0, 91)
    with pytest.raises(ValueError, match="仅可"):
        drive(doc, 1, 0)


def test_closed_chain(tmp_path):
    doc = define(
        tmp_path,
        [pivot("base", "a"), pivot("a", "b", 0, 10), pivot("b", "c", 20, 10), pivot("base", "c", 20, 0)],
    )
    poses = drive(doc, 0, 10)
    a, b, c = (matrix(poses, k) for k in "abc")
    left = [0, 10, 0, 1]
    right = [20, 10, 0, 1]
    assert a @ left == pytest.approx(b @ left, abs=1e-5)
    assert c @ right == pytest.approx(b @ right, abs=1e-5)
    assert c @ [20, 0, 0, 1] == pytest.approx([20, 0, 0, 1], abs=1e-5)
    assert b[0, 3] == pytest.approx(-10 * np.sin(np.deg2rad(10)), abs=1e-5)


def test_inconsistent_references_and_missing_ground(tmp_path):
    doc = define(tmp_path, [pivot("a", "x"), pivot("b", "b"), {**pivot("a", "c"), "axis": [0, 0, 0]}])
    assert len(doc["issues"]) == 3
    with pytest.raises(ValueError, match="冲突"):
        drive(doc, 0, 10)
    with pytest.raises(ValueError, match="固定基准"):
        drive(define(tmp_path, [pivot("a", "b")]), 0, 10)
    with pytest.raises(ValueError, match="未能满足"):
        drive(define(tmp_path, [pivot("base", "a")], ["base", "a"]), 0, 10)
    assert evaluate({"joints": [{}]}, [], tmp_path)["issues"]


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS local geometry runner")
def test_isolated_geometry_and_real_face_references(tmp_path, monkeypatch):
    host = tmp_path / "outside.txt"
    host.write_text("original")
    src = f"""
from pathlib import Path
from build123d import Cylinder, Pos
try:
    Path({str(host)!r}).write_text("changed")
except PermissionError:
    pass
else:
    raise RuntimeError("Unexpected write access")
show("shaft",Cylinder(3,10), group="A")
show("bearing",Cylinder(6,10)-Cylinder(3.05,12), group="A")
show("support",Pos(20,0,0)*Cylinder(4,10),group="B")
ASSEMBLY={{"grounded":["bearing"],"joints":[{{"kind":"revolute","a":"bearing","b":"shaft","origin":[0,0,0],"axis":[0,0,1]}}]}}
"""
    runner = SandboxRunner()
    folder = tmp_path / "candidate"
    report = runner.run(src, folder, Event(), design=True)
    assert host.read_text() == "original"
    assert report["exchange"] == {"expected": 3, "read": 3, "valid": True}
    assert [row["label"] for row in report["roots"][0]["children"]] == ["A", "B"]
    assert report["assembly"]["unlinked"] == ["support"]
    geo = folder / "geometry"

    def index(k):
        faces = json.loads((geo / f"p-{k}.json").read_bytes())["faces"]
        return next(i for i, (_, f) in enumerate(faces) if f["type"] == "CYLINDER")

    mate = dict(kind="coaxial", a="shaft", b="bearing", face_a=index("shaft"), face_b=index("bearing"))
    mates = [
        mate,
        dict(mate, b="support", face_b=index("support")),
        dict(mate, face_a=999),
        dict(mate, face_b=None),
    ]
    result = evaluate(dict(constraints=mates), report["parts"], geo)
    assert [row["status"] for row in result["constraints"]] == ["verified", "conflict", "invalid", "declared"]
    monkeypatch.setattr(viewer, "CACHE", tmp_path / "views")
    step = geo / "model.step"
    doc = viewer.read_step(step, "fixture")
    other = runner.run(
        viewer.source_for_step(doc),
        tmp_path / "rebuild",
        Event(),
        original=step,
        structure=doc["roots"],
        design=True,
    )
    assert "assembly" not in other
    assert other["roots"] == doc["roots"]
    for before, after in zip(doc["parts"], other["parts"], strict=True):
        assert before["lo"] == pytest.approx(after["lo"], abs=1e-5)
        assert before["hi"] == pytest.approx(after["hi"], abs=1e-5)
        assert before["volume"] == pytest.approx(after["volume"])


def test_legacy_copy_once(tmp_path):
    original = tmp_path / "old"
    original.mkdir()
    (original / "state.json").write_text("original")
    destination = tmp_path / "new"
    initialize(destination, original)
    assert (destination / "state.json").read_text() == "original"
    (destination / "state.json").write_text("new")
    initialize(destination, original)
    assert (destination / "state.json").read_text() == "new"
    assert (original / "state.json").read_text() == "original"
