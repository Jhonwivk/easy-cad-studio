"""Phase 4 TDD tests: sandbox micro-probe (`easycad probe`), modular modeling playbooks
(`easycad guidance`), focus/ghost rendering (`easycad render --focus --ghost-others`),
and served verification thumbnails attached to thinking entries.
"""

from __future__ import annotations

from threading import Event

from PIL import Image

from studio.design import tools
from studio.design.playbooks import get_playbook, list_playbooks


def test_guidance_playbooks_list_and_topics():
    """Verify on-demand modeling playbooks cover skeleton, mates, complex solids, audit, and DMU."""
    topics = list_playbooks()
    names = {t["topic"] for t in topics}
    assert {"skeleton", "mates", "complex_solids", "assembly_audit", "dmu_loop"} <= names

    mates_doc = get_playbook("mates")
    assert mates_doc["topic"] == "mates"
    assert "Connector" in mates_doc["body"]
    assert "mirror" in mates_doc["body"]


def test_probe_runs_in_sandbox_without_creating_revision(tmp_path):
    """Verify `easycad probe` validates a B-Rep snippet in sandbox without mutating revisions."""
    root = tmp_path / "data"
    work = tmp_path / "work"
    root.mkdir()
    work.mkdir()

    probe_file = work / "try_fillet.py"
    probe_file.write_text(
        """
from build123d import Box, fillet

b = Box(40, 20, 10)
rounded = fillet(b.edges(), radius=2.0)
RESULT = {
    "valid": bool(rounded.is_valid),
    "volume_mm3": round(float(rounded.volume), 3),
    "bounds_mm": [list(rounded.bounding_box().min), list(rounded.bounding_box().max)],
}
""",
        encoding="utf-8",
    )

    session = tools.ToolSession(
        root=root,
        work=work,
        context={},
        initial_source="",
        original=None,
        stop=Event(),
        progress=lambda **_: None,
    )
    try:
        res = session.probe(script="try_fillet.py")
        assert res["result"]["valid"] is True
        assert res["result"]["volume_mm3"] > 0
        # Also verify raw build123d.Shape assigned to `result` is safely auto-summarized without JSON crash
        (work / "try_shape.py").write_text("from build123d import Box\nresult = Box(10, 20, 30)\n", encoding="utf-8")
        res_shape = session.probe(script="try_shape.py")
        assert res_shape["result"]["is_valid"] is True
        assert res_shape["result"]["volume_mm3"] == 6000.0
        # Must NOT have created or set an active revision in root!
        assert session.revision is None
        assert not list(root.iterdir())
    finally:
        session.close()


def test_render_focus_ghost_and_thinking_thumbnail_attachment(tmp_path):
    """Verify `easycad render --focus --ghost-others` zooms on target, ghosts others, and emits image URL."""
    root = tmp_path / "data"
    work = tmp_path / "work"
    root.mkdir()
    work.mkdir()

    (work / "model.py").write_text(
        """
from build123d import Box, Cylinder, Pos

show("frame", Pos(0, 0, 5) * Box(300, 200, 10), "车架", material="steel")
show("knuckle", Pos(120, 0, 25) * Cylinder(18, 30), "转向节", material="cast_iron")
""",
        encoding="utf-8",
    )

    progress_events: list[dict] = []
    session = tools.ToolSession(
        root=root,
        work=work,
        context={},
        initial_source="",
        original=None,
        stop=Event(),
        progress=lambda **kw: progress_events.append(kw),
    )
    try:
        built = session.build()
        rev = built["revision"]

        full_r = session.render(views="iso", out="full.png")
        focus_r = session.render(
            views="iso,front",
            focus="knuckle",
            ghost_others=True,
            out="focus_knuckle.png",
        )
        assert focus_r["focus"] == "knuckle"
        assert focus_r["ghost_others"] is True
        assert focus_r["image_url"] == f"/geometry/{rev}/view-focus_knuckle.png"

        # Focused bounding box must be significantly tighter than the full 300mm frame!
        full_span = full_r["bounds_mm"][1][0] - full_r["bounds_mm"][0][0]
        focus_span = focus_r["bounds_mm"][1][0] - focus_r["bounds_mm"][0][0]
        assert focus_span < full_span * 0.6

        # Both workspace PNG and served revision PNG must be valid readable images
        served_png = root / rev / "view-focus_knuckle.png"
        assert served_png.is_file()
        with Image.open(served_png) as img:
            assert img.width > 400 and img.height > 300

        # A thinking_entry with images=[{url, caption}] must have been emitted to progress()
        img_entries = [
            ev["thinking_entry"]
            for ev in progress_events
            if isinstance(ev.get("thinking_entry"), dict) and ev["thinking_entry"].get("images")
        ]
        assert len(img_entries) >= 1
        assert img_entries[-1]["images"][0]["url"] == f"/geometry/{rev}/view-focus_knuckle.png"
    finally:
        session.close()
