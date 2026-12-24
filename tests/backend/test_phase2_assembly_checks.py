"""Phase 2 TDD tests: 4-layer spatial audit (separation vector, flexible exemption, floating parts,
mate closure) and multi-DOF coupled kinematics + graceful closed-loop fallback.
"""

from __future__ import annotations

from threading import Event

import numpy as np
import pytest

from studio.assembly.solver import solve_multi_pose, solve_pose
from studio.design import tools


def test_four_layer_check_separation_flexible_floating_and_mate_closure(tmp_path):
    """Verify L1 separation vector + flexible exemption, L2 floating detection, L3 mate closure."""
    root = tmp_path / "data"
    work = tmp_path / "work"
    root.mkdir()
    work.mkdir()

    # Build an assembly with:
    # - base (grounded solid, X: -50..50, Y: -20..20, Z: 0..10)
    # - clash_block (solid overlapping base in Z by 3 mm -> X: -10..10, Y: -10..10, Z: 7..27)
    # - rubber_boot (flexible part overlapping base -> must NOT be counted as hard overlap)
    # - floating_bolt (solid hovering 15 mm above base with no contact/mate -> must be flagged floating)
    # - detached_arm (declared mated to base via revolute joint at [40,0,10], but actually placed 5 mm away -> mate_closure fail)
    (work / "model.py").write_text(
        """
from build123d import Box, Cylinder, Pos

base = Pos(0, 0, 5) * Box(100, 40, 10)
clash_block = Pos(0, 0, 17) * Box(20, 20, 20)
rubber_boot = Pos(-35, 0, 10) * Cylinder(8, 12)
floating_bolt = Pos(30, 0, 35) * Cylinder(4, 10)
detached_arm = Pos(45, 0, 20) * Box(10, 10, 10)

show("base", base, "底座", material="steel")
show("clash_block", clash_block, "干涉块", material="aluminum")
show("rubber_boot", rubber_boot, "橡胶防尘套", material="rubber", role="flexible")
show("floating_bolt", floating_bolt, "悬空螺栓", material="steel")
show("detached_arm", detached_arm, "脱开摇臂", material="aluminum")

ASSEMBLY = {
    "grounded": ["base"],
    "joints": [
        {
            "kind": "revolute",
            "a": "base",
            "b": "detached_arm",
            "label": "底座-摇臂铰链",
            "origin": [40.0, 0.0, 10.0],
            "axis": [0.0, 1.0, 0.0],
            "limits": [-30.0, 30.0],
        }
    ],
    "constraints": [],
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
        session.build()
        chk = session.check()
    finally:
        session.close()

    # L1: clash_block vs base is hard overlap with separation vector (~3 mm along Z)
    hard_pairs = {tuple(sorted((o["a"], o["b"]))) for o in chk["overlaps"]}
    assert ("base", "clash_block") in hard_pairs
    # Flexible rubber_boot overlap must NOT be in hard overlaps; must be in expected_overlaps
    assert ("base", "rubber_boot") not in hard_pairs
    exp_pairs = {tuple(sorted((o["a"], o["b"]))) for o in chk["expected_overlaps"]}
    assert ("base", "rubber_boot") in exp_pairs

    clash = next(o for o in chk["overlaps"] if {o["a"], o["b"]} == {"base", "clash_block"})
    assert "penetration_mm" in clash and len(clash["penetration_mm"]) == 3
    assert "separation_mm" in clash and len(clash["separation_mm"]) == 3
    # Minimum penetration axis is Z (~3.0 mm)
    assert abs(clash["penetration_mm"][2] - 3.0) < 0.05
    assert abs(abs(clash["separation_mm"][2]) - 3.0) < 0.05

    # L2: floating_bolt (hovering 20 mm above base, no joint) must be flagged in floating_parts
    floating_keys = {f["key"] for f in chk["floating_parts"]}
    assert "floating_bolt" in floating_keys
    assert "base" not in floating_keys
    assert "clash_block" not in floating_keys

    # L3: detached_arm is declared mated to base but has a ~5 mm B-Rep gap -> flagged in mate_closure
    bad_mates = [m for m in chk["mate_closure"] if not m["closed"]]
    assert any({m["a"], m["b"]} == {"base", "detached_arm"} and m["brep_gap_mm"] > 4.0 for m in bad_mates)


def test_multi_dof_coupled_motion_and_graceful_closed_loop_fallback():
    """Verify multi-DOF coupled solving (bump + steering) and graceful over-constrained degradation."""
    # Two-DOF serial/branching suspension-like chain:
    # ground -> arm (revolute jounce around X at [0,0,0]) -> knuckle (revolute steer around Z at [0,200,0])
    assembly = {
        "grounded": ["ground"],
        "joints": [
            {
                "kind": "revolute",
                "a": "ground",
                "b": "arm",
                "label": "上跳铰链",
                "origin": [0.0, 0.0, 0.0],
                "axis": [1.0, 0.0, 0.0],
                "limits": [-25.0, 25.0],
            },
            {
                "kind": "revolute",
                "a": "arm",
                "b": "knuckle",
                "label": "转向主销",
                "origin": [0.0, 200.0, 0.0],
                "axis": [0.0, 0.0, 1.0],
                "limits": [-35.0, 35.0],
            },
        ],
        "constraints": [],
        "issues": [],
    }

    # Simultaneously drive jounce = +15 deg AND steer = +20 deg
    res = solve_multi_pose(assembly, {0: 15.0, 1: 20.0})
    assert res["pos_residual_mm"] < 1e-5
    T_arm = res["poses"]["arm"]
    T_knuckle = res["poses"]["knuckle"]

    # Arm moved purely by Rx(15°); knuckle moved by Rx(15°) * T_steer(20° around [0,200,0])
    # Point [0, 200, 0] on knuckle must stay coincident with arm's [0, 200, 0]
    p_arm = (T_arm @ np.array([0.0, 200.0, 0.0, 1.0]))[:3]
    p_knuckle = (T_knuckle @ np.array([0.0, 200.0, 0.0, 1.0]))[:3]
    assert np.allclose(p_arm, p_knuckle, atol=1e-5)
    # A point 50 mm forward of kingpin [50, 200, 0] must rotate by steering angle 20° relative to arm!
    fwd_arm = (T_arm @ np.array([50.0, 200.0, 0.0, 1.0]))[:3] - p_arm
    fwd_knuckle = (T_knuckle @ np.array([50.0, 200.0, 0.0, 1.0]))[:3] - p_knuckle
    cos_ang = np.dot(fwd_arm, fwd_knuckle) / (np.linalg.norm(fwd_arm) * np.linalg.norm(fwd_knuckle))
    assert np.degrees(np.arccos(np.clip(cos_ang, -1.0, 1.0))) == pytest.approx(20.0, abs=1e-3)

    # Now add a physically incompatible rigid loop-closing joint between ground and knuckle
    # (over-constrains the mechanism so exact closed-loop solve at 15 deg is impossible)
    overconstrained = {
        "grounded": ["ground"],
        "joints": [
            *assembly["joints"],
            {
                "kind": "rigid",
                "a": "ground",
                "b": "knuckle",
                "label": "冲突过约束锁死",
            },
        ],
        "constraints": [],
        "issues": [],
    }
    # Strict mode raises ValueError
    with pytest.raises(ValueError):
        solve_pose(overconstrained, 0, 15.0)

    # Graceful mode degrades the conflicting loop joint, explicitly reports degraded_joints, and still drives!
    degraded = solve_pose(overconstrained, 0, 15.0, graceful=True)
    assert degraded["degraded"] is True
    assert 2 in degraded["degraded_joints"]
    assert "arm" in degraded["poses"]
    assert "knuckle" in degraded["poses"]
    # Knuckle must remain attached to the driven arm (not frozen to ground)
    p_arm_deg = (degraded["poses"]["arm"] @ np.array([0.0, 200.0, 0.0, 1.0]))[:3]
    p_knk_deg = (degraded["poses"]["knuckle"] @ np.array([0.0, 200.0, 0.0, 1.0]))[:3]
    assert np.allclose(p_arm_deg, p_knk_deg, atol=1e-5)

    # Parallel rigid conflict on an actively driven non-rigid joint also degrades the rigid lock
    parallel_conflict = {
        "grounded": ["ground"],
        "joints": [
            *assembly["joints"],
            {"kind": "rigid", "a": "arm", "b": "knuckle", "label": "并行刚性冲突"},
        ],
        "constraints": [],
        "issues": [],
    }
    degraded_par = solve_multi_pose(parallel_conflict, {0: 15.0, 1: 20.0}, graceful=True)
    assert degraded_par["degraded"] is True
    assert degraded_par["degraded_joints"] == [2]

    # A welded moving link inside a valid 4-bar linkage hitting stroke lockout must release the loop revolute, not the weld
    welded_fourbar = {
        "grounded": ["ground"],
        "joints": [
            {"kind": "revolute", "a": "ground", "b": "crank", "label": "主动曲柄", "origin": [0.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0]},
            {"kind": "rigid", "a": "crank", "b": "crank_ear", "label": "曲柄焊耳"},
            {"kind": "revolute", "a": "crank_ear", "b": "coupler", "label": "连杆销", "origin": [60.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0]},
            {"kind": "revolute", "a": "coupler", "b": "rocker", "label": "摇杆销", "origin": [120.0, 40.0, 0.0], "axis": [0.0, 0.0, 1.0]},
            {"kind": "revolute", "a": "ground", "b": "rocker", "label": "摇杆支座", "origin": [100.0, 0.0, 0.0], "axis": [0.0, 0.0, 1.0]},
        ],
        "constraints": [],
        "issues": [],
    }
    # At 180 deg, crank pin is at (-60, 0), distance to rocker pivot (100, 0) is 160 > coupler (72.1) + rocker (44.7) -> lockout
    degraded_4bar = solve_pose(welded_fourbar, 0, 180.0, graceful=True, ignore_limits=True)
    assert degraded_4bar["degraded"] is True
    assert 1 not in degraded_4bar["degraded_joints"]
    assert np.allclose(degraded_4bar["poses"]["crank"], degraded_4bar["poses"]["crank_ear"], atol=1e-6)


def test_apply_exemptions_flexible_part_and_pair_reason():
    """Verify project-level flexible_parts & exempt_overlaps overlay cleanly onto check snapshots."""
    from studio.checks.review import apply_exemptions

    raw = {
        "status": "done",
        "total": 3,
        "pairs": [
            {"a": "rack", "b": "l_boot", "state": "overlap", "overlap": 1200.0, "separation_mm": [0, 4, 0]},
            {"a": "tie", "b": "l_boot", "state": "overlap", "overlap": 1300.0, "separation_mm": [12, 0, 0]},
            {"a": "shaft", "b": "bearing", "state": "overlap", "overlap": 45.0, "separation_mm": [0.1, 0, 0]},
        ],
        "expected_overlaps": [],
    }
    res = apply_exemptions(
        raw,
        flexible_parts=["l_boot"],
        exempt_overlaps=[{"a": "shaft", "b": "bearing", "kind": "press_fit", "reason": "轴承过盈压配"}],
    )
    assert res["pairs"] == []
    assert len(res["expected_overlaps"]) == 3
    by_pair = {tuple(sorted((e["a"], e["b"]))): e for e in res["expected_overlaps"]}
    assert by_pair[("l_boot", "rack")]["source"] == "user_flexible"
    assert by_pair[("l_boot", "tie")]["source"] == "user_flexible"
    assert by_pair[("bearing", "shaft")]["source"] == "user_exempt"
    assert by_pair[("bearing", "shaft")]["reason"] == "轴承过盈压配"
