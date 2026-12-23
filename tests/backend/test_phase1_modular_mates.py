"""Phase 1 TDD specs: Mate Connectors, symmetric mirroring, and modular cached assembly builds."""

from __future__ import annotations

from threading import Event

import numpy as np
import pytest
from build123d import Box, Cylinder, Pos, Rot, Sphere

from studio.design import tools


def test_connector_extraction_mate_chain_and_mirror_symmetry():
    from studio.assembly.connectors import AssemblyBuilder, Connector, define_part

    # 1. Subframe cradle with tilted left/right kingpin mounts (13 deg inclination, 7 deg caster)
    cradle_shape = Box(200, 400, 30)
    l_mount_rot = Rot(13, 7, 0)
    r_mount_rot = Rot(-13, 7, 0)
    l_axis = tuple((l_mount_rot * Pos(0, 0, 1)).position)
    l_xaxis = tuple((l_mount_rot * Pos(1, 0, 0)).position)
    r_axis = tuple((r_mount_rot * Pos(0, 0, 1)).position)
    r_xaxis = tuple((r_mount_rot * Pos(1, 0, 0)).position)

    cradle_def = define_part(
        "cradle",
        cradle_shape,
        material="steel",
        connectors={
            "l_kingpin": Connector(origin=(40.0, 180.0, 15.0), z_axis=l_axis, x_axis=l_xaxis),
            "r_kingpin": Connector(origin=(40.0, -180.0, 15.0), z_axis=r_axis, x_axis=r_xaxis),
        },
    )

    # 2. Knuckle modeled purely in its own simple local frame!
    #    - kingpin socket at local (0, 0, 0) with axis +Z
    #    - wheel spindle protruding along +Y at local (0, 45, 50)
    #    - ball-joint cup at local (12, 10, -25)
    knuckle_body = (
        Pos(0, 0, 25) * Box(36, 36, 70)
        + Pos(0, 45, 50) * Rot(90, 0, 0) * Cylinder(14, 40)
        - Pos(12, 10, -5) * Sphere(11)
    )
    knuckle_def = define_part(
        "knuckle",
        knuckle_body,
        material="cast_iron",
        connectors={
            "kingpin": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "spindle": Connector.coaxial(knuckle_body, near=(0, 55, 50), axis=(0, 1, 0), end="top"),
            "ball_cup": Connector.spherical(knuckle_body, near=(12, 10, -5)),
        },
    )

    # 3. Brake disc modeled purely at local origin (axis +Z, mounting face at Z = -4)
    disc_shape = Cylinder(156, 25) - Cylinder(32, 30)
    disc_def = define_part(
        "brake_disc",
        disc_shape,
        material="cast_iron",
        connectors={
            "hub_bore": Connector.planar(disc_shape, near=(60, 0, -12.5), normal=(0, 0, -1)),
        },
    )

    asm = AssemblyBuilder()
    asm.place(cradle_def, "cradle", "副车架", group="底盘")
    asm.place(knuckle_def, "l_knuckle", "左转向节", group="左悬架")
    asm.place(knuckle_def, "r_knuckle", "右转向节", group="右悬架", mirror="XZ")
    asm.place(disc_def, "l_disc", "左刹车盘", group="左悬架")
    asm.place(disc_def, "r_disc", "右刹车盘", group="右悬架")

    asm.ground("cradle")
    asm.mate("cradle", "l_kingpin", "l_knuckle", "kingpin", kind="revolute", limits=(-32, 32), label="左主销转向")
    asm.mate("cradle", "r_kingpin", "r_knuckle", "kingpin", kind="revolute", limits=(-32, 32), label="右主销转向")
    asm.mate("l_knuckle", "spindle", "l_disc", "hub_bore", kind="revolute", flip=True, label="左轮毂旋转")
    asm.mate("r_knuckle", "spindle", "r_disc", "hub_bore", kind="revolute", flip=True, label="右轮毂旋转")

    resolved = asm.resolve()
    world_shapes = resolved["shapes"]
    definition = resolved["assembly"]

    assert definition["grounded"] == ["cradle"]
    assert len(definition["joints"]) == 4

    # Left & right brake discs must land symmetrically across Y=0 without a single manual trig line!
    l_center = np.array(tuple(world_shapes["l_disc"].bounding_box().center()), dtype=float)
    r_center = np.array(tuple(world_shapes["r_disc"].bounding_box().center()), dtype=float)
    assert l_center[0] == pytest.approx(r_center[0], abs=1e-3)
    assert l_center[1] == pytest.approx(-r_center[1], abs=1e-3)
    assert l_center[2] == pytest.approx(r_center[2], abs=1e-3)
    assert l_center[1] > 200.0  # outboard of kingpin Y=180

    # Extracted spherical connector must match exact sphere center (12, 10, -5)
    assert np.allclose(knuckle_def.connectors["ball_cup"].origin, [12.0, 10.0, -5.0], atol=1e-4)

    # Zero-pose mate closure error on all 4 tree mates must be machine-zero (< 1e-6 mm)
    for spec in resolved["mate_specs"]:
        assert spec["pos_error_mm"] < 1e-6
        assert spec["angle_error_deg"] < 1e-5


def test_modular_sandbox_build_cache_invalidation_and_fault_isolation(tmp_path):
    root = tmp_path / "projects"
    work = tmp_path / "work"
    root.mkdir()
    (work / "parts").mkdir(parents=True)

    (work / "skeleton.py").write_text(
        "TRACK_HALF = 120.0\nHUB_R = 24.0\n",
        encoding="utf-8",
    )
    (work / "parts" / "frame.py").write_text(
        "from build123d import Box\n"
        "PART = define_part('frame', Box(80, TRACK_HALF * 2, 16), material='steel', connectors={\n"
        "    'l_mount': Connector(origin=(0, TRACK_HALF, 8), z_axis=(0, 0, 1)),\n"
        "    'r_mount': Connector(origin=(0, -TRACK_HALF, 8), z_axis=(0, 0, 1)),\n"
        "})\n",
        encoding="utf-8",
    )
    (work / "parts" / "hub.py").write_text(
        "from build123d import Cylinder, Pos\n"
        "PART = define_part('hub', Pos(0, 0, 15) * Cylinder(HUB_R, 30), material='aluminum', connectors={\n"
        "    'base': Connector(origin=(0, 0, 0), z_axis=(0, 0, 1)),\n"
        "})\n",
        encoding="utf-8",
    )
    (work / "assembly.py").write_text(
        "frame = load_part('frame')\n"
        "hub = load_part('hub')\n"
        "place(frame, 'frame', '底架', group='底盘')\n"
        "place(hub, 'l_hub', '左轮毂', group='左轮')\n"
        "place(hub, 'r_hub', '右轮毂', group='右轮', mirror='XZ')\n"
        "ground('frame')\n"
        "mate('frame', 'l_mount', 'l_hub', 'base', kind='revolute', label='左轮转轴')\n"
        "mate('frame', 'r_mount', 'r_hub', 'base', kind='revolute', label='右轮转轴')\n",
        encoding="utf-8",
    )

    previews: list[dict] = []
    session = tools.ToolSession(
        root=root,
        work=work,
        context={"name": "模块化总成测试"},
        initial_source="",
        original=None,
        stop=Event(),
        progress=lambda **kw: previews.append(kw["preview"]) if "preview" in kw else None,
    )
    try:
        # 1. Initial modular build succeeds and exports valid STEP + assembly joints
        res1 = session.build()
        assert len(res1["parts"]) == 3
        assert res1["exchange"]["valid"] is True
        assert res1["exchange"]["read"] == 3
        assert res1["cache_stats"]["misses"] == 2
        assert res1["cache_stats"]["hits"] == 0
        assert len(res1["assembly"]["joints"]) == 2

        # 2. Editing only hub.py hits cache for frame.py (hits=1, misses=1)
        (work / "parts" / "hub.py").write_text(
            "from build123d import Cylinder, Pos\n"
            "PART = define_part('hub', Pos(0, 0, 20) * Cylinder(HUB_R, 40), material='aluminum', connectors={\n"
            "    'base': Connector(origin=(0, 0, 0), z_axis=(0, 0, 1)),\n"
            "})\n",
            encoding="utf-8",
        )
        res2 = session.build()
        assert res2["cache_stats"]["hits"] == 1
        assert res2["cache_stats"]["misses"] == 1

        # 3. Editing shared skeleton.py invalidates BOTH parts (hits=0, misses=2)
        (work / "skeleton.py").write_text(
            "TRACK_HALF = 140.0\nHUB_R = 24.0\n",
            encoding="utf-8",
        )
        res3 = session.build()
        assert res3["cache_stats"]["hits"] == 0
        assert res3["cache_stats"]["misses"] == 2
        l_hub_part = next(p for p in res3["parts"] if p["key"] == "l_hub")
        assert (l_hub_part["bounds_mm"][0][1] + l_hub_part["bounds_mm"][1][1]) * 0.5 == pytest.approx(140.0, abs=1e-2)

        # 4. Fault isolation: adding a broken part fails with exact file attribution while keeping prior parts in preview
        (work / "parts" / "bad_caliper.py").write_text(
            "from build123d import Box, fillet\n"
            "b = Box(10, 10, 10)\n"
            "# Impossible R50 fillet on a 10mm box\n"
            "PART = define_part('bad_caliper', fillet(b.edges(), 50.0))\n",
            encoding="utf-8",
        )
        (work / "assembly.py").write_text(
            (work / "assembly.py").read_text(encoding="utf-8")
            + "\nbad = load_part('bad_caliper')\nplace(bad, 'caliper', '卡钳')\n",
            encoding="utf-8",
        )
        previews.clear()
        with pytest.raises(RuntimeError) as exc_info:
            session.build()
        assert "bad_caliper.py" in str(exc_info.value)
        # Valid parts built/cached before the failing part were still streamed to preview!
        assert any(len(p["report"]["parts"]) >= 3 for p in previews)
    finally:
        session.close()
