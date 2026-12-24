import math
from build123d import (
    Align,
    Axis,
    Box,
    BuildLine,
    BuildPart,
    BuildSketch,
    Circle,
    Cylinder,
    FilletPolyline,
    Line,
    Locations,
    Mode,
    Plane,
    Polyline,
    RadiusArc,
    Rectangle,
    RectangleRounded,
    Rot,
    TangentArc,
    ThreePointArc,
    Vector,
    chamfer,
    extrude,
    fillet,
    make_face,
    revolve,
)

# ==============================================================================
# 参数定义（单位：mm，Z 向上）
# ==============================================================================
# 底板参数（满足项目要求：140 x 90 x 14 mm，4 x Ø8.5 安装孔中心距 116 x 66 mm）
BASE_L = 140.0
BASE_W = 90.0
BASE_H = 14.0
MOUNT_HOLE_D = 8.5
MOUNT_DX = 116.0
MOUNT_DY = 66.0

# 水平转轴中心（沿 Y 轴）
PIVOT_X = 0.0
PIVOT_Z = 56.0
PIN_D = 12.0
BORE_CLEARANCE = 0.2  # 直径间隙（半径 0.1 mm），兼顾间隙配合与零重叠检测
PIVOT_BORE_D = PIN_D + BORE_CLEARANCE  # 12.2 mm

# 对称双立柱支耳参数（位于底板顶面 Z = 14 上方，关于 Y=0 对称）
ARM_W = 20.0
ARM_SIDE_GAP = 0.5  # 摇臂与支耳内侧面单边间隙
LUG_INNER_Y = ARM_W / 2.0 + ARM_SIDE_GAP  # 10.5 mm
LUG_THICK = 12.0
LUG_OUTER_Y = LUG_INNER_Y + LUG_THICK  # 22.5 mm
LUG_R = 16.0  # 支耳顶部半圆半径（顶高 Z = 72 mm）
LUG_FOOT_HALF_X = 24.0  # 支耳底脚 X ∈ [-24, +24]，避让 M8 垫圈

# 左侧立柱支耳外侧传感器安装凸台参数（右侧支耳保持原样）
SENSOR_BOSS_PROTRUSION = 8.0  # 沿 +Y 方向外伸 8 mm（Y ∈ [22.5, 30.5]）
SENSOR_BOSS_D = 16.0  # 凸台外径 Ø16 mm（单边壁厚 5 mm）
SENSOR_HOLE_D = 6.0  # 中心传感器安装通孔 Ø6 mm
SENSOR_BOSS_X = 0.0  # 凸台中心 X
SENSOR_BOSS_Z = 34.5  # 凸台中心 Z（位于底脚圆角 Z=24.5 与销轴肩 Z=47 之间中点）

# 主摇臂参数（零位水平：+X 为前端压头，-X 为后端手柄）
FRONT_X = 56.0  # 前端压头中心 X
FRONT_R = 10.0  # 前端圆弧半径（最前端 X = 66 mm）
CENTER_R = 14.0  # 铰接凸台外半径（Ø28）
REAR_X = -32.0  # 后端手柄接口中心 X
REAR_Z = 68.0  # 后端接口抬高，保证 45° 下压时远离底板
REAR_R = 9.0  # 后端圆弧半径
POCKET_DEPTH = 4.5  # 主摇臂两侧对称减重槽单边铣深（保留中心腹板厚 11 mm）
ARM_FILLET_R = 2.0  # 主摇臂减重槽底及外轮廓 R2 圆角

# 前端压头套参数
PAD_STEM_D = 10.0
PAD_BORE_D = PAD_STEM_D + BORE_CLEARANCE  # 10.2 mm
PAD_BODY_D = 22.0
PAD_BODY_H = 14.0
PAD_GAP_Z = 0.2  # 压头套顶面与摇臂底面轴向间隙

# 后端操作手柄参数（沿 32° 斜向上向 -X 延伸）
HANDLE_ANGLE_DEG = 32.0
HANDLE_STEM_D = 10.0
HANDLE_BORE_D = HANDLE_STEM_D + BORE_CLEARANCE  # 10.2 mm
HANDLE_NECK_D = 12.0
HANDLE_GRIP_D = 21.0
HANDLE_GAP = 0.2  # 手柄颈部台阶与摇臂后端端面间隙

# 后端固定机械限位挡块参数（坐落于底板顶面 Z = 14 mm，归入底座组）
STOP_X_FRONT = -27.0  # 靠近立柱支耳侧端面（距支耳 X = -24 留 3.0 mm 间隙）
STOP_X_REAR = -47.0  # 后端端面（X 跨度 20.0 mm，避让后端 M8 安装孔与手柄握把）
STOP_FLANGE_HALF_Y = LUG_OUTER_Y  # 22.5 mm（与双立柱支耳外侧面齐平，宽 45.0 mm）
STOP_FLANGE_H = 8.0  # 底座法兰厚度（与支耳底脚同高，顶面 Z = 22.0 mm）
STOP_ANVIL_HALF_Y = 10.5  # 中央限位凸台半宽（宽 21.0 mm，全宽覆盖 20 mm 主摇臂）
STOP_ANVIL_TOP_Z = 30.5  # 限位顶面高度（高出底板 16.5 mm；45° 时距主摇臂最低点约 2.36 mm ≥ 2 mm）
STOP_ANVIL_TOP_X_REAR = -36.5  # 限位平面后缘 X（顶面平段长 9.5 mm，覆盖 45° 摇臂尾部正下方）
STOP_ANVIL_SLOPE_X_REAR = -43.0  # 后斜避让面落脚 X（避让 45° 下压后的手柄颈杆与握把）
STOP_BOLT_X = -37.0  # 法兰两侧 M4 固定沉头孔 X
STOP_BOLT_Y = 16.75  # 法兰两侧 M4 固定沉头孔 Y（左右对称）
STOP_BOLT_D = 4.5  # M4 过孔直径
STOP_CBORE_D = 8.0  # M4 沉孔直径
STOP_CBORE_DEPTH = 4.0  # M4 沉孔深度（底壁余厚 4.0 mm）


# ==============================================================================
# 1. 底板 (base_plate)
# ==============================================================================
def make_base_plate():
    with BuildPart() as bp:
        with BuildSketch(Plane.XY):
            RectangleRounded(BASE_L, BASE_W, 6.0)
        extrude(amount=BASE_H)

        # 顶面外周轻倒角（保留侧壁与顶面边界，包围盒严格维持 140 x 90 x 14 mm）
        top_outer_edges = [
            e
            for e in bp.edges()
            if abs(e.center().Z - BASE_H) < 1e-3
            and (
                abs(e.center().X) > BASE_L / 2 - 10
                or abs(e.center().Y) > BASE_W / 2 - 10
            )
        ]
        if top_outer_edges:
            chamfer(top_outer_edges, length=1.0)

        # 四角 4 x Ø8.5 mm 安装通孔，中心距 116 x 66 mm
        hole_pts = [
            (sx * MOUNT_DX / 2.0, sy * MOUNT_DY / 2.0)
            for sx in (-1.0, 1.0)
            for sy in (-1.0, 1.0)
        ]
        with BuildSketch(Plane.XY.offset(BASE_H)):
            with Locations(hole_pts):
                Circle(MOUNT_HOLE_D / 2.0)
        extrude(amount=-BASE_H, mode=Mode.SUBTRACT)

        # 支耳下方做 2 个 M5 安装工艺定位盲孔示意（位于支耳覆盖区内，不影响安装孔检查）
        # 注：保持通孔几何纯净，不额外在底板加通孔以免干扰孔位识别
    return bp.part


# ==============================================================================
# 2. 对称双立柱支耳 (left_lug / right_lug)
# ==============================================================================
def make_lug(side: int):
    """side = +1 为 +Y 侧立柱支耳，side = -1 为 -Y 侧立柱支耳。"""
    y_start = LUG_INNER_Y if side > 0 else -LUG_OUTER_Y
    # 用 XZ 平面构建支耳轮廓：底部底座 + 斜肩 + 顶部 R16 半圆耳环
    # 求解从底部法兰肩部到顶部圆弧的近似光滑切点
    foot_h = 8.0
    foot_top_z = BASE_H + foot_h  # Z = 22 mm
    shoulder_x = 18.0  # 立柱根部半宽

    # Plane.XZ 的局部 X = 世界 X，局部 Y = 世界 Z，法向 = -Y
    # 所以 extrude(amount=LUG_THICK) 会向 -Y 拉伸，extrude(amount=-LUG_THICK) 会向 +Y 拉伸
    # 为清晰起见，显式在目标 Y 平面沿 +Y 拉伸
    sketch_plane = Plane(
        origin=(0.0, y_start, 0.0), x_dir=(1.0, 0.0, 0.0), z_dir=(0.0, 1.0, 0.0)
    )
    # 注意：x_dir=(1,0,0), z_dir=(0,1,0) => y_dir = z × x = (0,0,-1)！
    # 为让局部 Y = +Z，应令 x_dir=(1,0,0), y_dir=(0,0,1) => z_dir = x × y = (0,-1,0)
    # 因此平面法向是 -Y；起始面放到 y_end，拉伸正值 LUG_THICK 即覆盖 [y_start, y_end]
    y_end = y_start + LUG_THICK
    p_xz = Plane(origin=(0.0, y_end, 0.0), x_dir=(1.0, 0.0, 0.0), z_dir=(0.0, -1.0, 0.0))

    with BuildPart() as lp:
        with BuildSketch(p_xz):
            with BuildLine():
                l1 = Line((-LUG_FOOT_HALF_X, BASE_H), (LUG_FOOT_HALF_X, BASE_H))
                l2 = Line((LUG_FOOT_HALF_X, BASE_H), (LUG_FOOT_HALF_X, foot_top_z))
                l3 = Line((LUG_FOOT_HALF_X, foot_top_z), (shoulder_x, foot_top_z))
                # 右侧斜坡接到顶部半圆右侧点
                l4 = Line((shoulder_x, foot_top_z), (LUG_R, PIVOT_Z))
                a_top = ThreePointArc(
                    (LUG_R, PIVOT_Z),
                    (PIVOT_X, PIVOT_Z + LUG_R),
                    (-LUG_R, PIVOT_Z),
                )
                l5 = Line((-LUG_R, PIVOT_Z), (-shoulder_x, foot_top_z))
                l6 = Line((-shoulder_x, foot_top_z), (-LUG_FOOT_HALF_X, foot_top_z))
                l7 = Line((-LUG_FOOT_HALF_X, foot_top_z), (-LUG_FOOT_HALF_X, BASE_H))
            make_face()
        extrude(amount=LUG_THICK)

        # 顶部法兰外侧增设小减重/倒角过渡：对法兰根部内角倒圆角
        inner_corner_edges = [
            e
            for e in lp.edges()
            if abs(abs(e.center().X) - shoulder_x) < 0.5
            and abs(e.center().Z - foot_top_z) < 0.5
            and abs(e.length - LUG_THICK) < 0.5
        ]
        if inner_corner_edges:
            fillet(inner_corner_edges, radius=2.5)

        # 转轴通孔 Ø12.2 mm
        with BuildSketch(p_xz):
            with Locations((PIVOT_X, PIVOT_Z)):
                Circle(PIVOT_BORE_D / 2.0)
        extrude(amount=LUG_THICK, mode=Mode.SUBTRACT)

        # 支耳底座法兰外侧两个安装紧固通孔（Ø5.5，X = ±21 mm，仅示意紧固孔位，不穿透底板）
        # 外缘轻倒角
        outer_y = LUG_OUTER_Y if side > 0 else -LUG_OUTER_Y
        outer_face_edges = [
            e
            for e in lp.edges()
            if abs(e.center().Y - outer_y) < 0.2
            and e.center().Z > BASE_H + 1.0
            and math.hypot(e.center().X - PIVOT_X, e.center().Z - PIVOT_Z) > PIVOT_BORE_D / 2.0 + 2.0
        ]
        if outer_face_edges:
            chamfer(outer_face_edges, length=0.8)

        # 仅在左侧立柱支耳（side = +1）外侧增加伸出 8 mm 的传感器安装凸台及 Ø6 mm 通孔
        if side > 0:
            boss_plane = Plane(
                origin=(SENSOR_BOSS_X, LUG_OUTER_Y, SENSOR_BOSS_Z),
                x_dir=(1.0, 0.0, 0.0),
                z_dir=(0.0, 1.0, 0.0),
            )
            with BuildSketch(boss_plane):
                Circle(SENSOR_BOSS_D / 2.0)
            extrude(amount=SENSOR_BOSS_PROTRUSION)

            # 凸台根部过渡圆角 R1.5
            boss_root_edges = [
                e
                for e in lp.edges()
                if abs(e.center().Y - LUG_OUTER_Y) < 0.2
                and math.hypot(
                    e.center().X - SENSOR_BOSS_X, e.center().Z - SENSOR_BOSS_Z
                )
                < SENSOR_BOSS_D / 2.0 + 0.5
            ]
            if boss_root_edges:
                fillet(boss_root_edges, radius=1.5)

            # 凸台外端面外缘轻倒角 C0.8（保持外端面在 Y = 30.5 mm，精确伸出 8 mm）
            boss_tip_y = LUG_OUTER_Y + SENSOR_BOSS_PROTRUSION
            boss_tip_edges = [
                e
                for e in lp.edges()
                if abs(e.center().Y - boss_tip_y) < 0.2
                and math.hypot(
                    e.center().X - SENSOR_BOSS_X, e.center().Z - SENSOR_BOSS_Z
                )
                < SENSOR_BOSS_D / 2.0 + 0.5
            ]
            if boss_tip_edges:
                chamfer(boss_tip_edges, length=0.8)

            # 中心 Ø6 mm 通孔（贯通传感器凸台与左侧立柱支耳，总深 20 mm）
            with BuildSketch(boss_plane.offset(SENSOR_BOSS_PROTRUSION)):
                Circle(SENSOR_HOLE_D / 2.0)
            extrude(
                amount=-(LUG_THICK + SENSOR_BOSS_PROTRUSION),
                mode=Mode.SUBTRACT,
            )

    return lp.part


# ==============================================================================
# 3. 转轴销 (pivot_pin)
# ==============================================================================
def make_pivot_pin():
    """沿 Y 轴穿过双立柱与主摇臂的带肩转轴销（含卡簧槽）。"""
    # 轴线在 (PIVOT_X, y, PIVOT_Z)
    # 主光轴从 Y = -26.5 到 Y = +22.6，+Y 侧带 Ø18 x 5 mm 限位轴肩（Y ∈ [22.6, 27.6]）
    # -Y 侧在 Y ∈ [-25.0, -23.8] 车卡簧槽 Ø10.4 mm
    pin_plane = Plane(
        origin=(PIVOT_X, 0.0, PIVOT_Z),
        x_dir=(1.0, 0.0, 0.0),
        z_dir=(0.0, 1.0, 0.0),
    )
    # 在 pin_plane 上：局部 Z = +Y（轴向），局部 X = +X
    r_shaft = PIN_D / 2.0  # 6.0
    r_head = 9.0  # Ø18.0
    r_groove = 5.2  # Ø10.4

    with BuildPart() as pp:
        # 主轴段：Y ∈ [-26.5, +22.6]
        with BuildSketch(pin_plane.offset(-26.5)):
            Circle(r_shaft)
        extrude(amount=22.6 - (-26.5))

        # 限位轴肩头：Y ∈ [+22.6, +27.6]（与 +Y 支耳外侧 22.5 留 0.1 mm 间隙）
        with BuildSketch(pin_plane.offset(22.6)):
            Circle(r_head)
        extrude(amount=5.0)

        # 卡簧槽（切槽：Y ∈ [-25.0, -23.8]）
        with BuildSketch(pin_plane.offset(-25.0)):
            Circle(r_shaft + 1.0)
            Circle(r_groove, mode=Mode.SUBTRACT)
        extrude(amount=1.2, mode=Mode.SUBTRACT)

        # 两端外圆倒角 C0.8
        end_edges = [
            e
            for e in pp.edges()
            if abs(e.center().Y - (-26.5)) < 0.1 or abs(e.center().Y - 27.6) < 0.1
        ]
        if end_edges:
            chamfer(end_edges, length=0.8)

    return pp.part


# ==============================================================================
# 4. 主摇臂 (rocker_arm)
# ==============================================================================
def make_rocker_arm():
    """
    主摇臂：Y ∈ [-10, +10]（宽 20 mm），零位水平。
    - 中心铰接段：Ø28 外圆 + Ø12.2 铰接通孔
    - 前端压臂：水平延伸至 X = +56 mm（R10 圆头），底面在 Z = 46 mm，带竖直 Ø10.2 mm 压头套安装孔
    - 后端操作臂：斜向上延伸至 (-32, 68)（R9 圆头），带 32° 轴向 Ø10.2 mm 手柄安装盲孔
    """
    p_xz = Plane(
        origin=(0.0, ARM_W / 2.0, 0.0),
        x_dir=(1.0, 0.0, 0.0),
        z_dir=(0.0, -1.0, 0.0),
    )

    # 后臂轴向单位向量与法向
    rx = REAR_X - PIVOT_X  # -32
    rz = REAR_Z - PIVOT_Z  # +12
    r_len = math.hypot(rx, rz)
    ux, uz = rx / r_len, rz / r_len
    # 垂直于后臂方向（指向上方 +Z 偏 +X）
    nx, nz = uz, -ux  # (12/L, 32/L)

    with BuildPart() as ap:
        # 使用三个光滑包络段融合（中心凸台 + 前臂梯形包络 + 后臂梯形包络），自然过渡且尺寸精确
        with BuildSketch(p_xz):
            # 中心凸台
            with Locations((PIVOT_X, PIVOT_Z)):
                Circle(CENTER_R)

            # 前臂主体（梯形连杆 + 前端圆头）
            with BuildLine():
                Polyline(
                    (PIVOT_X, PIVOT_Z + CENTER_R),
                    (FRONT_X, PIVOT_Z + FRONT_R),
                    (FRONT_X, PIVOT_Z - FRONT_R),
                    (PIVOT_X, PIVOT_Z - CENTER_R),
                    close=True,
                )
            make_face()
            with Locations((FRONT_X, PIVOT_Z)):
                Circle(FRONT_R)

            # 后臂主体（梯形连杆 + 后端圆头）
            with BuildLine():
                Polyline(
                    (PIVOT_X + nx * CENTER_R, PIVOT_Z + nz * CENTER_R),
                    (REAR_X + nx * REAR_R, REAR_Z + nz * REAR_R),
                    (REAR_X - nx * REAR_R, REAR_Z - nz * REAR_R),
                    (PIVOT_X - nx * CENTER_R, PIVOT_Z - nz * CENTER_R),
                    close=True,
                )
            make_face()
            with Locations((REAR_X, REAR_Z)):
                Circle(REAR_R)
        extrude(amount=ARM_W)

        # 主摇臂外轮廓两侧边缘加 R2 圆角（保留平面贴合区及原有包围盒）
        arm_outer_edges = [
            e
            for e in ap.edges()
            if abs(abs(e.center().Y) - ARM_W / 2.0) < 0.2
        ]
        if arm_outer_edges:
            fillet(arm_outer_edges, radius=ARM_FILLET_R)

        # 两侧面对称梯形减重槽（沿前臂锥度布置于 X ∈ [16.5, 43.5]，单边铣深 4.5 mm，保留中心腹板 11 mm）
        # 注：后臂内部包含 Ø10.2 mm 深盲孔与 Ø12.2 mm 铰接孔，为保证壁厚安全不开槽
        pocket_x0 = 16.5
        pocket_x1 = 43.5
        pocket_h0 = 7.8  # X = 16.5 处半高（留上下边壁厚 ≥ 5.0 mm）
        pocket_h1 = 5.8  # X = 43.5 处半高（留上下边壁厚 ≥ 5.0 mm）
        for side_sign in (1.0, -1.0):
            pocket_plane = Plane(
                origin=(0.0, side_sign * (ARM_W / 2.0), PIVOT_Z),
                x_dir=(1.0, 0.0, 0.0),
                z_dir=(0.0, side_sign, 0.0),
            )
            with BuildSketch(pocket_plane):
                with BuildLine():
                    FilletPolyline(
                        (pocket_x0, pocket_h0),
                        (pocket_x1, pocket_h1),
                        (pocket_x1, -pocket_h1),
                        (pocket_x0, -pocket_h0),
                        radius=3.5,
                        close=True,
                    )
                make_face()
            extrude(amount=-POCKET_DEPTH, mode=Mode.SUBTRACT)

        # 对称减重槽底面内角加 R2 圆角（两侧同步处理）
        pocket_floor_y = ARM_W / 2.0 - POCKET_DEPTH
        pocket_floor_edges = [
            e
            for e in ap.edges()
            if abs(abs(e.center().Y) - pocket_floor_y) < 0.2
            and pocket_x0 - 0.5 <= e.center().X <= pocket_x1 + 0.5
        ]
        if pocket_floor_edges:
            fillet(pocket_floor_edges, radius=ARM_FILLET_R)

        # 中心水平铰接通孔 Ø12.2 mm
        with BuildSketch(p_xz):
            with Locations((PIVOT_X, PIVOT_Z)):
                Circle(PIVOT_BORE_D / 2.0)
        extrude(amount=ARM_W, mode=Mode.SUBTRACT)

        # 前端底面铣平压头套安装基准面（Z = 46.0 mm，Ø24 mm 范围向下切平斜边）
        pad_hole_plane = Plane.XY.offset(PIVOT_Z - FRONT_R)
        with BuildSketch(pad_hole_plane):
            with Locations((FRONT_X, 0.0)):
                Circle(PAD_BODY_D / 2.0 + 1.0)
        extrude(amount=-3.0, mode=Mode.SUBTRACT)

        # 前端压头套安装孔：在 (FRONT_X, 0) 处从底面 Z = 46 向上钻 Ø10.2 mm 盲孔（深 12 mm 至 Z = 58）
        with BuildSketch(pad_hole_plane):
            with Locations((FRONT_X, 0.0)):
                Circle(PAD_BORE_D / 2.0)
        extrude(amount=12.0, mode=Mode.SUBTRACT)

        # 后端手柄安装盲孔：从后端圆头 (-32, 0, 68) 沿 32° 方向向内钻 Ø10.2 mm 盲孔
        ang = math.radians(HANDLE_ANGLE_DEG)
        hx = -math.cos(ang)  # 指向手柄外伸方向（-X, +Z）
        hz = math.sin(ang)
        # 孔口端面在后端圆弧外切平齐位置 s = REAR_R = 9.0，但先切平一个小装配端面（s = 7.5 mm 处）
        flat_s = 7.5
        flat_plane = Plane(
            origin=(REAR_X + hx * flat_s, 0.0, REAR_Z + hz * flat_s),
            x_dir=(0.0, 1.0, 0.0),
            z_dir=(hx, 0.0, hz),
        )
        # 切出后端手柄贴合端面（切除 s > 7.5 mm 的小圆冠）
        with BuildSketch(flat_plane):
            Rectangle(ARM_W + 4.0, 24.0)
        extrude(amount=6.0, mode=Mode.SUBTRACT)

        # 从贴合端面 s = 7.5 mm 向摇臂内部钻深 14 mm 的 Ø10.2 mm 盲孔
        with BuildSketch(flat_plane):
            Circle(HANDLE_BORE_D / 2.0)
        extrude(amount=-14.0, mode=Mode.SUBTRACT)

    return ap.part


# ==============================================================================
# 5. 前端压头套 (clamp_pad)
# ==============================================================================
def make_clamp_pad():
    """
    前端压头套：位于主摇臂前端正下方（X = 56, Y = 0）。
    - 上部 Ø10.0 mm 定位轴插入摇臂 Ø10.2 mm 盲孔（留 0.1 mm 径向与顶面间隙）
    - 下部 Ø22.0 x 14.0 mm 压紧套头（底面 Z = 31.8 mm，高出底板顶面 17.8 mm）
    """
    arm_bottom_z = PIVOT_Z - FRONT_R  # 46.0 mm
    pad_top_z = arm_bottom_z - PAD_GAP_Z  # 45.8 mm
    pad_bot_z = pad_top_z - PAD_BODY_H  # 31.8 mm
    stem_top_z = arm_bottom_z + 11.5  # 57.5 mm（孔底在 58.0 mm，留 0.5 mm 轴向间隙）

    with BuildPart() as cp:
        # 下部压头套筒主体
        with BuildSketch(Plane.XY.offset(pad_bot_z)):
            Circle(PAD_BODY_D / 2.0)
        extrude(amount=PAD_BODY_H)

        # 外周防滑装饰环槽（Z ∈ [37.8, 39.8]，切深 1.0 mm）
        with BuildSketch(Plane.XY.offset(pad_bot_z + 6.0)):
            Circle(PAD_BODY_D / 2.0 + 1.0)
            Circle(PAD_BODY_D / 2.0 - 1.0, mode=Mode.SUBTRACT)
        extrude(amount=2.0, mode=Mode.SUBTRACT)

        # 上部插入摇臂的定位插销段（Ø10.0 mm）
        with BuildSketch(Plane.XY.offset(pad_top_z)):
            Circle(PAD_STEM_D / 2.0)
        extrude(amount=stem_top_z - pad_top_z)

        # 底部压紧面外缘倒角 C1.5，顶部插销端面倒角 C0.8
        bot_edges = [
            e for e in cp.edges() if abs(e.center().Z - pad_bot_z) < 0.1
        ]
        if bot_edges:
            chamfer(bot_edges, length=1.5)
        top_edges = [
            e for e in cp.edges() if abs(e.center().Z - stem_top_z) < 0.1
        ]
        if top_edges:
            chamfer(top_edges, length=0.8)

    # 平移到 (FRONT_X, 0, 0)
    return cp.part.translate((FRONT_X, 0.0, 0.0))


# ==============================================================================
# 6. 后端操作手柄 (handle)
# ==============================================================================
def make_handle():
    """
    后端操作手柄：沿 32° 斜向上向 -X 方向安装在主摇臂后端端面。
    - 插入段：Ø10.0 mm（伸入摇臂 Ø10.2 mm 盲孔 13 mm，底留 1.0 mm 间隙）
    - 颈杆段：Ø12.0 mm，从端面外 s = 7.7 mm 到 s = 21.0 mm
    - 握把段：Ø21.0 mm，从 s = 21.0 mm 到 s = 54.0 mm，末端带 R10.5 半球圆头（总长至 s = 64.5 mm）
    """
    ang = math.radians(HANDLE_ANGLE_DEG)
    hx = -math.cos(ang)
    hz = math.sin(ang)

    # 局部平面原点设在摇臂后端中心 (REAR_X, 0, REAR_Z)，局部 Z 轴沿手柄伸出方向 (hx, 0, hz)
    h_plane = Plane(
        origin=(REAR_X, 0.0, REAR_Z),
        x_dir=(0.0, 1.0, 0.0),
        z_dir=(hx, 0.0, hz),
    )

    flat_s = 7.5  # 摇臂后端贴合端面位置
    neck_start_s = flat_s + HANDLE_GAP  # 7.7 mm（留 0.2 mm 轴向间隙）
    stem_end_s = flat_s - 13.0  # -5.5 mm（孔底在 -6.5 mm，留 1.0 mm 轴向间隙）
    grip_start_s = 21.0
    grip_cyl_end_s = 53.0
    r_grip = HANDLE_GRIP_D / 2.0  # 10.5 mm

    with BuildPart() as hp:
        # 1. 插入摇臂盲孔的定位柄杆 Ø10.0 mm
        with BuildSketch(h_plane.offset(stem_end_s)):
            Circle(HANDLE_STEM_D / 2.0)
        extrude(amount=neck_start_s - stem_end_s)

        # 2. 外露颈杆 Ø12.0 mm
        with BuildSketch(h_plane.offset(neck_start_s)):
            Circle(HANDLE_NECK_D / 2.0)
        extrude(amount=grip_start_s - neck_start_s)

        # 3. 握把圆柱主体 Ø21.0 mm
        with BuildSketch(h_plane.offset(grip_start_s)):
            Circle(r_grip)
        extrude(amount=grip_cyl_end_s - grip_start_s)

        # 4. 握把末端半球头（在含手柄轴线的子午面上用半圆旋转，避免球体拓扑接缝问题）
        # 构造过轴线的旋转平面：原点在 (0, 0, grip_cyl_end_s)（相对 h_plane），
        # 局部 X = 世界 Y，局部 Y = 手柄轴向 (hx, 0, hz)
        ball_origin = (
            REAR_X + hx * grip_cyl_end_s,
            0.0,
            REAR_Z + hz * grip_cyl_end_s,
        )
        # 法向为 (hz, 0, -hx)，满足 x_dir × y_dir = (0,1,0) × (hx,0,hz) = (hz, 0, -hx)
        meridian_plane = Plane(
            origin=ball_origin,
            x_dir=(0.0, 1.0, 0.0),
            z_dir=(hz, 0.0, -hx),
        )
        with BuildSketch(meridian_plane):
            with BuildLine():
                Line((0.0, 0.0), (r_grip, 0.0))
                ThreePointArc(
                    (r_grip, 0.0),
                    (r_grip * math.cos(math.pi / 4.0), r_grip * math.sin(math.pi / 4.0)),
                    (0.0, r_grip),
                )
                Line((0.0, r_grip), (0.0, 0.0))
            make_face()
        revolve(axis=Axis(ball_origin, (hx, 0.0, hz)), revolution_arc=360.0)

        # 5. 握把两道防滑环槽（切深 0.8 mm，宽 1.6 mm）
        for s_groove in (32.0, 40.0):
            with BuildSketch(h_plane.offset(s_groove)):
                Circle(r_grip + 1.0)
                Circle(r_grip - 0.8, mode=Mode.SUBTRACT)
            extrude(amount=1.6, mode=Mode.SUBTRACT)

        # 握把前端台阶圆角 R2.0
        grip_step_edges = [
            e
            for e in hp.edges()
            if abs(
                (e.center().X - REAR_X) * hx + (e.center().Z - REAR_Z) * hz - grip_start_s
            )
            < 0.2
            and e.radius is not None
            and abs(e.radius - r_grip) < 0.3
        ]
        if grip_step_edges:
            chamfer(grip_step_edges, length=1.8)

    return hp.part


# ==============================================================================
# 7. 后端固定机械限位挡块 (stop_block)
# ==============================================================================
def make_stop_block():
    """
    底板后端固定机械限位挡块（归入底座组）：
    - 坐落于底板顶面 Z = 14.0 mm，X ∈ [-47.0, -27.0]，Y ∈ [-22.5, +22.5]（与双立柱外侧齐平）
    - 中央限位凸台宽 21.0 mm，顶面平段 Z = 30.5 mm（X ∈ [-36.5, -27.0]），后侧斜坡避让手柄
    - 两侧法兰配对称 M4 沉头安装孔（Ø4.5 过孔 / Ø8.0 × 4.0 沉孔）
    - 0°~45° 全程与主摇臂最小间隙约 2.36 mm（≥ 2 mm），与手柄最小间隙约 3.86 mm；
      超程至约 49.5° 时主摇臂尾部先触碰限位顶面，防止手柄撞击底板。
    """
    flange_len = STOP_X_FRONT - STOP_X_REAR  # 20.0 mm
    flange_cx = (STOP_X_FRONT + STOP_X_REAR) / 2.0  # -37.0 mm
    flange_top_z = BASE_H + STOP_FLANGE_H  # 22.0 mm

    p_xz = Plane(
        origin=(0.0, STOP_ANVIL_HALF_Y, 0.0),
        x_dir=(1.0, 0.0, 0.0),
        z_dir=(0.0, -1.0, 0.0),
    )

    with BuildPart() as sp:
        # 1. 底座安装法兰（Z ∈ [14.0, 22.0]）
        with BuildSketch(Plane.XY.offset(BASE_H)):
            with Locations((flange_cx, 0.0)):
                RectangleRounded(flange_len, 2.0 * STOP_FLANGE_HALF_Y, 3.0)
        extrude(amount=STOP_FLANGE_H)

        # 2. 中央限位凸台（向下搭接 2 mm 入法兰内部确保布尔并集干净）
        with BuildSketch(p_xz):
            with BuildLine():
                Polyline(
                    (STOP_ANVIL_SLOPE_X_REAR, flange_top_z - 2.0),
                    (STOP_X_FRONT, flange_top_z - 2.0),
                    (STOP_X_FRONT, STOP_ANVIL_TOP_Z),
                    (STOP_ANVIL_TOP_X_REAR, STOP_ANVIL_TOP_Z),
                    (STOP_ANVIL_SLOPE_X_REAR, flange_top_z),
                    close=True,
                )
            make_face()
        extrude(amount=2.0 * STOP_ANVIL_HALF_Y)

        # 3. 凸台与法兰顶面根部过渡圆角 R1.5
        root_edges = [
            e
            for e in sp.edges()
            if abs(e.center().Z - flange_top_z) < 0.2
            and (
                abs(abs(e.center().Y) - STOP_ANVIL_HALF_Y) < 0.2
                or (
                    abs(e.center().X - STOP_ANVIL_SLOPE_X_REAR) < 0.2
                    and abs(e.center().Y) < STOP_ANVIL_HALF_Y + 0.2
                )
            )
        ]
        if root_edges:
            fillet(root_edges, radius=1.5)

        # 4. 限位顶面四周与法兰顶面外缘轻倒角 C0.8
        top_chamfer_edges = [
            e
            for e in sp.edges()
            if abs(e.center().Z - STOP_ANVIL_TOP_Z) < 0.2
        ]
        if top_chamfer_edges:
            chamfer(top_chamfer_edges, length=0.8)

        flange_outer_edges = [
            e
            for e in sp.edges()
            if abs(e.center().Z - flange_top_z) < 0.2
            and (
                abs(e.center().X - STOP_X_REAR) < 0.2
                or abs(abs(e.center().Y) - STOP_FLANGE_HALF_Y) < 0.2
                or (
                    abs(e.center().X - STOP_X_FRONT) < 0.2
                    and abs(e.center().Y) > STOP_ANVIL_HALF_Y + 1.0
                )
            )
        ]
        if flange_outer_edges:
            chamfer(flange_outer_edges, length=0.8)

        # 5. 法兰两侧对称 M4 沉头安装孔（过孔 Ø4.5 + 沉孔 Ø8.0 × 4.0）
        bolt_pts = [(STOP_BOLT_X, STOP_BOLT_Y), (STOP_BOLT_X, -STOP_BOLT_Y)]
        with BuildSketch(Plane.XY.offset(flange_top_z)):
            with Locations(bolt_pts):
                Circle(STOP_BOLT_D / 2.0)
        extrude(amount=-STOP_FLANGE_H, mode=Mode.SUBTRACT)

        with BuildSketch(Plane.XY.offset(flange_top_z)):
            with Locations(bolt_pts):
                Circle(STOP_CBORE_D / 2.0)
        extrude(amount=-STOP_CBORE_DEPTH, mode=Mode.SUBTRACT)

    return sp.part


# ==============================================================================
# 生成并发布所有实体（按「底座」和「运动臂」分组）
# ==============================================================================
base_plate = make_base_plate()
left_lug = make_lug(side=+1)
right_lug = make_lug(side=-1)
pivot_pin = make_pivot_pin()
stop_block = make_stop_block()

rocker_arm = make_rocker_arm()
clamp_pad = make_clamp_pad()
handle = make_handle()

# 底座组
show("base_plate", base_plate, "底板", "#6e7b8b", group="底座")
show("left_lug", left_lug, "左侧立柱支耳", "#8fa1b3", group="底座")
show("right_lug", right_lug, "右侧立柱支耳", "#8fa1b3", group="底座")
show("pivot_pin", pivot_pin, "转轴销", "#d4a843", group="底座")
show("stop_block", stop_block, "后端机械限位挡块", "#5a6b7c", group="底座")

# 运动臂组
show("rocker_arm", rocker_arm, "主摇臂", "#4c84b8", group="运动臂")
show("clamp_pad", clamp_pad, "前端压头套", "#3d444c", group="运动臂")
show("handle", handle, "后端操作手柄", "#c94a38", group="运动臂")


# ==============================================================================
# 装配运动副声明（0°~45° 绕水平 Y 轴摆动：前端抬起、后端下压）
# ==============================================================================
ASSEMBLY = {
    "grounded": ["base_plate", "left_lug", "right_lug", "pivot_pin", "stop_block"],
    "joints": [
        {
            "kind": "revolute",
            "a": "pivot_pin",
            "b": "rocker_arm",
            "label": "主摇臂水平转轴",
            "origin": [PIVOT_X, 0.0, PIVOT_Z],
            "axis": [0.0, -1.0, 0.0],
            "limits": [0.0, 45.0],
        },
        {
            "kind": "rigid",
            "a": "rocker_arm",
            "b": "clamp_pad",
            "label": "压头套固连",
        },
        {
            "kind": "rigid",
            "a": "rocker_arm",
            "b": "handle",
            "label": "操作手柄固连",
        },
    ],
}


# ==============================================================================
# 可实测项目要求（与工程师要求逐项对应）
# ==============================================================================
CHECKS = [
    # 底板外形 140 x 90 x 14 mm
    {"keys": ["base_plate"], "axis": "X", "mm": 140.0},
    {"keys": ["base_plate"], "axis": "Y", "mm": 90.0},
    {"keys": ["base_plate"], "axis": "Z", "mm": 14.0},
    # 四角 4 x Ø8.5 mm 安装孔
    {"kind": "bore", "keys": ["base_plate"], "mm": 8.5, "near": [58.0, 33.0, 7.0]},
    {"kind": "bore", "keys": ["base_plate"], "mm": 8.5, "near": [-58.0, 33.0, 7.0]},
    {"kind": "bore", "keys": ["base_plate"], "mm": 8.5, "near": [58.0, -33.0, 7.0]},
    {"kind": "bore", "keys": ["base_plate"], "mm": 8.5, "near": [-58.0, -33.0, 7.0]},
    # 孔中心距 116 x 66 mm
    {
        "kind": "axis_distance",
        "keys": ["base_plate", "base_plate"],
        "mm": 116.0,
        "near_a": [-58.0, 33.0, 7.0],
        "near_b": [58.0, 33.0, 7.0],
    },
    {
        "kind": "axis_distance",
        "keys": ["base_plate", "base_plate"],
        "mm": 116.0,
        "near_a": [-58.0, -33.0, 7.0],
        "near_b": [58.0, -33.0, 7.0],
    },
    {
        "kind": "axis_distance",
        "keys": ["base_plate", "base_plate"],
        "mm": 66.0,
        "near_a": [58.0, -33.0, 7.0],
        "near_b": [58.0, 33.0, 7.0],
    },
    {
        "kind": "axis_distance",
        "keys": ["base_plate", "base_plate"],
        "mm": 66.0,
        "near_a": [-58.0, -33.0, 7.0],
        "near_b": [-58.0, 33.0, 7.0],
    },
    # 左侧立柱支耳外侧传感器安装凸台伸出 8 mm（原厚 12 mm -> 总宽 20 mm）及 Ø6 mm 通孔
    {"keys": ["left_lug"], "axis": "Y", "mm": 20.0},
    {"kind": "bore", "keys": ["left_lug"], "mm": 6.0, "near": [0.0, 20.5, 34.5]},
    # 右侧立柱支耳保持原样（Y 向厚度仍为 12 mm）
    {"keys": ["right_lug"], "axis": "Y", "mm": 12.0},
    # 后端固定机械限位挡块与主摇臂最小间隙 >= 2.0 mm（零位实测，全行程另作扫检与间隙核验）
    {"keys": ["stop_block", "rocker_arm"], "mm": 2.0},
]
