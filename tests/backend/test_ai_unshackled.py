"""Verification suite for AI unshackling: slim prompt without DMU ban, native multi-file Python
imports inside the macOS sandbox, open ASSEMBLY metadata & planetary/linear couplings, fast draft
builds without forced STEP round-trips, and unclamped sweep sampling.
"""

from __future__ import annotations

from pathlib import Path
from threading import Event

import pytest

from studio.assembly import relations
from studio.assembly.solver import diagnose_assembly, solve_multi_pose, solve_pose
from studio.design.agent import GUIDE
from studio.design.tools import TOOL_SPECS, ToolSession, install_cli
from studio.geometry.project_graph import (
    collect_project_files,
    compute_part_cache_keys,
    restore_modular_sources,
    save_modular_sources,
)


def test_guide_and_tool_specs_do_not_ban_proactive_dmu():
    assert "请勿主动运行" not in GUIDE
    assert "仅在用户明确要求" not in TOOL_SPECS["dmu"]["summary"]
    assert len(GUIDE) < 900


def test_native_python_multifile_import_probe_and_fast_build_in_sandbox(tmp_path: Path):
    root = tmp_path / "projects"
    work = tmp_path / "work"
    root.mkdir()
    work.mkdir()
    install_cli(work)

    # Custom user helper package + JSON config alongside single-entry model.py
    (work / "helpers").mkdir()
    (work / "helpers" / "__init__.py").write_text("", encoding="utf-8")
    (work / "helpers" / "custom_geom.py").write_text(
        """
import json
from pathlib import Path
from build123d import Box, Cylinder, Location

def load_cfg():
    return json.loads(Path("../data/spec.json").read_text(encoding="utf-8"))

def make_crank_disc(radius: float, thickness: float):
    return Cylinder(radius, thickness)
""",
        encoding="utf-8",
    )
    (work / "data").mkdir()
    (work / "data" / "spec.json").write_text('{"radius": 40.0, "thickness": 8.0}', encoding="utf-8")
    (work / "parts").mkdir()
    (work / "parts" / "disc.py").write_text(
        """
from helpers.custom_geom import load_cfg, make_crank_disc

def build():
    cfg = load_cfg()
    return define_part("disc", make_crank_disc(cfg["radius"], cfg["thickness"]), material="steel")
""",
        encoding="utf-8",
    )
    (work / "model.py").write_text(
        """
from build123d import Box, Location
from helpers.custom_geom import load_cfg

cfg = load_cfg()
base = Box(100, 100, 10).moved(Location((0, 0, -5)))
show("base", base, "基座", material="cast_iron")
disc_def = load_part("disc")
show("crank", disc_def.shape.moved(Location((0, 0, 4))), "曲柄盘", material="steel")

ASSEMBLY = {
    "design_intent": "12工位基准测试单工位原型",
    "grounded": ["base"],
    "joints": [
        {
            "a": "base",
            "b": "crank",
            "kind": "revolute",
            "label": "主曲柄轴",
            "origin": [0, 0, 0],
            "axis": [0, 0, 1],
            "limits": [0, 360],
            "hardpoint_role": "station_1_spindle",
        }
    ],
}
""",
        encoding="utf-8",
    )

    # Verify cache keys depend on custom helper modules, not just skeleton.py
    files_v1 = collect_project_files(work)
    assert "helpers/custom_geom.py" in files_v1
    assert "data/spec.json" in files_v1
    ck1 = compute_part_cache_keys(files_v1)["disc"]
    files_v2 = dict(files_v1)
    files_v2["data/spec.json"] = '{"radius": 45.0, "thickness": 8.0}'
    ck2 = compute_part_cache_keys(files_v2)["disc"]
    assert ck1 != ck2

    # Reserved top-level name `studio` must be rejected so user files never shadow trusted kernel
    with pytest.raises(ValueError):
        save_modular_sources(tmp_path / "bad1", {"studio/hijack.py": "x = 1"})
    with pytest.raises(ValueError):
        save_modular_sources(tmp_path / "bad2", {"studio.py": "x = 1"})

    session = ToolSession(
        root=root,
        work=work,
        context={},
        initial_source="",
        original=None,
        stop=Event(),
        progress=lambda **_kw: None,
    )
    try:
        # 1. Fast draft build skips STEP export/readback
        fast_res = session.build(fast=True)
        assert len(fast_res["parts"]) == 2
        assert fast_res["exchange"]["deferred"] is True
        assert session.needs_final_step_export() is True
        # Extra metadata fields in ASSEMBLY and joints were preserved!
        assert fast_res["assembly"]["design_intent"] == "12工位基准测试单工位原型"
        assert fast_res["assembly"]["joints"][0]["hardpoint_role"] == "station_1_spindle"

        # 2. Micro-probe script can also import project's custom helper package!
        (work / "probes").mkdir()
        (work / "probes" / "check_helper.py").write_text(
            """
from helpers.custom_geom import load_cfg, make_crank_disc
s = make_crank_disc(load_cfg()["radius"], 8.0)
RESULT = {"valid": s.is_valid, "vol": round(s.volume, 2)}
""",
            encoding="utf-8",
        )
        pr = session.probe(script="probes/check_helper.py")
        assert pr["result"]["valid"] is True
        assert pr["result"]["vol"] > 30000

        # 3. Unclamped sweep sampling (--steps 37 across 0..360 deg = every 10 deg)
        sw = session.drive(joint=0, sweep=True, steps=37)
        assert len(sw["samples"]) == 37

        # 4. Full build completes real STEP export & readback and persists all custom files
        full_res = session.build(force=True, fast=False)
        assert not full_res["exchange"].get("deferred")
        assert full_res["exchange"]["expected"] == 2
        assert full_res["exchange"]["read"] == 2
        assert session.needs_final_step_export() is False

        rev_dir = root / full_res["revision"]
        assert (rev_dir / "geometry" / "model.step").is_file()
        fresh_work = tmp_path / "restored_work"
        fresh_work.mkdir()
        assert restore_modular_sources(rev_dir, fresh_work) is True
        assert (fresh_work / "helpers" / "custom_geom.py").is_file()
        assert (fresh_work / "data" / "spec.json").is_file()
    finally:
        session.close()


def test_open_schema_planetary_willis_and_general_linear_couplings(tmp_path: Path):
    # Housing (grounded), Stage-1 Sun (Zs=20), Ring (Zr=60), Carrier (Zc), Planet (Zp=20 on Carrier)
    parts = [
        {"key": "housing"},
        {"key": "sun"},
        {"key": "ring"},
        {"key": "carrier"},
        {"key": "planet"},
    ]
    raw = {
        "grounded": ["housing"],
        "system_note": "两级行星差动测试",
        "joints": [
            {"a": "housing", "b": "sun", "kind": "revolute", "label": "太阳轮", "origin": [0, 0, 0], "axis": [0, 0, 1]},
            {"a": "housing", "b": "ring", "kind": "revolute", "label": "内齿圈", "origin": [0, 0, 0], "axis": [0, 0, 1]},
            {"a": "housing", "b": "carrier", "kind": "revolute", "label": "行星架", "origin": [0, 0, 0], "axis": [0, 0, 1]},
            {"a": "carrier", "b": "planet", "kind": "revolute", "label": "行星轮自转", "origin": [40, 0, 0], "axis": [0, 0, 1]},
        ],
        "couplings": [
            # 3-port Willis equation: Zs * q_sun + Zr * q_ring - (Zs + Zr) * q_carrier = 0
            {
                "kind": "planetary",
                "joint_sun": 0,
                "joint_ring": 1,
                "joint_carrier": 2,
                "z_sun": 20,
                "z_ring": 60,
                "label": "一级行星威利斯方程",
            },
            # Relative planet spin on carrier: Zp * q_planet + Zr * (q_carrier - q_ring) = 0
            {
                "kind": "linear",
                "terms": [
                    {"joint": 3, "coeff": 20.0},
                    {"joint": 2, "coeff": 60.0},
                    {"joint": 1, "coeff": -60.0},
                ],
                "label": "行星轮啮合自转方程",
            },
        ],
    }
    asm = relations.evaluate(raw, parts, tmp_path)
    assert asm["issues"] == []
    assert asm["system_note"] == "两级行星差动测试"
    diag = diagnose_assembly(asm)
    # 4 revolute joints - 2 independent linear coupling equations = 2 DOF (differential!)
    assert diag["dof"] == 2

    # Case 1: Lock Ring at 0 deg, drive Sun by 360 deg -> Carrier must rotate by 20/(20+60)*360 = 90 deg,
    # and Planet relative spin on carrier must be -(60/20)*90 = -270 deg (so absolute planet rotation = 90 - 270 = -180 deg)!
    sol = solve_multi_pose(asm, {0: 360.0, 1: 0.0})
    assert sol["pos_residual_mm"] < 1e-8
    # Verify carrier rotation angle = 90 deg around +Z (cos 90 = 0, sin 90 = 1)
    T_carrier = sol["poses"]["carrier"]
    assert abs(float(T_carrier[0, 0]) - 0.0) < 1e-6
    assert abs(float(T_carrier[1, 0]) - 1.0) < 1e-6

    # Case 2: Fixed-ring 1-DOF reducer (Ring rigid to housing, joint_ring omitted)
    raw_fixed_ring = {
        "grounded": ["housing"],
        "joints": [
            {"a": "housing", "b": "sun", "kind": "revolute", "label": "太阳轮", "origin": [0, 0, 0], "axis": [0, 0, 1]},
            {"a": "housing", "b": "carrier", "kind": "revolute", "label": "行星架", "origin": [0, 0, 0], "axis": [0, 0, 1]},
            {"a": "carrier", "b": "planet", "kind": "revolute", "label": "行星轮", "origin": [40, 0, 0], "axis": [0, 0, 1]},
        ],
        "couplings": [
            {"kind": "planetary", "joint_sun": 0, "joint_carrier": 1, "z_sun": 20, "z_ring": 60},
            {"kind": "phase", "joint_a": 1, "joint_b": 2, "ratio": -3.0, "phase_deg": 15.0},
        ],
    }
    asm_1dof = relations.evaluate(raw_fixed_ring, parts[:4] + [parts[4]], tmp_path)
    assert asm_1dof["issues"] == []
    assert diagnose_assembly(asm_1dof)["dof"] == 1
    sol_1dof = solve_pose(asm_1dof, 0, 180.0)
    # Sun=180 deg -> Carrier = 45 deg
    Tc = sol_1dof["poses"]["carrier"]
    assert abs(float(Tc[0, 0]) - (2**0.5 / 2)) < 1e-6
    assert abs(float(Tc[1, 0]) - (2**0.5 / 2)) < 1e-6
