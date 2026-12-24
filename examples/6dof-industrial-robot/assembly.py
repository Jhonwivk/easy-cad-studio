"""6-Axis Industrial Robot Arm — Multi-Level Modular Assembly."""

# =============================================================================
# Load Reusable Part Definitions (cached per part)
# =============================================================================
p_base = load_part("base_pedestal")
p_conn_panel = load_part("base_connector_panel")
p_j1_red = load_part("j1_reducer")
p_j1_motor = load_part("j1_motor_housing")

p_waist = load_part("j1_waist_turret")
p_waist_cover = load_part("j1_rear_cover")
p_j2_red = load_part("j2_reducer")
p_j2_motor = load_part("j2_motor_housing")
p_j2_cap = load_part("j2_bearing_cap")

p_j2_arm = load_part("j2_main_arm")
p_j2_cover = load_part("j2_arm_cover")
p_j3_red = load_part("j3_reducer")
p_j3_motor = load_part("j3_motor_housing")

p_j3_forearm = load_part("j3_forearm_housing")
p_j3_cap = load_part("j3_bearing_cap")
p_j3_top_cover = load_part("j3_top_cover")
p_j4_motor = load_part("j4_motor_housing")
p_j4_red = load_part("j4_reducer")

p_j4_tube = load_part("j4_wrist_tube")
p_j5_red = load_part("j5_reducer")
p_j5_cap = load_part("j5_bearing_cap")
p_j5_body = load_part("j5_wrist_body")
p_j6_red = load_part("j6_reducer")
p_j6_flange = load_part("j6_tool_flange")

p_grip_adapter = load_part("gripper_adapter")
p_grip_body = load_part("gripper_body")
p_grip_rail = load_part("gripper_guide_rail")
p_grip_jaw = load_part("gripper_jaw")
p_grip_pad = load_part("gripper_pad")

p_bolt_m12 = load_part("bolt_m12")
p_bolt_m8 = load_part("bolt_m8")
p_bolt_m5 = load_part("bolt_m5")

# =============================================================================
# Place All 43 Instances into Multi-Level Sub-Assemblies
# =============================================================================
# 01 固定底座组件
place(p_base, "base_pedestal", "固定底座铸件", group=["01_固定底座组件", "底座本体"])
place(p_conn_panel, "base_connector_panel", "底座航插接口板", group=["01_固定底座组件", "底座本体"])
place(p_j1_red, "j1_reducer", "J1 RV减速器壳体", group=["01_固定底座组件", "J1驱动组件"])
place(p_j1_motor, "j1_motor_housing", "J1 伺服电机壳体", group=["01_固定底座组件", "J1驱动组件"])
for i in range(1, 5):
    place(p_bolt_m12, f"base_anchor_bolt_{i}", f"底座地脚螺栓 M12 #{i}", group=["01_固定底座组件", "标准紧固件"])

# 02 J1旋转腰座组件
place(p_waist, "j1_waist_turret", "J1 旋转腰座铸件", group=["02_J1旋转腰座组件", "腰座本体"])
place(p_waist_cover, "j1_rear_cover", "J1 腰座后检修盖板", group=["02_J1旋转腰座组件", "腰座本体"])
place(p_j2_red, "j2_reducer", "J2 RV减速器壳体", group=["02_J1旋转腰座组件", "J2驱动与端盖"])
place(p_j2_motor, "j2_motor_housing", "J2 伺服电机壳体", group=["02_J1旋转腰座组件", "J2驱动与端盖"])
place(p_j2_cap, "j2_bearing_cap", "J2 侧端轴承盖", group=["02_J1旋转腰座组件", "J2驱动与端盖"])
for i in range(1, 5):
    place(p_bolt_m8, f"j1_flange_bolt_{i}", f"J1 回转法兰螺栓 M8 #{i}", group=["02_J1旋转腰座组件", "标准紧固件"])

# 03 J2大臂组件
place(p_j2_arm, "j2_main_arm", "J2 大臂铸件", group=["03_J2大臂组件", "大臂本体"])
place(p_j2_cover, "j2_arm_cover", "J2 大臂走线盖板", group=["03_J2大臂组件", "大臂本体"])
place(p_j3_red, "j3_reducer", "J3 RV减速器壳体", group=["03_J2大臂组件", "J3驱动组件"])
place(p_j3_motor, "j3_motor_housing", "J3 伺服电机壳体", group=["03_J2大臂组件", "J3驱动组件"])

# 04 J3小臂组件
place(p_j3_forearm, "j3_forearm_housing", "J3 小臂壳体", group=["04_J3小臂组件", "小臂本体"])
place(p_j3_cap, "j3_bearing_cap", "J3 端面轴承盖", group=["04_J3小臂组件", "小臂本体"])
place(p_j3_top_cover, "j3_top_cover", "J3 顶部线束盖板", group=["04_J3小臂组件", "小臂本体"])
place(p_j4_motor, "j4_motor_housing", "J4 伺服电机壳体", group=["04_J3小臂组件", "J4驱动组件"])
place(p_j4_red, "j4_reducer", "J4 谐波减速器壳体", group=["04_J3小臂组件", "J4驱动组件"])

# 05 三轴手腕组件
place(p_j4_tube, "j4_wrist_tube", "J4 手腕旋转筒体", group=["05_三轴手腕组件", "J4旋转臂筒"])
place(p_j5_red, "j5_reducer", "J5 谐波减速器壳体", group=["05_三轴手腕组件", "J5俯仰关节"])
place(p_j5_cap, "j5_bearing_cap", "J5 端面轴承盖", group=["05_三轴手腕组件", "J5俯仰关节"])
place(p_j5_body, "j5_wrist_body", "J5 俯仰手腕壳体", group=["05_三轴手腕组件", "J5俯仰关节"])
place(p_j6_red, "j6_reducer", "J6 微型谐波减速器", group=["05_三轴手腕组件", "J6末端法兰"])
place(p_j6_flange, "j6_tool_flange", "J6 ISO末端工具法兰", group=["05_三轴手腕组件", "J6末端法兰"])

# 06 末端双指平行夹爪组件
place(p_grip_adapter, "gripper_adapter", "夹爪过渡连接法兰", group=["06_末端双指平行夹爪组件", "夹爪本体与法兰"])
place(p_grip_body, "gripper_body", "平行夹爪驱动本体", group=["06_末端双指平行夹爪组件", "夹爪本体与法兰"])
place(p_grip_rail, "gripper_guide_rail", "夹爪精密直线导轨", group=["06_末端双指平行夹爪组件", "夹爪本体与法兰"])
for i in range(1, 5):
    place(p_bolt_m5, f"gripper_bolt_{i}", f"夹爪法兰螺栓 M5 #{i}", group=["06_末端双指平行夹爪组件", "标准紧固件"])
place(p_grip_jaw, "gripper_jaw_left", "左平行滑块指爪", group=["06_末端双指平行夹爪组件", "平行滑块与指爪"])
place(p_grip_jaw, "gripper_jaw_right", "右平行滑块指爪", group=["06_末端双指平行夹爪组件", "平行滑块与指爪"], mirror="XZ")
place(p_grip_pad, "gripper_pad_left", "左橡胶防滑指垫", group=["06_末端双指平行夹爪组件", "平行滑块与指爪"])
place(p_grip_pad, "gripper_pad_right", "右橡胶防滑指垫", group=["06_末端双指平行夹爪组件", "平行滑块与指爪"], mirror="XZ")

# =============================================================================
# Grounding & Mate / Kinematic Joint Definitions
# =============================================================================
ground("base_pedestal")

# 01 Base & J1 drive
mate("base_pedestal", "j1_mount", "j1_reducer", "bottom", kind="fastened", label="底座-J1减速器")
mate("j1_reducer", "motor_mount", "j1_motor_housing", "mount", kind="fastened", label="J1减速器-J1电机")
mate("base_pedestal", "rear_box", "base_connector_panel", "mount", kind="fastened", label="底座-航插接口板")
for i in range(1, 5):
    mate("base_pedestal", f"anchor_{i}", f"base_anchor_bolt_{i}", "seat", kind="fastened", label=f"底座地脚螺栓#{i}")

# 02 J1 Waist & J2 drive
mate("j1_reducer", "output", "j1_waist_turret", "j1_base", kind="revolute", limits=LIMITS_J1, label="J1_腰座回转")
mate("j1_waist_turret", "rear_cover", "j1_rear_cover", "mount", kind="fastened", label="腰座-后盖板")
for i in range(1, 5):
    mate("j1_waist_turret", f"bolt_{i}", f"j1_flange_bolt_{i}", "seat", kind="fastened", label=f"J1法兰螺栓#{i}")
mate("j1_waist_turret", "j2_red_mount", "j2_reducer", "base", kind="fastened", label="腰座-J2减速器")
mate("j1_waist_turret", "j2_motor_mount", "j2_motor_housing", "mount", kind="fastened", label="腰座-J2电机")
mate("j1_waist_turret", "j2_cap_mount", "j2_bearing_cap", "mount", kind="fastened", label="腰座-J2轴承端盖")

# 03 J2 Main Arm & J3 drive
mate("j2_reducer", "output", "j2_main_arm", "j2_mount", kind="revolute", limits=LIMITS_J2, label="J2_大臂俯仰")
mate("j2_main_arm", "cover_mount", "j2_arm_cover", "mount", kind="fastened", label="大臂-走线盖板")
mate("j2_main_arm", "j3_red_mount", "j3_reducer", "base", kind="fastened", label="大臂-J3减速器")
mate("j2_main_arm", "j3_motor_mount", "j3_motor_housing", "mount", kind="fastened", label="大臂-J3电机")

# 04 J3 Forearm & J4 drive
mate("j3_reducer", "output", "j3_forearm_housing", "j3_mount", kind="revolute", limits=LIMITS_J3, label="J3_小臂俯仰")
mate("j3_forearm_housing", "j3_cap_mount", "j3_bearing_cap", "mount", kind="fastened", label="小臂-J3轴承端盖")
mate("j3_forearm_housing", "top_cover_mount", "j3_top_cover", "mount", kind="fastened", label="小臂-顶盖板")
mate("j3_forearm_housing", "j4_motor_mount", "j4_motor_housing", "mount", kind="fastened", label="小臂-J4电机")
mate("j3_forearm_housing", "j4_red_mount", "j4_reducer", "base", kind="fastened", label="小臂-J4减速器")

# 05 3-Axis Spherical Wrist
mate("j4_reducer", "output", "j4_wrist_tube", "j4_mount", kind="revolute", limits=LIMITS_J4, label="J4_手腕自转")
mate("j4_wrist_tube", "j5_red_mount", "j5_reducer", "mount", kind="fastened", label="腕筒-J5减速器")
mate("j4_wrist_tube", "j5_cap_mount", "j5_bearing_cap", "mount", kind="fastened", label="腕筒-J5轴承端盖")
mate("j4_wrist_tube", "j5_pivot", "j5_wrist_body", "j5_mount", kind="revolute", limits=LIMITS_J5, label="J5_手腕俯仰")
mate("j5_wrist_body", "j6_red_mount", "j6_reducer", "base", kind="fastened", label="J5壳体-J6减速器")
mate("j6_reducer", "output", "j6_tool_flange", "j6_mount", kind="revolute", limits=LIMITS_J6, label="J6_末端法兰旋转")

# 06 Parallel Gripper
mate("j6_tool_flange", "tool_face", "gripper_adapter", "base", kind="fastened", label="J6法兰-夹爪过渡板")
for i in range(1, 5):
    mate("gripper_adapter", f"bolt_{i}", f"gripper_bolt_{i}", "seat", kind="fastened", label=f"夹爪法兰螺栓#{i}")
mate("gripper_adapter", "front", "gripper_body", "base", kind="fastened", label="过渡板-夹爪本体")
mate("gripper_body", "rail_seat", "gripper_guide_rail", "mount", kind="fastened", label="夹爪本体-直线导轨")
mate("gripper_guide_rail", "jaw_left", "gripper_jaw_left", "slide", kind="slider", limits=LIMITS_GRIP, label="夹爪左指平移")
mate("gripper_guide_rail", "jaw_right", "gripper_jaw_right", "slide", kind="slider", limits=LIMITS_GRIP, label="夹爪右指平移")
mate("gripper_jaw_left", "pad_mount", "gripper_pad_left", "mount", kind="fastened", label="左指爪-橡胶指垫")
mate("gripper_jaw_right", "pad_mount", "gripper_pad_right", "mount", kind="fastened", label="右指爪-橡胶指垫")
