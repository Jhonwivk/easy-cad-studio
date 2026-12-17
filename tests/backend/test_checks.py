"""Checks read the saved occurrence geometry and never execute the design a second time."""

import sys
from threading import Event

import pytest

from studio.checks.review import targets
from studio.geometry.runner import SandboxRunner


def test_invalid_targets_count_as_unread():
    rows, unread = targets(
        [
            {"keys": ["a", "b"], "mm": 3},
            {"keys": ["a", "a"], "mm": 3},
            {"keys": ["b"], "axis": "X", "mm": 20},
            {"keys": ["c"], "axis": "wrong", "mm": 2},
        ]
    )
    assert len(rows) == unread == 2


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS CAD worker")
def test_recheck_with_duplicate_labels_and_missing_keys(tmp_path):
    runner = SandboxRunner()
    source = """
from build123d import Box, Pos
for key,x in (("block1", 0),("slider1",18),("slider2",41)):
    show(key, Pos(x,0,0)*Box(20,20,20), "方块")
"""
    first = runner.run(source, tmp_path / "v1", Event(), design=True)
    assert not first["pairs"]
    files = {p["key"]: tmp_path / "v1" / "geometry" / f"p-{p['key']}.brep" for p in first["parts"]}
    targets = [{"keys": ["slider1", "slider2"], "mm": 3}]
    checked = runner.run(
        "", tmp_path / "review", Event(), inspection=(files, {"targets": targets, "focus": ["block1", "old"]})
    )
    assert checked["total"] == checked["tested"] + checked["excluded"] == 3
    assert checked["recheck"]["state"] == "missing"
    assert checked["targets"][0]["actual"] == pytest.approx(3)
    assert checked["targets"][0]["met"]
    issues = [p for p in checked["pairs"] if p["state"] == "overlap"]
    assert len(issues) == 1
    assert issues[0]["overlap"] == pytest.approx(800)
    assert (tmp_path / "review" / "geometry" / issues[0]["mesh"]).exists()
