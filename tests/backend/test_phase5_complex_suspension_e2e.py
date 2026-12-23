"""Phase 5 End-to-End Complex Mechanical Assembly Verification (55 parts, 3+ hierarchy levels,
4 joint types, multi-DOF coupled kinematics, part-level edit preserving interfaces + cache hits,
flexible exemption, intentional defect injection, and save/reopen persistence).
"""

from __future__ import annotations

from threading import Event

from studio.design import tools
from studio.geometry.project_graph import restore_modular_sources
from studio.projects import viewer


def _tree_depth(nodes: list[dict], depth: int = 1) -> int:
    best = depth
    for n in nodes:
        kids = n.get("children") or []
        if kids:
            best = max(best, _tree_depth(kids, depth + 1))
    return best


def _write_suspension_project(work):
    (work / "parts").mkdir(exist_ok=True)
    (work / "skeleton.py").write_text(
        """
# Parametric front suspension + rack-and-pinion steering + disc brake skeleton (mm)
TRACK_HALF = 260.0
ARM_LEN = 140.0
ARM_Y_PIVOT = 95.0
DISC_R = 78.0
DISC_T = 14.0
STUD_PCD = 42.0
STUD_COUNT = 5
""",
        encoding="utf-8",
    )
    (work / "parts" / "subframe.py").write_text(
        """
from build123d import Box, Pos

def build():
    # Subframe cradle: X in [-70, 70], Y in [-95, 95], Z in [0, 24]
    s = Pos(0, 0, 12) * Box(140, 190, 24)
    return define_part(
        "subframe",
        s,
        material="steel",
        connectors={
            "l_lca_pivot": Connector(origin=(0, 95, 12), z_axis=(1, 0, 0), x_axis=(0, 1, 0)),
            "r_lca_pivot": Connector(origin=(0, -95, 12), z_axis=(-1, 0, 0), x_axis=(0, -1, 0)),
            "rack_mount": Connector(origin=(-30, 0, 34), z_axis=(0, 1, 0), x_axis=(0, 0, 1)),
            "pinion_mount": Connector(origin=(-8, 22, 24), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "l_strut_top": Connector(origin=(0, 185, 190), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "r_strut_top": Connector(origin=(0, -185, 190), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "mount_fl": Connector(origin=(55, 75, 24), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "mount_fr": Connector(origin=(55, -75, 24), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "mount_rl": Connector(origin=(-55, 75, 24), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "mount_rr": Connector(origin=(-55, -75, 24), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
        },
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "lower_arm.py").write_text(
        """
from build123d import Box, Cylinder, Pos

ARM_THICKNESS = 14.0

def build():
    # Local frame: pivot flush at x=0 along +Z, arm extends along +X (outboard), +Y is world +Z
    body = Pos(ARM_LEN * 0.5, 0, 0) * Box(ARM_LEN, 22, ARM_THICKNESS)
    ball_boss = Pos(ARM_LEN - 13, 0, 0) * Cylinder(13, ARM_THICKNESS + 2)
    s = body + ball_boss
    return define_part(
        "lower_arm",
        s,
        material="aluminum",
        connectors={
            "pivot": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "ball_joint": Connector(origin=(ARM_LEN - 13, 13.0, 0), z_axis=(0, 1, 0), x_axis=(1, 0, 0)),
            "boot_seat": Connector(origin=(ARM_LEN - 30, 11.0, 0), z_axis=(0, 1, 0), x_axis=(1, 0, 0)),
        },
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "knuckle.py").write_text(
        """
from build123d import Box, Cylinder, Pos, Rot

def build():
    # Local frame: ball_joint flush at (0,0,0), kingpin vertical +Z, spindle outboard along +X at Z=42
    upright = Pos(0, 0, 42) * Box(26, 26, 84)
    spindle = Pos(22, 0, 42) * Rot(0, 90, 0) * Cylinder(12, 24)
    caliper_ear = Pos(0, -48, 42) * Box(18, 72, 20)
    s = upright + spindle + caliper_ear
    return define_part(
        "knuckle",
        s,
        material="cast_iron",
        connectors={
            "ball_pin": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "hub_axis": Connector(origin=(34, 0, 42), z_axis=(1, 0, 0), x_axis=(0, 0, 1)),
            "caliper_mount": Connector(origin=(9, -84, 42), z_axis=(1, 0, 0), x_axis=(0, 0, 1)),
            "damper_clevis": Connector(origin=(0, 0, 84), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "tie_rod_ear": Connector(origin=(-13, 12, 42), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
        },
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "hub_flange.py").write_text(
        """
import math
from build123d import Cylinder, Pos

def build():
    # Local +Z = axle outboard
    flange = Pos(0, 0, 6) * Cylinder(52, 12)
    barrel = Pos(0, 0, 16) * Cylinder(20, 10)
    s = flange + barrel
    conns = {
        "spindle_seat": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
        "disc_face": Connector(origin=(0, 0, 12), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
    }
    for i in range(STUD_COUNT):
        ang = 2.0 * math.pi * i / STUD_COUNT
        conns[f"stud_{i}"] = Connector(
            origin=(STUD_PCD * math.cos(ang), STUD_PCD * math.sin(ang), 12),
            z_axis=(0, 0, 1),
            x_axis=(1, 0, 0),
        )
    return define_part("hub_flange", s, material="steel", connectors=conns)
""",
        encoding="utf-8",
    )
    (work / "parts" / "brake_disc.py").write_text(
        """
from build123d import Cylinder, Pos

def build():
    hat = Pos(0, 0, 4) * Cylinder(50, 8) - Pos(0, 0, 4) * Cylinder(20.5, 12)
    rotor = Pos(0, 0, 7) * Cylinder(DISC_R, DISC_T) - Pos(0, 0, 7) * Cylinder(36, DISC_T + 4)
    s = hat + rotor
    return define_part(
        "brake_disc",
        s,
        material="cast_iron",
        connectors={"hat_face": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0))},
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "caliper.py").write_text(
        """
from build123d import Box, Pos

def build():
    # Mounts cleanly flush on caliper_mount at Z=0..34, clear of R=78 brake disc
    s = Pos(0, -14, 17) * Box(26, 28, 34)
    return define_part(
        "caliper",
        s,
        material="aluminum",
        color="#c62828",
        connectors={"mount": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0))},
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "strut_tube.py").write_text(
        """
from build123d import Cylinder, Pos

def build():
    s = Pos(0, 0, 48) * Cylinder(16, 96)
    return define_part(
        "strut_tube",
        s,
        material="steel",
        connectors={
            "base": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "rod_exit": Connector(origin=(0, 0, 96), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
        },
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "damper_rod.py").write_text(
        """
from build123d import Cylinder, Pos

def build():
    s = Pos(0, 0, 32) * Cylinder(9, 64)
    return define_part(
        "damper_rod",
        s,
        material="stainless_steel",
        connectors={"piston": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0))},
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "steering_rack.py").write_text(
        """
from build123d import Cylinder, Pos

def build():
    # Rack bar along local +Z, length 260 mm
    s = Cylinder(10, 260)
    return define_part(
        "steering_rack",
        s,
        material="steel",
        connectors={
            "center": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "l_end": Connector(origin=(0, 0, 130), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "r_end": Connector(origin=(0, 0, -130), z_axis=(0, 0, -1), x_axis=(1, 0, 0)),
        },
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "pinion.py").write_text(
        """
from build123d import Cylinder, Pos

def build():
    gear = Pos(0, 0, 10) * Cylinder(12, 20)
    shaft = Pos(0, 0, 42) * Cylinder(7, 44)
    s = gear + shaft
    return define_part(
        "pinion",
        s,
        material="steel",
        connectors={"base": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0))},
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "tie_rod.py").write_text(
        """
from build123d import Cylinder, Pos

def build():
    s = Pos(0, 0, 42) * Cylinder(6, 84)
    return define_part(
        "tie_rod",
        s,
        material="steel",
        connectors={"inner": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0))},
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "lug_bolt.py").write_text(
        """
from build123d import Cylinder, Pos

def build():
    # Head + flange sitting flush at Z=0..18
    s = Pos(0, 0, 9) * Cylinder(6, 18) + Pos(0, 0, 16) * Cylinder(8.5, 4)
    return define_part(
        "lug_bolt",
        s,
        material="stainless_steel",
        connectors={"seat": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0))},
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "washer.py").write_text(
        """
from build123d import Cylinder, Pos

def build():
    s = Pos(0, 0, 1.5) * Cylinder(10, 3) - Pos(0, 0, 1.5) * Cylinder(6.2, 5)
    return define_part(
        "washer",
        s,
        material="steel",
        connectors={
            "bottom": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
            "top": Connector(origin=(0, 0, 3), z_axis=(0, 0, 1), x_axis=(1, 0, 0)),
        },
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "dust_boot.py").write_text(
        """
from build123d import Cylinder, Pos

def build():
    # Flexible rubber bellows intentionally snug/interfering with arm & knuckle
    s = Pos(0, 0, 4) * Cylinder(14, 16)
    return define_part(
        "dust_boot",
        s,
        material="rubber",
        role="flexible",
        connectors={"base": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0))},
    )
""",
        encoding="utf-8",
    )
    (work / "parts" / "subframe_bolt.py").write_text(
        """
from build123d import Cylinder, Pos

def build():
    s = Pos(0, 0, 7) * Cylinder(7, 14) + Pos(0, 0, 14) * Cylinder(11, 5)
    return define_part(
        "subframe_bolt",
        s,
        material="steel",
        connectors={"seat": Connector(origin=(0, 0, 0), z_axis=(0, 0, 1), x_axis=(1, 0, 0))},
    )
""",
        encoding="utf-8",
    )

    # Assembly with 55 part instances across 3 hierarchy levels and 4 joint types + rack_pinion coupling!
    # Count:
    # 1 subframe + 4 subframe_bolts + 4 subframe_washers = 9
    # 1 steering_rack + 1 pinion + 2 tie_rods + 2 rack_boots = 6 (running total: 15)
    # Per side (Left & Right, x2):
    #   1 lower_arm + 1 dust_boot + 1 knuckle + 1 hub_flange + 1 brake_disc + 1 caliper
    #   + 1 strut_tube + 1 damper_rod + 5 washers + 5 lug_bolts = 18 parts/side * 2 = 36
    #   + 2 tie_rod end nuts (washer + bolt) per side = 4 -> total 15 + 36 + 4 = 55 parts!
    (work / "assembly.py").write_text(
        """
subframe = load_part("subframe")
lower_arm = load_part("lower_arm")
knuckle = load_part("knuckle")
hub_flange = load_part("hub_flange")
brake_disc = load_part("brake_disc")
caliper = load_part("caliper")
strut_tube = load_part("strut_tube")
damper_rod = load_part("damper_rod")
steering_rack = load_part("steering_rack")
pinion = load_part("pinion")
tie_rod = load_part("tie_rod")
lug_bolt = load_part("lug_bolt")
washer = load_part("washer")
dust_boot = load_part("dust_boot")
subframe_bolt = load_part("subframe_bolt")

# Level 1 -> Level 2 -> Level 3 hierarchy: ["底盘前桥", "副车架总成", "紧固件"] etc.
place(subframe, "subframe", "前副车架", group=["底盘前桥", "副车架总成"])
ground("subframe")

for tag in ("fl", "fr", "rl", "rr"):
    w_key = f"sf_washer_{tag}"
    b_key = f"sf_bolt_{tag}"
    place(washer, w_key, f"副车架垫圈 {tag.upper()}", group=["底盘前桥", "副车架总成", "紧固件"])
    place(subframe_bolt, b_key, f"副车架螺栓 {tag.upper()}", group=["底盘前桥", "副车架总成", "紧固件"])
    mate("subframe", f"mount_{tag}", w_key, "bottom", kind="fastened")
    mate(w_key, "top", b_key, "seat", kind="fastened")

# Steering subassembly (rack slider + pinion revolute + rack_pinion coupling + tie rods + boots)
place(steering_rack, "steering_rack", "转向齿条", group=["底盘前桥", "转向系统"])
place(pinion, "pinion", "转向小齿轮", group=["底盘前桥", "转向系统"])
j_rack = mate("subframe", "rack_mount", "steering_rack", "center", kind="slider", limits=(-45.0, 45.0), label="齿条横移")
j_pinion = mate("subframe", "pinion_mount", "pinion", "base", kind="revolute", limits=(-180.0, 180.0), label="转向小齿轮")
couple(kind="rack_pinion", joint_a=j_pinion, joint_b=j_rack, radius_mm=14.32, label="齿轮齿条传动")

for side, end_conn, cn in (("l", "l_end", "左"), ("r", "r_end", "右")):
    tr_key = f"{side}_tie_rod"
    rb_key = f"{side}_rack_boot"
    tw_key = f"{side}_tie_washer"
    tb_key = f"{side}_tie_nut"
    place(tie_rod, tr_key, f"{cn}转向拉杆", group=["底盘前桥", "转向系统", f"{cn}侧拉杆"])
    place(dust_boot, rb_key, f"{cn}齿条防尘套", group=["底盘前桥", "转向系统", f"{cn}侧拉杆"])
    place(washer, tw_key, f"{cn}拉杆锁紧垫圈", group=["底盘前桥", "转向系统", f"{cn}侧拉杆"])
    place(subframe_bolt, tb_key, f"{cn}拉杆端锁紧螺母", group=["底盘前桥", "转向系统", f"{cn}侧拉杆"])
    mate("steering_rack", end_conn, tr_key, "inner", kind="fastened")
    mate("steering_rack", end_conn, rb_key, "base", kind="fastened")
    mate(tr_key, "inner", tw_key, "bottom", kind="fastened", offset=84.0)
    mate(tw_key, "top", tb_key, "seat", kind="fastened")

# Left & Right Suspension Corners (mirrored cleanly without manual 3D trig!)
for side, pivot_conn, mirror_plane, cn in (
    ("l", "l_lca_pivot", None, "左"),
    ("r", "r_lca_pivot", "XZ", "右"),
):
    arm_k = f"{side}_lca"
    boot_k = f"{side}_ball_boot"
    knk_k = f"{side}_knuckle"
    hub_k = f"{side}_hub"
    disc_k = f"{side}_disc"
    cal_k = f"{side}_caliper"
    str_k = f"{side}_strut"
    rod_k = f"{side}_damper_rod"

    place(lower_arm, arm_k, f"{cn}下控制臂", group=["底盘前桥", f"{cn}悬架角模块", "连杆机构"])
    place(dust_boot, boot_k, f"{cn}球销防尘套", group=["底盘前桥", f"{cn}悬架角模块", "连杆机构"])
    place(knuckle, knk_k, f"{cn}转向节", group=["底盘前桥", f"{cn}悬架角模块", "转向节与减振"], mirror=mirror_plane)
    place(strut_tube, str_k, f"{cn}减振器筒", group=["底盘前桥", f"{cn}悬架角模块", "转向节与减振"])
    place(damper_rod, rod_k, f"{cn}减振活塞杆", group=["底盘前桥", f"{cn}悬架角模块", "转向节与减振"])
    place(hub_flange, hub_k, f"{cn}轮毂法兰", group=["底盘前桥", f"{cn}悬架角模块", "轮毂制动"])
    place(brake_disc, disc_k, f"{cn}制动盘", group=["底盘前桥", f"{cn}悬架角模块", "轮毂制动"])
    place(caliper, cal_k, f"{cn}制动卡钳", group=["底盘前桥", f"{cn}悬架角模块", "轮毂制动"], mirror=mirror_plane)

    mate("subframe", pivot_conn, arm_k, "pivot", kind="revolute", limits=(-18.0, 18.0), label=f"{cn}悬架上跳")
    mate(arm_k, "boot_seat", boot_k, "base", kind="fastened")
    mate(arm_k, "ball_joint", knk_k, "ball_pin", kind="revolute", limits=(-32.0, 32.0), label=f"{cn}转向主销")
    mate(knk_k, "damper_clevis", str_k, "base", kind="fastened")
    mate(str_k, "rod_exit", rod_k, "piston", kind="cylindrical", limits=(-30.0, 30.0), label=f"{cn}减振伸缩")
    mate(knk_k, "hub_axis", hub_k, "spindle_seat", kind="revolute", label=f"{cn}轮毂旋转")
    mate(hub_k, "disc_face", disc_k, "hat_face", kind="fastened")
    mate(knk_k, "caliper_mount", cal_k, "mount", kind="fastened")

    # 5 wheel stud washers + 5 lug bolts per side (10 moving fasteners per side = 20 total)
    for i in range(STUD_COUNT):
        wk = f"{side}_stud_washer_{i}"
        bk = f"{side}_lug_bolt_{i}"
        place(washer, wk, f"{cn}轮毂垫圈 #{i+1}", group=["底盘前桥", f"{cn}悬架角模块", "轮毂制动"])
        place(lug_bolt, bk, f"{cn}轮毂螺栓 #{i+1}", group=["底盘前桥", f"{cn}悬架角模块", "轮毂制动"])
        mate(hub_k, f"stud_{i}", wk, "bottom", kind="fastened", offset=14.0)
        mate(wk, "top", bk, "seat", kind="fastened")
""",
        encoding="utf-8",
    )


def test_complex_55_part_suspension_full_lifecycle(tmp_path):
    """End-to-end verification of Scenarios A, B, C, and D on a 55-part 3-level front suspension."""
    root = tmp_path / "data"
    work = tmp_path / "work"
    root.mkdir()
    work.mkdir()
    _write_suspension_project(work)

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
        # --- Scenario A: Build 55-part 3-level multi-joint-type complex assembly ---
        b1 = session.build()
        rev1 = b1["revision"]
        assert len(b1["parts"]) == 55
        assert b1["exchange"]["valid"] is True
        assert b1["exchange"]["read"] == b1["exchange"]["expected"]

        report1 = session._load_report(rev1)
        depth = _tree_depth(report1["roots"])
        assert depth >= 3

        joints = b1["assembly"]["joints"]
        joint_kinds = {j["kind"] for j in joints}
        assert {"rigid", "revolute", "slider", "cylindrical"} <= joint_kinds
        assert len(b1["assembly"].get("couplings") or []) == 1

        # Verify 4-layer static check: zero floating parts, flexible boots exempt, all mates closed
        chk1 = session.check()
        assert chk1["status"] == "done"
        assert chk1["floating_parts"] == []
        unclosed = [m for m in chk1["mate_closure"] if not m["closed"]]
        assert unclosed == [], f"Unexpected unclosed mates: {unclosed}"
        # Flexible dust boots may overlap structurally without triggering hard rigid overlaps
        assert chk1["overlap_count"] == 0, f"Unexpected rigid overlaps: {chk1['overlaps']}"

        # Verify multi-DOF coupled motion (left jounce +12 deg AND left steering +18 deg simultaneously!)
        l_jounce_idx = next(i for i, j in enumerate(joints) if j.get("label") == "左悬架上跳")
        l_steer_idx = next(i for i, j in enumerate(joints) if j.get("label") == "左转向主销")
        coupled = session.drive(drivers={l_jounce_idx: 12.0, l_steer_idx: 18.0})
        moved_keys = {m["key"] for m in coupled["moved_parts"]}
        assert {"l_lca", "l_knuckle", "l_hub", "l_disc", "l_caliper", "l_lug_bolt_0"} <= moved_keys
        assert "subframe" not in moved_keys
        assert "r_lca" not in moved_keys
        assert len(moved_keys) >= 18

        # Also drive rack-and-pinion steering + right suspension -> total moving parts across assembly >= 35
        pinion_idx = next(i for i, j in enumerate(joints) if j.get("label") == "转向小齿轮")
        r_jounce_idx = next(i for i, j in enumerate(joints) if j.get("label") == "右悬架上跳")
        all_moving = set(moved_keys)
        all_moving.update(m["key"] for m in session.drive(joint=pinion_idx, value=60.0)["moved_parts"])
        all_moving.update(m["key"] for m in session.drive(joint=r_jounce_idx, value=10.0)["moved_parts"])
        assert len(all_moving) >= 40

        # --- Scenario B: Part-level local edit preserving assembly interfaces & cache hits ---
        impact = session.contacts(part="l_lca")
        assert "r_lca" in impact["shared_part_def_siblings"]
        assert any(j["a"] == "subframe" or j["b"] == "subframe" for j in impact["declared_joints"])

        # Modify ONLY lower_arm thickness from 14 -> 18 mm while preserving Connector interfaces
        session.base_revision = rev1
        arm_file = work / "parts" / "lower_arm.py"
        arm_file.write_text(arm_file.read_text(encoding="utf-8").replace("ARM_THICKNESS = 14.0", "ARM_THICKNESS = 18.0"), encoding="utf-8")

        b2 = session.build()
        rev2 = b2["revision"]
        # 14 of 15 part definitions must hit .part_cache; only lower_arm recomputed!
        assert b2["cache_stats"]["hits"] == 14
        assert b2["cache_stats"]["misses"] == 1

        chk2 = session.check()
        assert chk2["overlap_count"] == 0
        assert chk2["floating_parts"] == []
        assert [m for m in chk2["mate_closure"] if not m["closed"]] == []
        diff = chk2["part_diff"]
        assert set(diff["changed"]) == {"l_lca", "r_lca"}
        assert diff["added"] == [] and diff["removed"] == []

        # --- Scenario C: External STEP round-trip preserves shared part_def grouping ---
        step_out = root / rev2 / "geometry" / "model.step"
        assert step_out.is_file()
        reimported = viewer.read_step(step_out, f"reimport-{rev2[:12]}")
        assert len(reimported["parts"]) == 55
        # Repeated lug bolts & washers must be recognized as shared definitions (instance_count >= 10)
        max_inst = max(int(p.get("instance_count") or 1) for p in reimported["parts"])
        assert max_inst >= 10

        # --- Persistence check: restore modular sources from saved revision into fresh workdir ---
        reopened = tmp_path / "reopened_work"
        reopened.mkdir()
        assert restore_modular_sources(root / rev2, reopened) is True
        assert (reopened / "assembly.py").is_file()
        assert (reopened / "skeleton.py").is_file()
        assert "ARM_THICKNESS = 18.0" in (reopened / "parts" / "lower_arm.py").read_text(encoding="utf-8")

        # --- Scenario D: Intentional defect injection (rigid clash + floating bolt) ---
        asm_file = work / "assembly.py"
        asm_file.write_text(
            asm_file.read_text(encoding="utf-8")
            + """
# Inject intentional clash block inside subframe + floating bolt 80mm above
from build123d import Box as _Box, Pos as _Pos
show("bad_clash", _Pos(0, 0, 12) * _Box(20, 20, 20), "刻意干涉块", material="steel")
show("bad_float", _Pos(0, 0, 220) * _Box(10, 10, 10), "刻意悬空件", material="steel")
""",
            encoding="utf-8",
        )
        session.build()
        chk3 = session.check()
        assert any({o["a"], o["b"]} == {"subframe", "bad_clash"} and o["separation_mm"] for o in chk3["overlaps"])
        assert any(f["key"] == "bad_float" for f in chk3["floating_parts"])
    finally:
        session.close()
