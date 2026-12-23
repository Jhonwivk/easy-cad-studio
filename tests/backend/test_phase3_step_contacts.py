"""Phase 3 TDD tests: enhanced contact graph (cone, NURBS canonicalization, air-gap coaxial),
easycad contacts impact query, and STEP XDE shared-definition + multi-file ZIP package import.
"""

from __future__ import annotations

import zipfile
from threading import Event

from build123d import Box, Compound, Cone, Cylinder, Pos, export_step
from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert

from studio.assembly.contact_graph import infer_assembly_relations
from studio.design import tools
from studio.projects import viewer


def test_contact_graph_cone_nurbs_canonicalization_and_air_gap_coaxial():
    """Verify Cone coaxial, NURBS B-spline cylinder/plane canonicalization, and 0.9mm air-gap coaxial."""
    # 1. NURBS-converted shaft + housing (all analytical faces turned into BSplineSurfaces!)
    raw_housing = Box(50, 50, 20) - Cylinder(10.0, 25.0)
    raw_shaft = Pos(0, 0, 5) * Cylinder(9.8, 30.0) + Pos(0, 0, 12.5) * Cylinder(16.0, 5.0)
    nurbs_housing = Compound.cast(BRepBuilderAPI_NurbsConvert(raw_housing.wrapped, True).Shape())
    nurbs_shaft = Compound.cast(BRepBuilderAPI_NurbsConvert(raw_shaft.wrapped, True).Shape())

    res_nurbs = infer_assembly_relations({"housing": nurbs_housing, "shaft": nurbs_shaft})
    joints_nurbs = res_nurbs["joints"]
    assert len(joints_nurbs) == 1
    assert joints_nurbs[0]["kind"] in ("revolute", "cylindrical")
    assert joints_nurbs[0]["source"] == "inferred"
    assert joints_nurbs[0]["confidence"] >= 0.75

    # 2. Tapered cone seat (outer cone + matching inner conical seat)
    cone_outer = Pos(0, 0, 10) * Cone(12.0, 6.0, 20.0)
    cone_housing = Pos(0, 0, 10) * Box(40, 40, 20) - Pos(0, 0, 10) * Cone(12.05, 6.05, 20.0)
    res_cone = infer_assembly_relations({"seat": cone_housing, "taper_pin": cone_outer})
    joints_cone = res_cone["joints"]
    assert len(joints_cone) == 1
    assert joints_cone[0]["kind"] in ("revolute", "cylindrical")
    assert any(ev["kind"] == "coaxial_cone" for ev in joints_cone[0]["evidence"])

    # 3. Air-gap coaxial (0.9 mm radial clearance between pin R=9.1 and bore R=10.0)
    air_bore = Box(40, 40, 20) - Cylinder(10.0, 25.0)
    air_pin = Cylinder(9.1, 24.0)
    res_air = infer_assembly_relations({"bore": air_bore, "pin": air_pin})
    joints_air = res_air["joints"]
    assert len(joints_air) == 1
    assert joints_air[0]["kind"] == "cylindrical"
    assert joints_air[0]["fit_type"] == "air_gap"
    assert joints_air[0]["confidence"] < 0.85


def test_easycad_contacts_cli_and_part_impact_analysis(tmp_path):
    """Verify ToolSession.contacts() reports geometric neighbors, declared mates, and shared part_def siblings."""
    root = tmp_path / "data"
    work = tmp_path / "work"
    root.mkdir()
    work.mkdir()
    (work / "parts").mkdir()

    (work / "skeleton.py").write_text("ARM_LEN = 60.0\n", encoding="utf-8")
    (work / "parts" / "base.py").write_text(
        """
from build123d import Box, Cylinder, Pos

def build():
    s = Pos(0, 0, 5) * Box(120, 40, 10) - Pos(-40, 0, 5) * Cylinder(6, 15) - Pos(40, 0, 5) * Cylinder(6, 15)
    return define_part(
        "base",
        s,
        material="steel",
        connectors={
            "l_hole": Connector.coaxial(s, near=(-40, 0, 5), axis=(0, 0, 1), end="top"),
            "r_hole": Connector.coaxial(s, near=(40, 0, 5), axis=(0, 0, 1), end="top"),
        },
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "pin.py").write_text(
        """
from build123d import Cylinder, Pos

def build():
    s = Pos(0, 0, 10) * Cylinder(5.9, 20) + Pos(0, 0, 22) * Cylinder(9, 4)
    return define_part(
        "pin",
        s,
        material="steel",
        connectors={"shank": Connector(origin=(0, 0, 10), z_axis=(0, 0, 1))},
    )
""",
        encoding="utf-8",
    )
    (work / "assembly.py").write_text(
        """
base = load_part("base")
pin = load_part("pin")
place("base", base, "底座")
place("l_pin", pin, "左销轴")
place("r_pin", pin, "右销轴")
ground("base")
mate("base", "l_hole", "l_pin", "shank", kind="revolute", limits=(-30, 30), label="左销转动")
mate("base", "r_hole", "r_pin", "shank", kind="revolute", limits=(-30, 30), label="右销转动")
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
        session.build()
        all_contacts = session.contacts()
        assert len(all_contacts["inferred_joints"]) >= 2

        impact = session.contacts(part="l_pin")
        assert impact["part"]["key"] == "l_pin"
        assert "r_pin" in impact["shared_part_def_siblings"]
        assert any(j["a"] == "base" or j["b"] == "base" for j in impact["declared_joints"])
        assert any(c["neighbor"] == "base" for c in impact["geometric_contacts"])
    finally:
        session.close()


def test_step_xde_shared_definitions_and_zip_package_import(tmp_path):
    """Verify STEP import groups identical repeated instances by part_def and supports .zip packages."""
    # Create an assembly STEP containing 1 base plate + 3 identical M8 bolts at different locations
    base = Pos(0, 0, 5) * Box(100, 40, 10)
    base.label = "base_plate"
    bolts = []
    for idx, x in enumerate((-30, 0, 30), start=1):
        b = Pos(x, 0, 15) * Cylinder(4, 16)
        b.label = f"bolt_{idx}"
        bolts.append(b)
    asm = Compound(label="fixture", children=[base, *bolts])
    step_path = tmp_path / "fixture.step"
    export_step(asm, str(step_path))

    # Pack into a multi-file .zip archive (main assembly + child part file)
    child_step = tmp_path / "bolt_ref.step"
    child_bolt = Cylinder(4, 16)
    child_bolt.label = "bolt_ref"
    export_step(child_bolt, str(child_step))
    zip_path = tmp_path / "fixture_pkg.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.write(step_path, arcname="fixture.step")
        zf.write(child_step, arcname="parts/bolt_ref.step")

    doc = viewer.read_step_package(zip_path, f"test-pkg-{tmp_path.name}")
    assert len(doc["parts"]) == 4
    assert "package_info" in doc
    assert "fixture.step" in doc["package_info"]["entry_file"]
    assert len(doc["package_info"]["step_files"]) == 2

    # The 3 identical bolts must share the same geometry part_def with instance_count == 3
    bolt_parts = [p for p in doc["parts"] if p["label"].startswith("bolt_")]
    assert len(bolt_parts) == 3
    bolt_defs = {p.get("part_def") for p in bolt_parts}
    assert len(bolt_defs) == 1
    assert None not in bolt_defs
    assert all(p.get("instance_count") == 3 for p in bolt_parts)
