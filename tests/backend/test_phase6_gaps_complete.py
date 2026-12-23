"""Backend tests for Phase 6 closure: XCAF instanced STEP, shared-instance fork contract,
joint-type switching, multi-DOF drive API, multi-file STEP package placeholders, and supplier re-import.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from build123d import Box, Compound, Cylinder, Location, export_step, import_step
from fastapi.testclient import TestClient

from studio.api.contracts import Design
from studio.app import app
from studio.assembly.connectors import AssemblyBuilder, Connector, define_part
from studio.geometry.exchange import export_instanced_step
from studio.projects import viewer
from studio.projects import workspace as ws


def test_xcaf_instanced_step_roundtrip_shares_product_definitions(tmp_path: Path):
    bolt = define_part(
        "m10_bolt",
        Cylinder(5, 20),
        connectors={"base": Connector((0, 0, -10), (0, 0, 1))},
        color="#64748b",
    )
    plate = define_part(
        "plate",
        Box(120, 60, 10),
        connectors={
            "h1": Connector((-40, 0, 5), (0, 0, 1)),
            "h2": Connector((0, 0, 5), (0, 0, 1)),
            "h3": Connector((40, 0, 5), (0, 0, 1)),
        },
        color="#94a3b8",
    )
    asm = AssemblyBuilder()
    asm.place(plate, "plate", "底板")
    asm.place(bolt, "bolt_1", "螺栓1", group="紧固件")
    asm.place(bolt, "bolt_2", "螺栓2", group="紧固件")
    asm.place(bolt, "bolt_3", "螺栓3", group="紧固件")
    asm.ground("plate")
    asm.mate("plate", "h1", "bolt_1", "base", kind="fastened")
    asm.mate("plate", "h2", "bolt_2", "base", kind="fastened")
    asm.mate("plate", "h3", "bolt_3", "base", kind="fastened")
    res = asm.resolve()

    roots = [
        {
            "key": "@root",
            "label": "InstancedTest",
            "children": [
                {"key": "plate", "children": []},
                {
                    "key": "@fasteners",
                    "label": "紧固件",
                    "children": [
                        {"key": "bolt_1", "children": []},
                        {"key": "bolt_2", "children": []},
                        {"key": "bolt_3", "children": []},
                    ],
                },
            ],
        }
    ]
    meta = {
        k: {
            "label": inst.label,
            "color": inst.color,
            "part_def": inst.part_def.slug,
            "mirror": inst.mirror,
            "transform": res["transforms"][k],
        }
        for k, inst in asm.instances.items()
    }
    out = tmp_path / "instanced.step"
    ok = export_instanced_step(
        roots,
        res["shapes"],
        meta,
        out,
        def_shapes={"plate": plate.shape, "m10_bolt": bolt.shape},
    )
    assert ok is True
    txt = out.read_text(errors="ignore")
    # 3 bolts share 1 PRODUCT definition -> total PRODUCT <= 4 (root, fasteners subasm, plate, m10_bolt)
    assert txt.count("PRODUCT(") <= 4
    assert txt.count("NEXT_ASSEMBLY_USAGE_OCCURRENCE(") >= 4
    loaded = import_step(str(out))
    assert len(loaded.solids()) == 4
    assert loaded.is_valid


def test_design_contract_accepts_instance_scope():
    req = Design(project="p1", text="只把这颗螺栓加长 5mm", instance_scope="fork")
    assert req.instance_scope == "fork"
    req2 = Design(project="p1", text="同步加长", instance_scope="shared")
    assert req2.instance_scope == "shared"


def test_joint_update_multi_dof_and_supplier_reimport_api(tmp_path: Path, monkeypatch):
    # Isolate workspace state in tmp_path so tests never touch user's real projects
    monkeypatch.setattr(ws, "ROOT", tmp_path / "projects")
    monkeypatch.setattr(viewer, "CACHE", tmp_path / "views")
    ws.ROOT.mkdir(parents=True, exist_ok=True)
    ws.data.clear()
    ws.data.update({"projects": {}, "active": ""})
    ws.job = None

    # Build a 3-part 2-DOF articulated STEP (base -> arm1 -> arm2)
    base = Box(40, 40, 20).moved(Location((0, 0, 10)))
    base.label = "Base"
    arm1 = Box(60, 16, 16).moved(Location((30, 0, 28)))
    arm1.label = "UpperArm"
    arm2 = Box(50, 14, 14).moved(Location((80, 0, 28)))
    arm2.label = "Forearm"
    v1_step = tmp_path / "robot_v1.step"
    export_step(Compound(label="ArmV1", children=[base, arm1, arm2]), str(v1_step))

    client = TestClient(app, base_url="http://127.0.0.1")
    headers = {"X-EasyCAD": "1"}

    # 1. Import V1 STEP
    r_open = client.post("/api/view/open?name=ArmV1.step", content=v1_step.read_bytes(), headers=headers)
    assert r_open.status_code == 200, r_open.text
    st = client.get("/api/state").json()
    proj_id = st["active"]
    ver1 = st["model"]["id"]
    parts1 = st["model"]["parts"]
    assert len(parts1) == 3
    by_lbl = {p["label"]: p["key"] for p in parts1}
    k_base, k_arm1, k_arm2 = by_lbl["Base"], by_lbl["UpperArm"], by_lbl["Forearm"]

    # 2. Confirm 2 revolute joints via /api/dmu/confirm_relations
    r_conf = client.post(
        "/api/dmu/confirm_relations",
        headers=headers,
        json={
            "project": proj_id,
            "version": ver1,
            "grounded": [k_base],
            "joints": [
                {
                    "a": k_base,
                    "b": k_arm1,
                    "kind": "revolute",
                    "label": "J1",
                    "origin": [0, 0, 20],
                    "axis": [0, 0, 1],
                    "limits": [-90, 90],
                },
                {
                    "a": k_arm1,
                    "b": k_arm2,
                    "kind": "revolute",
                    "label": "J2",
                    "origin": [60, 0, 28],
                    "axis": [0, 1, 0],
                    "limits": [-60, 60],
                },
            ],
            "constraints": [],
        },
    )
    assert r_conf.status_code == 200, r_conf.text
    assert r_conf.json()["assembly"]["diagnosis"]["dof"] == 2

    # 3. Simultaneous multi-DOF drive via /api/assembly/drive_multi
    r_multi = client.post(
        "/api/assembly/drive_multi",
        headers=headers,
        json={"project": proj_id, "version": ver1, "drivers": {"0": 30.0, "1": 20.0}},
    )
    assert r_multi.status_code == 200, r_multi.text
    poses = r_multi.json()["poses"]
    assert k_arm1 in poses and k_arm2 in poses

    # 4. Interactive joint type switch: J2 revolute -> rigid drops DOF 2 -> 1
    r_upd = client.post(
        "/api/dmu/update_joint",
        headers=headers,
        json={"project": proj_id, "version": ver1, "index": 1, "kind": "rigid"},
    )
    assert r_upd.status_code == 200, r_upd.text
    assert r_upd.json()["assembly"]["diagnosis"]["dof"] == 1
    assert r_upd.json()["assembly"]["joints"][1]["kind"] == "rigid"

    # Switch back to revolute before testing supplier revision inheritance
    r_upd2 = client.post(
        "/api/dmu/update_joint",
        headers=headers,
        json={"project": proj_id, "version": ver1, "index": 1, "kind": "revolute", "limits": [-60, 60]},
    )
    assert r_upd2.status_code == 200, r_upd2.text

    # 5. Supplier revision V2: thicken arm1, add a 4th part (sensor), keep base & arm2 unchanged
    arm1_v2 = Box(60, 20, 20).moved(Location((30, 0, 28)))
    arm1_v2.label = "UpperArm"
    sensor = Box(12, 12, 12).moved(Location((105, 0, 28)))
    sensor.label = "EndSensor"
    v2_step = tmp_path / "robot_v2.step"
    export_step(Compound(label="ArmV2", children=[base, arm1_v2, arm2, sensor]), str(v2_step))

    r_reimp = client.post(
        f"/api/view/reimport?project={proj_id}&name=ArmV2.step",
        content=v2_step.read_bytes(),
        headers=headers,
    )
    assert r_reimp.status_code == 200, r_reimp.text
    payload = r_reimp.json()
    audit = payload["revision_audit"]
    assert len(audit["unchanged"]) == 2
    assert len(audit["modified"]) == 1
    assert len(audit["added"]) == 1
    assert len(audit["removed"]) == 0
    assert audit["inherited_joints"] == 2
    assert audit["broken_joints"] == []
    # Verify new candidate inherited the 2-DOF assembly override cleanly!
    st2 = client.get("/api/state").json()
    assert st2["model"]["assembly"]["diagnosis"]["dof"] == 2
    assert len(st2["model"]["assembly"]["joints"]) == 2


def test_step_package_missing_external_ref_creates_placeholder(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(viewer, "CACHE", tmp_path / "views")
    part_step = tmp_path / "entry.step"
    b = Box(20, 20, 20)
    b.label = "主壳体"
    export_step(Compound(label="PkgTop", children=[b]), str(part_step))
    # Inject a synthetic AP214 DOCUMENT_FILE reference to an absent child STEP
    raw = part_step.read_text(errors="ignore").replace("ENDSEC;", "/* DOCUMENT_FILE('missing_gear.step') */\nENDSEC;", 1)
    part_step.write_text(raw)

    pkg_zip = tmp_path / "pkg.zip"
    with zipfile.ZipFile(pkg_zip, "w") as zf:
        zf.write(part_step, arcname="entry.step")

    doc = viewer.read_step_package(pkg_zip, "pkgtest0000000000000000000000001")
    assert doc["package_info"]["missing_references"] == ["missing_gear.step"]
    # Missing placeholder node appended to tree
    all_nodes = []
    def _walk(ns):
        for n in ns:
            all_nodes.append(n)
            _walk(n.get("children") or [])
    _walk(doc["roots"])
    assert any(n.get("key", "").startswith("@missing-") and "missing_gear.step" in n.get("label", "") for n in all_nodes)
