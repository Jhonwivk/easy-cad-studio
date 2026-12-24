"""
12-Station Phase-Synchronized Crank-Slider Reciprocating Mechanical System
Main modular assembly script (Stage 1: Base + Frame + Station 01 verification).
"""

import skeleton as sk

# Full 12-station assembly
ACTIVE_STATIONS = sk.N_STATIONS

# Load shared parametric PartDefs (cached per slug in .part_cache)
p_base = load_part("base_plate")
p_frame = load_part("support_frame")
p_housing = load_part("bearing_housing")
p_bearing = load_part("bearing_6002")
p_shaft = load_part("crank_shaft")
p_crank = load_part("crank_disc")
p_ecc_pin = load_part("eccentric_pin")
p_conrod = load_part("conrod")
p_bushing = load_part("rod_bushing")
p_slider = load_part("slider")
p_slider_pin = load_part("slider_pin")
p_rail = load_part("guide_rail")
p_circlip = load_part("circlip_10")
p_bolt_m6 = load_part("bolt_m6")
p_bolt_m10 = load_part("bolt_m10")

# =============================================================================
# 1. Grounded Structure: Base Plate & Support Frame + Base Bolts
# =============================================================================
place(p_base, "base_plate", "整体底座", group=["基础结构"])
ground("base_plate")

place(p_frame, "support_frame", "固定支撑机架", group=["基础结构"])
mate("base_plate", "frame_mount", "support_frame", "base_seat", kind="fastened", label="底座-机架固定")

for b_idx in range(1, len(sk.BASE_BOLT_POSITIONS) + 1):
    b_key = f"base_bolt_{b_idx:02d}"
    place(p_bolt_m10, b_key, f"底座紧固螺钉M10-{b_idx:02d}", group=["基础结构", "底座紧固件"])
    mate("support_frame", f"base_bolt_{b_idx}", b_key, "seat", kind="fastened", label=f"底座螺钉{b_idx:02d}")


# =============================================================================
# 2. Station Sub-Assemblies (Crank-Slider Mechanism + Bearings + Rails + Fasteners)
# =============================================================================
crank_joint_indices: list[int] = []

for i in range(ACTIVE_STATIONS):
    st = f"s{i + 1:02d}"
    grp = [f"工位_{i + 1:02d}"]
    phi0 = sk.station_phase_deg(i, master_theta_deg=0.0)
    kin = sk.crank_slider_kinematics(phi0)

    # --- Fixed Support Sub-Group: Bearing Housing, Bearings, Guide Rails, Bolts ---
    k_housing = f"{st}_bearing_housing"
    place(p_housing, k_housing, f"工位{i+1:02d}_轴承支座", group=grp + ["支撑与导向"])
    mate(
        "support_frame", f"{st}_housing_mount",
        k_housing, "frame_mount",
        kind="fastened",
        label=f"{st}_轴承支座-机架",
    )

    # Upper & lower deep-groove ball bearings seated in housing (fixed group, no redundant DOF)
    k_brg_up = f"{st}_bearing_upper"
    k_brg_low = f"{st}_bearing_lower"
    place(p_bearing, k_brg_up, f"工位{i+1:02d}_上轴承", group=grp + ["支撑与导向"])
    place(p_bearing, k_brg_low, f"工位{i+1:02d}_下轴承", group=grp + ["支撑与导向"])
    mate(k_housing, "bearing_upper_seat", k_brg_up, "seat", kind="fastened", label=f"{st}_上轴承-支座")
    mate(k_housing, "bearing_lower_seat", k_brg_low, "seat", kind="fastened", label=f"{st}_下轴承-支座")

    # Bearing housing M6 mounting bolts
    for side, side_cn in [("l", "左"), ("r", "右")]:
        kb = f"{st}_housing_bolt_{side}"
        place(p_bolt_m6, kb, f"工位{i+1:02d}_支座螺钉{side_cn}", group=grp + ["紧固件"])
        mate("support_frame", f"{st}_housing_bolt_{side}", kb, "seat", kind="fastened", label=f"{st}_支座螺钉{side_cn}")

    # Left (+Y) & Right (-Y, mirrored XZ) Linear Guide Rails fastened to frame
    k_rail_l = f"{st}_guide_rail_l"
    k_rail_r = f"{st}_guide_rail_r"
    place(p_rail, k_rail_l, f"工位{i+1:02d}_左导轨", group=grp + ["支撑与导向"])
    place(p_rail, k_rail_r, f"工位{i+1:02d}_右导轨", group=grp + ["支撑与导向"], mirror="XZ")
    mate("support_frame", f"{st}_rail_l_mount", k_rail_l, "frame_mount", kind="fastened", label=f"{st}_左导轨-机架")
    mate("support_frame", f"{st}_rail_r_mount", k_rail_r, "frame_mount", kind="fastened", label=f"{st}_右导轨-机架")

    # Guide rail M6 mounting bolts (2 per rail)
    for side, side_cn in [("l", "左"), ("r", "右")]:
        for b_idx in (1, 2):
            kb = f"{st}_rail_{side}_bolt_{b_idx}"
            place(p_bolt_m6, kb, f"工位{i+1:02d}_{side_cn}导轨螺钉{b_idx}", group=grp + ["紧固件"])
            mate("support_frame", f"{st}_rail_{side}_bolt_{b_idx}", kb, "seat", kind="fastened", label=f"{st}_{side_cn}导轨螺钉{b_idx}")

    # --- Moving Group 1: Crank Shaft + Crank Disc + Eccentric Pin + Circlip ---
    k_shaft = f"{st}_crank_shaft"
    k_crank = f"{st}_crank_disc"
    k_ecc_pin = f"{st}_eccentric_pin"
    k_cc_ecc = f"{st}_circlip_ecc"

    place(p_shaft, k_shaft, f"工位{i+1:02d}_曲柄短轴", group=grp + ["曲柄组件"])
    # Revolute joint between grounded upper bearing (rigidly fastened to housing/frame) & crank shaft
    # Using bearing_upper ensures real B-Rep clearance = 0.02 mm (closed=True)
    j_crank = mate(
        k_brg_up, "seat",
        k_shaft, "axis",
        kind="revolute",
        offset=(0.0, 0.0, -sk.Z_BEARING_UP_BOT),  # +10.0 mm from bearing seat (-10) to station Z=0
        rotate_deg=phi0,
        limits=(0.0, 360.0),
        label=f"{st}_机架轴承-曲柄轴转动副",
    )
    crank_joint_indices.append(j_crank)

    place(p_crank, k_crank, f"工位{i+1:02d}_曲柄盘", group=grp + ["曲柄组件"])
    mate(k_shaft, "crank_mount", k_crank, "shaft_bore", kind="fastened", label=f"{st}_曲柄盘-曲柄轴")

    place(p_ecc_pin, k_ecc_pin, f"工位{i+1:02d}_偏心销", group=grp + ["曲柄组件"])
    mate(k_crank, "pin_mount", k_ecc_pin, "crank_seat", kind="fastened", label=f"{st}_偏心销-曲柄盘")

    place(p_circlip, k_cc_ecc, f"工位{i+1:02d}_偏心销挡圈", group=grp + ["曲柄组件"])
    mate(k_ecc_pin, "circlip_groove", k_cc_ecc, "center", kind="fastened", label=f"{st}_偏心销挡圈")

    # --- Moving Group 2: Connecting Rod + 2 Bronze Bushings ---
    k_conrod = f"{st}_conrod"
    k_bsh_crank = f"{st}_bushing_crank"
    k_bsh_slider = f"{st}_bushing_slider"

    # Revolute joint directly on physical sliding pair: eccentric_pin <-> crank-end bushing (gap 0.05 mm)
    place(p_bushing, k_bsh_crank, f"工位{i+1:02d}_连杆曲柄端衬套", group=grp + ["连杆组件"])
    mate(
        k_ecc_pin, "rod_pivot",
        k_bsh_crank, "center",
        kind="revolute",
        rotate_deg=kin["rod_rel_crank_deg"],
        label=f"{st}_偏心销-连杆转动副",
    )

    place(p_conrod, k_conrod, f"工位{i+1:02d}_连杆", group=grp + ["连杆组件"])
    mate(k_bsh_crank, "center", k_conrod, "crank_eye", kind="fastened", label=f"{st}_连杆-曲柄端衬套")

    place(p_bushing, k_bsh_slider, f"工位{i+1:02d}_连杆滑块端衬套", group=grp + ["连杆组件"])
    mate(k_conrod, "slider_eye", k_bsh_slider, "center", kind="fastened", label=f"{st}_连杆-滑块端衬套")

    # --- Moving Group 3: Slider Pin + Slider + Circlip (Closed via Slider Joint to Guide Rail) ---
    k_sl_pin = f"{st}_slider_pin"
    k_slider = f"{st}_slider"
    k_cc_sl = f"{st}_circlip_slider"

    # Revolute joint directly on physical sliding pair: slider-end bushing <-> slider_pin (gap 0.05 mm)
    place(p_slider_pin, k_sl_pin, f"工位{i+1:02d}_滑块连接销", group=grp + ["滑块组件"])
    mate(
        k_bsh_slider, "center",
        k_sl_pin, "rod_pivot",
        kind="revolute",
        rotate_deg=kin["slider_rel_rod_deg"],
        label=f"{st}_连杆-滑块销转动副",
    )

    place(p_slider, k_slider, f"工位{i+1:02d}_滑块", group=grp + ["滑块组件"])
    mate(k_sl_pin, "slider_seat", k_slider, "pin_bore", kind="fastened", label=f"{st}_滑块-滑块销")

    place(p_circlip, k_cc_sl, f"工位{i+1:02d}_滑块销挡圈", group=grp + ["滑块组件"])
    mate(k_sl_pin, "circlip_groove", k_cc_sl, "center", kind="fastened", label=f"{st}_滑块销挡圈")

    # Closing Prismatic (Slider) Joint between Guide Rail and Slider along +X
    # Passive joint: stroke [75, 125] mm is kinematically enforced by r=25, L=100 (no boundary clipping at dead centers)
    x_offset = kin["x_slider"] - sk.RAIL_X_CENTER
    mate(
        k_rail_l, "slider_way",
        k_slider, "rail_guide",
        kind="slider",
        offset=(0.0, 0.0, x_offset),
        label=f"{st}_滑块-导轨移动副",
    )

# Phase synchronization couplings (when > 1 station)
for i in range(1, ACTIVE_STATIONS):
    couple(
        kind="phase",
        joint_a=crank_joint_indices[0],
        joint_b=crank_joint_indices[i],
        ratio=1.0,
        phase_deg=0.0,  # Relative to each station's assembled initial phase (30*i deg)
        label=f"主驱动-工位{i+1:02d}相位同步(+{int(i * sk.PHASE_STEP_DEG)}°)",
    )

# =============================================================================
# 3. Declarative Automated Verification Checks (CHECKS)
# =============================================================================
CHECKS = [
    {"keys": ["s01_crank_disc"], "axis": "X", "mm": 80.0, "tolerance": 0.1},
    {"keys": ["s01_crank_disc"], "axis": "Z", "mm": 8.0, "tolerance": 0.1},
    {"keys": ["s01_slider"], "axis": "X", "mm": 24.0, "tolerance": 0.1},
    {"keys": ["s01_slider"], "axis": "Y", "mm": 24.0, "tolerance": 0.1},
    {"keys": ["s01_slider"], "axis": "Z", "mm": 12.0, "tolerance": 0.1},
    {"keys": ["s01_guide_rail_l"], "axis": "X", "mm": 110.0, "tolerance": 0.1},
]
for i in range(ACTIVE_STATIONS):
    st = f"s{i + 1:02d}"
    CHECKS.extend([
        {"keys": [f"{st}_slider", f"{st}_guide_rail_l"], "mm": 0.45},
        {"keys": [f"{st}_slider", f"{st}_guide_rail_r"], "mm": 0.45},
        {"keys": [f"{st}_conrod", f"{st}_crank_disc"], "mm": 1.9},
        {"keys": [f"{st}_conrod", f"{st}_slider"], "mm": 1.9},
        {"keys": [f"{st}_conrod", "support_frame"], "mm": 5.0},
    ])
