import math
import numpy as np
from build123d import (
    Align,
    Box,
    Compound,
    Cylinder,
    Edge,
    Face,
    Location,
    Solid,
    Vector,
    Wire,
    extrude,
    loft,
)

# =============================================================================
# 罗技 GPW (Logitech G Pro Wireless) 参数化工业设计模型
# 单位: mm | 坐标系: X 左右对称(+X 右, -X 左), Y 前后(+Y 头部, -Y 尾部), Z 向上
# 参考外形尺寸: 长 125.0 mm x 宽 63.5 mm x 高 40.0 mm
# =============================================================================

LENGTH = 125.0
BASE_Z = 0.80  # 底壳底面高度 (下方留 0.80 mm PTFE 脚贴)

# 纵向轮廓控制表 (y, half_width, z_top, z_bot, w_bot_ratio, z_mid_ratio, shoulder_ratio)
# 精确刻画 GPW 经典“鹅卵石”对称轮廓：饱满后掌、微收中腰、低矮前按键、微倾侧裙
PROFILE_CTRL = np.array([
    #  y      w_mid   z_top   z_bot  bot_r  mid_r  sh_r
    [-62.5,   0.00,  10.8,   8.2,   0.78,  0.46,  0.74],
    [-61.8,   8.20,  14.2,   5.6,   0.78,  0.46,  0.74],
    [-60.0,  15.20,  18.8,   3.0,   0.79,  0.46,  0.75],
    [-56.0,  22.80,  24.6,   1.3,   0.80,  0.46,  0.75],
    [-50.0,  27.80,  29.8,   0.8,   0.81,  0.45,  0.76],
    [-40.0,  30.80,  34.6,   0.8,   0.82,  0.44,  0.76],
    [-28.0,  31.75,  37.8,   0.8,   0.82,  0.43,  0.76],  # 后掌最宽 63.5mm
    [-16.0,  31.30,  39.6,   0.8,   0.82,  0.43,  0.76],
    [ -5.0,  30.25,  40.0,   0.8,   0.82,  0.43,  0.77],  # 居中偏后饱满最高峰 40.0mm
    [  5.0,  29.40,  39.0,   0.8,   0.82,  0.44,  0.78],  # 经典克制收腰 ~58.8mm
    [ 16.0,  29.75,  36.4,   0.8,   0.82,  0.45,  0.79],  # 分体按键起缝区域
    [ 28.0,  30.20,  31.8,   0.8,   0.83,  0.47,  0.81],  # 前掌微外扩 ~60.4mm
    [ 38.0,  29.70,  27.2,   0.8,   0.83,  0.49,  0.82],  # 滚轮区域
    [ 48.0,  27.20,  22.2,   0.8,   0.82,  0.50,  0.82],
    [ 55.0,  23.20,  18.4,   1.1,   0.81,  0.50,  0.80],
    [ 59.5,  16.80,  15.2,   2.4,   0.80,  0.50,  0.78],
    [ 61.6,   9.60,  12.6,   4.8,   0.79,  0.50,  0.76],
    [ 62.5,   0.00,  10.2,   7.8,   0.78,  0.50,  0.74],
], dtype=float)


def pchip_interp(x_ctrl: np.ndarray, y_ctrl: np.ndarray, x: np.ndarray) -> np.ndarray:
    """单调保形三次 Hermite 插值 (PCHIP)，避免样条过冲与波纹。"""
    n = len(x_ctrl)
    h = np.diff(x_ctrl)
    delta = np.diff(y_ctrl) / h

    d = np.zeros(n)
    for k in range(1, n - 1):
        if delta[k - 1] * delta[k] > 0:
            w1 = 2 * h[k] + h[k - 1]
            w2 = h[k] + 2 * h[k - 1]
            d[k] = (w1 + w2) / (w1 / delta[k - 1] + w2 / delta[k])
        else:
            d[k] = 0.0

    d0 = ((2 * h[0] + h[1]) * delta[0] - h[0] * delta[1]) / (h[0] + h[1])
    if np.sign(d0) != np.sign(delta[0]):
        d0 = 0.0
    elif np.sign(delta[0]) != np.sign(delta[1]) and abs(d0) > abs(3 * delta[0]):
        d0 = 3 * delta[0]
    d[0] = d0

    dn = ((2 * h[-1] + h[-2]) * delta[-1] - h[-1] * delta[-2]) / (h[-1] + h[-2])
    if np.sign(dn) != np.sign(delta[-1]):
        dn = 0.0
    elif np.sign(delta[-1]) != np.sign(delta[-2]) and abs(dn) > abs(3 * delta[-1]):
        dn = 3 * delta[-1]
    d[-1] = dn

    idx = np.clip(np.searchsorted(x_ctrl, x) - 1, 0, n - 2)
    t = (x - x_ctrl[idx]) / h[idx]
    h00 = 2 * t**3 - 3 * t**2 + 1
    h10 = t**3 - 2 * t**2 + t
    h01 = -2 * t**3 + 3 * t**2
    h11 = t**3 - t**2
    return (
        h00 * y_ctrl[idx]
        + h10 * h[idx] * d[idx]
        + h01 * y_ctrl[idx + 1]
        + h11 * h[idx] * d[idx + 1]
    )


def eval_profile(y_val: float):
    """在指定 Y 位置求值所有截面几何参数。"""
    yc = PROFILE_CTRL[:, 0]
    arr = np.array([y_val])
    w_mid = float(pchip_interp(yc, PROFILE_CTRL[:, 1], arr)[0])
    z_top = float(pchip_interp(yc, PROFILE_CTRL[:, 2], arr)[0])
    z_bot = float(pchip_interp(yc, PROFILE_CTRL[:, 3], arr)[0])
    bot_r = float(pchip_interp(yc, PROFILE_CTRL[:, 4], arr)[0])
    mid_r = float(pchip_interp(yc, PROFILE_CTRL[:, 5], arr)[0])
    sh_r = float(pchip_interp(yc, PROFILE_CTRL[:, 6], arr)[0])
    return w_mid, z_top, z_bot, bot_r, mid_r, sh_r


def make_section_wire(
    y_val: float,
    x_scale: float = 1.0,
    z_offset_top: float = 0.0,
    w_override: float | None = None,
    h_scale: float = 1.0,
) -> Wire:
    """生成 Y=y_val 平面内的光顺封闭鼠标横截面 B-Spline Wire。"""
    w_mid, z_top, z_bot, bot_r, mid_r, sh_r = eval_profile(y_val)
    if w_override is not None:
        w_mid = w_override
    w_mid *= x_scale
    z_mid_center = 0.5 * (z_top + z_bot)
    h = (z_top - z_bot) * h_scale
    if h_scale != 1.0:
        z_top = z_mid_center + 0.5 * h
        z_bot = z_mid_center - 0.5 * h
    z_top += z_offset_top
    h = max(z_top - z_bot, 0.8)

    w_bot = w_mid * bot_r
    z_mid = z_bot + h * mid_r

    # 前部按键区加入极细微的舒适指槽过渡 (y > 24)
    dip = 0.0
    if 24.0 < y_val < 58.0 and w_mid > 12.0:
        t_dip = math.sin(math.pi * (y_val - 24.0) / 34.0)
        dip = 0.35 * t_dip

    right_pts = [
        (0.0,            z_bot),
        (w_bot * 0.62,   z_bot + 0.02 * h),
        (w_bot * 0.94,   z_bot + 0.06 * h),
        (w_mid * 0.96,   z_bot + (mid_r * 0.58) * h),
        (w_mid,          z_mid),
        (w_mid * 0.94,   z_bot + (mid_r + 0.25) * h),
        (w_mid * sh_r,   z_bot + 0.85 * h - dip * 0.35),
        (w_mid * 0.45,   z_bot + 0.96 * h - dip),
        (0.0,            z_top),
    ]

    full_pts = list(right_pts)
    for x_p, z_p in reversed(right_pts[1:-1]):
        full_pts.append((-x_p, z_p))

    vecs = [Vector(x_p, y_val, z_p) for x_p, z_p in full_pts]
    return Wire([Edge.make_spline(vecs, periodic=True)])


def build_master_solid(x_scale: float = 1.0, z_offset_top: float = 0.0) -> Solid:
    """通过多截面光顺放样生成完整 GPW 母体实体，首尾平滑收口无奇异点。"""
    y_stations = [
        -62.35, -61.8, -60.5, -58.0, -54.0, -48.0, -40.0,
        -30.0, -20.0, -10.0,   0.0,  10.0,  20.0,  30.0,
         40.0,  48.0,  54.0,  58.0,  60.5,  61.8,  62.35,
    ]
    faces = []
    for yv in y_stations:
        if abs(yv) > 62.1:
            wire = make_section_wire(yv, x_scale=x_scale, z_offset_top=z_offset_top, w_override=2.6, h_scale=0.65)
        else:
            wire = make_section_wire(yv, x_scale=x_scale, z_offset_top=z_offset_top)
        faces.append(Face(wire))

    body = loft(faces, ruled=False)
    if isinstance(body, Compound):
        body = body.solids()[0]
    return body


def make_g_logo_prism(y_center: float = -32.5, radius: float = 6.8, stroke: float = 1.95) -> Solid:
    """构造罗技 G Logo 3D 垂直柱体，用于与鼠背曲面布尔交集贴合。"""
    r_out = radius
    r_in = radius - stroke
    n_arc = 40
    # 极简几何罗技 G：从 48° 逆时针至 360°，横杠齐平接在 0° 处
    angles_out = np.linspace(math.radians(48), math.radians(360), n_arc)
    angles_in = np.linspace(math.radians(360), math.radians(48), n_arc)

    pts = []
    for a in angles_out:
        pts.append(Vector(r_out * math.cos(a), y_center + r_out * math.sin(a), 0.0))
    for a in angles_in:
        pts.append(Vector(r_in * math.cos(a), y_center + r_in * math.sin(a), 0.0))

    c_solid = extrude(Face(Wire.make_polygon(pts, close=True)), amount=50.0)
    bar_w = r_out - 0.4
    bar_h = stroke * 0.94
    bar = Location((bar_w / 2.0 + 0.35, y_center - bar_h * 0.48, 25.0)) * Box(bar_w, bar_h, 50.0)
    return c_solid.fuse(bar)


def make_curved_front_zone(
    y_center: float = 14.5,
    curve_k: float = 0.0115,
    y_shift: float = 0.0,
    z0: float = -2.0,
    height: float = 52.0,
) -> Solid:
    """构造微笑分缝线前方的完整包络区，用于按键和前脸底座分割。"""
    xs = np.linspace(-38.0, 38.0, 25)
    pts = [Vector(x, y_center + curve_k * (x**2) + y_shift, z0) for x in xs]
    pts.append(Vector(38.0, 68.0, z0))
    pts.append(Vector(-38.0, 68.0, z0))
    return extrude(Face(Wire.make_polygon(pts, close=True)), amount=height)


def make_curved_seam_cutter(
    y_center: float = 14.5,
    curve_k: float = 0.0115,
    gap: float = 0.72,
    z_min: float = 10.0,
    z_max: float = 48.0,
) -> Solid:
    """构造 GPW 标志性微笑弧线分体按键横向切割体。"""
    xs = np.linspace(-38.0, 38.0, 25)
    front_pts = [Vector(x, y_center + curve_k * (x**2) + gap * 0.5, z_min) for x in xs]
    back_pts = [Vector(x, y_center + curve_k * (x**2) - gap * 0.5, z_min) for x in reversed(xs)]
    wire = Wire.make_polygon(front_pts + back_pts, close=True)
    return extrude(Face(wire), amount=z_max - z_min)


def make_btn_region_prism(
    y_center: float = 14.5,
    curve_k: float = 0.0115,
    gap: float = 0.72,
    side: str = "left",
) -> Solid:
    """构造左/右主按键的精确平面区域边界（包含滚轮中岛避让与前端细中缝）。"""
    sgn = -1.0 if side == "left" else 1.0
    xs_seam = np.linspace(5.55, 38.0, 14)

    pts = []
    for x_abs in xs_seam:
        pts.append((sgn * x_abs, y_center + curve_k * (x_abs**2) + gap * 0.5))
    pts.append((sgn * 38.0, 68.0))
    pts.append((sgn * 0.55, 68.0))
    pts.append((sgn * 0.55, 54.5))
    for a in np.linspace(math.radians(90), math.radians(0), 8):
        px = 0.55 + (5.55 - 0.55) * (1.0 - math.sin(a))
        py = 51.5 + 3.0 * math.sin(a)
        pts.append((sgn * px, py))
    pts.append((sgn * 5.55, y_center + curve_k * (5.55**2) + gap * 0.5))

    if side == "left":
        pts = list(reversed(pts))

    vecs = [Vector(px, py, 10.5) for px, py in pts]
    return extrude(Face(Wire.make_polygon(vecs, close=True)), amount=38.0)


def make_stadium_prism(
    cx: float, cy: float, length: float, width: float, z0: float, height: float, rot_deg: float = 0.0
) -> Solid:
    """用原生圆柱+长方体构造精确跑道/胶囊形实体（真圆弧曲面，默认长轴沿 Y 轴）。"""
    r = width / 2.0
    if length <= width + 0.05:
        solid = Cylinder(r, height, align=(Align.CENTER, Align.CENTER, Align.MIN))
    else:
        straight = length - width
        hy = straight / 2.0
        box = Location((0, 0, height / 2.0)) * Box(width, straight, height)
        c1 = Location((0, hy, 0)) * Cylinder(r, height, align=(Align.CENTER, Align.CENTER, Align.MIN))
        c2 = Location((0, -hy, 0)) * Cylinder(r, height, align=(Align.CENTER, Align.CENTER, Align.MIN))
        solid = box.fuse(c1).fuse(c2)
    return Location((cx, cy, z0), (0, 0, rot_deg)) * solid


def make_side_button_cutter(
    y_center: float, z_center: float, length: float, height: float, tilt_deg: float, side_sign: float
) -> Solid:
    """构造用于从侧壁母体裁切药丸形侧键的横向拉伸体（沿 X 轴直纹放样）。"""
    r = height / 2.0
    straight = max(length - height, 0.2)
    hy = straight / 2.0
    rad = math.radians(tilt_deg)
    ct, st = math.cos(rad), math.sin(rad)

    pts_2d = []
    for a in np.linspace(-math.pi / 2, math.pi / 2, 12):
        pts_2d.append((hy + r * math.cos(a), r * math.sin(a)))
    for a in np.linspace(math.pi / 2, 3 * math.pi / 2, 12):
        pts_2d.append((-hy + r * math.cos(a), r * math.sin(a)))

    x0 = 14.0 * side_sign
    x1 = 40.0 * side_sign
    pts_a, pts_b = [], []
    for ly, lz in pts_2d:
        ry = y_center + ly * ct - lz * st
        rz = z_center + ly * st + lz * ct
        pts_a.append(Vector(x0, ry, rz))
        pts_b.append(Vector(x1, ry, rz))
    return loft(
        [Face(Wire.make_polygon(pts_a, close=True)), Face(Wire.make_polygon(pts_b, close=True))],
        ruled=True,
    )


def make_arc_skate(
    y_arc_center: float,
    r_outer: float,
    r_inner: float,
    ang_start_deg: float,
    ang_end_deg: float,
    z0: float = 0.0,
    thickness: float = 0.78,
) -> Solid:
    """用原生圆弧实体构造精确月牙形 PTFE 脚贴（真圆弧边界+圆润端头）。"""
    c_out = Location((0, y_arc_center, z0)) * Cylinder(r_outer, thickness, align=(Align.CENTER, Align.CENTER, Align.MIN))
    c_in = Location((0, y_arc_center, z0 - 0.5)) * Cylinder(r_inner, thickness + 1.0, align=(Align.CENTER, Align.CENTER, Align.MIN))
    ring = c_out - c_in

    # 扇形包络多边形
    r_big = r_outer + 5.0
    sector_pts = [Vector(0.0, y_arc_center, z0 - 0.5)]
    for a in np.linspace(math.radians(ang_start_deg), math.radians(ang_end_deg), 16):
        sector_pts.append(Vector(r_big * math.cos(a), y_arc_center + r_big * math.sin(a), z0 - 0.5))
    sector = extrude(Face(Wire.make_polygon(sector_pts, close=True)), amount=thickness + 1.0)

    arc_body = ring & sector

    # 两端圆润半圆端帽
    r_mid = 0.5 * (r_outer + r_inner)
    r_cap = 0.5 * (r_outer - r_inner)
    for ang_deg in (ang_start_deg, ang_end_deg):
        rad = math.radians(ang_deg)
        cx = r_mid * math.cos(rad)
        cy = y_arc_center + r_mid * math.sin(rad)
        cap = Location((cx, cy, z0)) * Cylinder(r_cap, thickness, align=(Align.CENTER, Align.CENTER, Align.MIN))
        arc_body = arc_body.fuse(cap)
    return arc_body


# =============================================================================
# 1. 构建母体曲面实体（仅需 3 次 Loft，其余全部通过平移复用）
# =============================================================================
master_raw = build_master_solid(x_scale=1.0, z_offset_top=0.0)
# 底面精确削平在 Z = 0.80，消除样条底面微小下凸与共面问题
bottom_trim_box = Location((0, 0, -4.2)) * Box(100.0, 150.0, 10.0)  # Z <= 0.80
master = master_raw - bottom_trim_box

master_side_outer = build_master_solid(x_scale=1.045, z_offset_top=0.0)
master_inner_core = build_master_solid(x_scale=0.92, z_offset_top=-1.8)

# =============================================================================
# 2. 切分左右主按键 (悬浮分体设计)
# =============================================================================
left_btn_region = make_btn_region_prism(side="left")
right_btn_region = make_btn_region_prism(side="right")

# 按键底面切平在 Z = 11.1，并在内侧保留遮光内芯间隙 (顶面仅 Z=11.6，绝不顶穿按键前端曲面)
btn_bottom_cut = Location((0, 40.0, 5.55)) * Box(80.0, 72.0, 11.1)
inner_baffle_cut = (
    Location((0, 39.5, 10.2)) * Box(46.0, 40.0, 2.8)  # Z: 8.8 ~ 11.6, y: 19.5 ~ 59.5
    & master_inner_core
)
left_button = (master & left_btn_region) - btn_bottom_cut - inner_baffle_cut
right_button = (master & right_btn_region) - btn_bottom_cut - inner_baffle_cut

# =============================================================================
# 3. 切分中框与底壳 (Z = 0.8 ~ 3.8 + 按键正下方前脸底座 + 遮光内芯)
# =============================================================================
# 用 Z=[-1.0, 3.8] 的厚板求交，绝不与 Z=0.80 底面共面
lower_slab = Location((0, 0, 1.4)) * Box(80.0, 140.0, 4.8)
# 前脸底座在微笑曲线前方，Z=[-1.0, 10.6]（比按键底面低 0.5mm 形成锐利悬浮阴影缝）
front_apron_zone = make_curved_front_zone(y_center=14.5, curve_k=0.0115, y_shift=0.36, z0=-1.0, height=11.6)
chassis_envelope = lower_slab.fuse(front_apron_zone)
bottom_chassis = master & chassis_envelope

# 内缩遮光内框 (Z: 9.0 ~ 11.35，精准挡住侧面阴影缝透光，同时绝不触及按键外表面)
inner_baffle = (
    Location((0, 39.5, 10.175)) * Box(44.0, 39.0, 2.35)
    & master_inner_core
)
bottom_chassis = bottom_chassis.fuse(inner_baffle)

# 前端中央 Micro-USB 充电凹槽 + 罗技经典左右导向槽
usb_recess = Location((0, 60.5, 6.0)) * Box(11.6, 8.5, 5.8)
usb_guide_l = Location((-6.8, 60.8, 6.0)) * Box(2.0, 7.0, 2.5)
usb_guide_r = Location((6.8, 60.8, 6.0)) * Box(2.0, 7.0, 2.5)

# 滚轮井槽 (宽 9.0, 长 29.8 彻底包络直径 23.6 的滚轮，实现零干涉)
scroll_slot_cut = make_stadium_prism(0.0, 36.2, length=29.8, width=9.0, z0=4.5, height=40.0)
bottom_chassis = bottom_chassis - usb_recess - usb_guide_l - usb_guide_r - scroll_slot_cut

# =============================================================================
# 4. 构建滚轮槽中岛装饰条 (亮黑中央岛) 与滚轮组件
# =============================================================================
bezel_outer = make_stadium_prism(0.0, 34.0, length=38.8, width=10.0, z0=10.8, height=32.0)
master_bezel_surf = Location((0, 0, -0.85)) * master
scroll_bezel = (
    (master_bezel_surf & bezel_outer)
    - Location((0, 34.0, 8.0)) * Box(16.0, 46.0, 14.0)  # Z <= 15.0
    - scroll_slot_cut
)

WHEEL_Y = 36.2
WHEEL_Z = 19.6
WHEEL_R = 11.8
WHEEL_W = 7.4

wheel_loc = Location((0, WHEEL_Y, WHEEL_Z), (0, 90, 0))
tire_outer = wheel_loc * Cylinder(WHEEL_R, WHEEL_W, align=(Align.CENTER, Align.CENTER, Align.CENTER))
tire_inner = wheel_loc * Cylinder(WHEEL_R - 2.3, WHEEL_W + 1.0, align=(Align.CENTER, Align.CENTER, Align.CENTER))
scroll_tire = tire_outer - tire_inner

# 滚轮外圈 24 道横向防滑凹槽（批量合并切削更快）
groove_boxes = []
for i in range(24):
    ang = i * (360.0 / 24.0)
    rad = math.radians(ang)
    gy = WHEEL_Y + (WHEEL_R + 0.15) * math.cos(rad)
    gz = WHEEL_Z + (WHEEL_R + 0.15) * math.sin(rad)
    groove_boxes.append(Location((0, gy, gz), (ang, 0, 0)) * Box(WHEEL_W - 1.2, 0.9, 0.95))
scroll_tire = scroll_tire - Compound(groove_boxes)

# 滚轮轻量镂空 6 辐轮毂 (留 0.1mm 间隙防干涉)
hub_rim = (
    wheel_loc * Cylinder(WHEEL_R - 2.4, WHEEL_W - 0.8, align=(Align.CENTER, Align.CENTER, Align.CENTER))
    - wheel_loc * Cylinder(WHEEL_R - 4.0, WHEEL_W + 1.0, align=(Align.CENTER, Align.CENTER, Align.CENTER))
)
hub_center = wheel_loc * Cylinder(3.6, WHEEL_W - 0.4, align=(Align.CENTER, Align.CENTER, Align.CENTER))
scroll_hub = hub_rim.fuse(hub_center)
for i in range(6):
    ang = i * 60.0
    spoke = Location((0, WHEEL_Y, WHEEL_Z), (ang, 0, 0)) * Box(WHEEL_W - 2.0, (WHEEL_R - 2.6) * 2.0, 1.5)
    scroll_hub = scroll_hub.fuse(spoke)

# =============================================================================
# 5. 构建主上壳/掌托后盖 (去除按键、底壳、中岛、分缝及嵌件槽)
# =============================================================================
seam_cut = make_curved_seam_cutter(y_center=14.5, curve_k=0.0115, gap=0.72, z_min=3.8, z_max=48.0)
front_cut_upper = make_curved_front_zone(y_center=14.5, curve_k=0.0115, y_shift=0.0, z0=-1.0, height=52.0)
lower_cut_upper = Location((0, 0, 1.5)) * Box(80.0, 140.0, 5.0)  # Z <= 4.0 (与底壳留 0.2mm 分模线)
bezel_clearance = make_stadium_prism(0.0, 34.0, length=39.6, width=10.8, z0=10.0, height=34.0)

upper_shell = master - lower_cut_upper - front_cut_upper - seam_cut - bezel_clearance - scroll_slot_cut - inner_baffle_cut

# =============================================================================
# 6. 左侧凸出磁吸双侧键 + 右侧平齐磁吸盖板 (GPW 对称模块化核心特色)
#    完全位于上壳侧壁（微笑分缝线后方），线条利落不跨缝
# =============================================================================
sb_front_cfg = (13.2, 20.5, 13.6, 4.6, -9.0)
sb_back_cfg = (-2.2, 22.3, 13.6, 4.6, -3.0)

l_front_cut = make_side_button_cutter(*sb_front_cfg, side_sign=-1.0)
l_back_cut = make_side_button_cutter(*sb_back_cfg, side_sign=-1.0)
l_front_slot = make_side_button_cutter(sb_front_cfg[0], sb_front_cfg[1], sb_front_cfg[2] + 0.7, sb_front_cfg[3] + 0.7, sb_front_cfg[4], side_sign=-1.0)
l_back_slot = make_side_button_cutter(sb_back_cfg[0], sb_back_cfg[1], sb_back_cfg[2] + 0.7, sb_back_cfg[3] + 0.7, sb_back_cfg[4], side_sign=-1.0)

left_side_front = (master_side_outer & l_front_cut) - master_inner_core
left_side_back = (master_side_outer & l_back_cut) - master_inner_core

r_front_cut = make_side_button_cutter(*sb_front_cfg, side_sign=1.0)
r_back_cut = make_side_button_cutter(*sb_back_cfg, side_sign=1.0)
r_front_slot = make_side_button_cutter(sb_front_cfg[0], sb_front_cfg[1], sb_front_cfg[2] + 0.7, sb_front_cfg[3] + 0.7, sb_front_cfg[4], side_sign=1.0)
r_back_slot = make_side_button_cutter(sb_back_cfg[0], sb_back_cfg[1], sb_back_cfg[2] + 0.7, sb_back_cfg[3] + 0.7, sb_back_cfg[4], side_sign=1.0)

right_side_front = (master & r_front_cut) - master_inner_core
right_side_back = (master & r_back_cut) - master_inner_core

# 从上壳与左右按键上切出侧键安装槽（防止前侧键与按键区干涉）
side_slots_all = (l_front_slot.fuse(l_back_slot).fuse(r_front_slot).fuse(r_back_slot)) - master_inner_core
upper_shell = upper_shell - side_slots_all
left_button = left_button - side_slots_all
right_button = right_button - side_slots_all

# =============================================================================
# 7. 背部 G Logo 发光件 & 三颗 DPI 状态灯珠 (贴合鼠背曲面镶嵌)
# =============================================================================
master_logo_top = Location((0, 0, 0.14)) * master
master_logo_bot = Location((0, 0, -0.75)) * master
master_logo_slot_bot = Location((0, 0, -1.00)) * master

g_prism = make_g_logo_prism(y_center=-32.5, radius=6.8, stroke=1.95)
g_prism_slot = make_g_logo_prism(y_center=-32.5, radius=6.95, stroke=2.25)
g_logo = (master_logo_top & g_prism) - master_logo_bot
g_slot = (Location((0, 0, 0.5)) * master & g_prism_slot) - master_logo_slot_bot
upper_shell = upper_shell - g_slot

# 三颗横排 DPI 指示灯 (位于滚轮后方上壳前沿 y = +9.5)
dpi_led_solids = []
for lx in (-3.6, 0.0, 3.6):
    cyl = Location((lx, 9.5, 25.0)) * Cylinder(0.60, 26.0)
    dpi_led_solids.append((master_logo_top & cyl) - master_logo_bot)
    cyl_slot = Location((lx, 9.5, 25.0)) * Cylinder(0.75, 26.0)
    upper_shell = upper_shell - ((Location((0, 0, 0.5)) * master & cyl_slot) - master_logo_slot_bot)
dpi_leds = Compound(dpi_led_solids)

# =============================================================================
# 8. 前端 Micro-USB 金属接口座
# =============================================================================
usb_shell = Location((0, 58.2, 6.0)) * Box(7.4, 3.4, 2.8)
usb_hole = Location((0, 59.0, 6.0)) * Box(6.4, 2.8, 1.8)
usb_tongue = Location((0, 58.4, 6.0)) * Box(5.2, 2.2, 0.55)
usb_port = (usb_shell - usb_hole).fuse(usb_tongue)

# =============================================================================
# 9. 底部精细特征: PTFE 脚贴、Powerplay 圆形仓盖、HERO 传感器、电源拨片、DPI 键
# =============================================================================
# 9.1 PTFE 脚贴 (Z = 0.0 ~ 0.78，紧贴底壳 Z=0.80 无重叠干涉)
skate_front = make_arc_skate(y_arc_center=25.0, r_outer=23.5, r_inner=17.5, ang_start_deg=38, ang_end_deg=142, z0=0.0, thickness=0.78)
skate_rear_l = make_arc_skate(y_arc_center=-27.0, r_outer=24.0, r_inner=18.2, ang_start_deg=205, ang_end_deg=254, z0=0.0, thickness=0.78)
skate_rear_r = make_arc_skate(y_arc_center=-27.0, r_outer=24.0, r_inner=18.2, ang_start_deg=286, ang_end_deg=335, z0=0.0, thickness=0.78)
sensor_ring_out = make_stadium_prism(0.0, 2.0, length=18.0, width=14.0, z0=0.0, height=0.78)
sensor_ring_in = make_stadium_prism(0.0, 2.0, length=13.2, width=9.2, z0=-0.2, height=1.2)
skate_sensor = sensor_ring_out - sensor_ring_in
skates = Compound([skate_front, skate_rear_l, skate_rear_r, skate_sensor])

# 9.2 Powerplay 圆形磁吸仓盖 (彻底切穿底面 Z=-0.5 ~ 2.2，杜绝共面)
puck_slot = Location((0, -28.0, -0.5)) * Cylinder(13.8, 2.7, align=(Align.CENTER, Align.CENTER, Align.MIN))
powerplay_puck = Location((0, -28.0, 0.85)) * Cylinder(13.4, 1.1, align=(Align.CENTER, Align.CENTER, Align.MIN))
puck_dimple = Location((0, -37.5, 0.80)) * Box(5.0, 1.6, 0.45)
powerplay_puck = powerplay_puck - puck_dimple

# 9.3 HERO 光学传感器孔与透镜 (y = +2.0)
sensor_cut = make_stadium_prism(0.0, 2.0, length=9.6, width=6.4, z0=-0.5, height=3.1)
sensor_lens = make_stadium_prism(0.0, 2.0, length=8.8, width=5.6, z0=1.2, height=1.1)

# 9.4 底部电源拨动开关 (x = +12.5, y = +2.0)
sw_slot = make_stadium_prism(12.5, 2.0, length=9.6, width=4.0, z0=-0.5, height=2.8)
power_switch = make_stadium_prism(12.5, 3.6, length=4.2, width=3.2, z0=0.75, height=1.2)
power_indicator = make_stadium_prism(12.5, -0.8, length=2.2, width=2.4, z0=1.1, height=0.5)

# 9.5 底部 DPI 切换键 (x = -12.5, y = +2.0)
dpi_btn_slot = Location((-12.5, 2.0, -0.5)) * Cylinder(2.5, 2.8, align=(Align.CENTER, Align.CENTER, Align.MIN))
dpi_button = Location((-12.5, 2.0, 0.72)) * Cylinder(2.15, 1.2, align=(Align.CENTER, Align.CENTER, Align.MIN))

bottom_chassis = bottom_chassis - puck_slot - sensor_cut - sw_slot - dpi_btn_slot

# =============================================================================
# 10. 发布实体到 EasyCAD 工作台 (高质感炭黑分层配色，凸显曲面与分缝层次)
# =============================================================================
show("upper_shell", upper_shell, "上壳掌托", "#30343c")
show("left_button", left_button, "左主按键", "#393e48")
show("right_button", right_button, "右主按键", "#393e48")
show("bottom_chassis", bottom_chassis, "底壳中框", "#23262c")
show("scroll_bezel", scroll_bezel, "滚轮中岛亮黑条", "#181a1f")

show("scroll_tire", scroll_tire, "滚轮防滑橡胶圈", "#22252b", group="滚轮组件")
show("scroll_hub", scroll_hub, "滚轮轻量镂空轮毂", "#666e7c", group="滚轮组件")

show("left_side_front", left_side_front, "左前侧键", "#464c58", group="磁吸侧键")
show("left_side_back", left_side_back, "左后侧键", "#464c58", group="磁吸侧键")
show("right_side_front", right_side_front, "右前磁吸盖板", "#343942", group="磁吸侧键")
show("right_side_back", right_side_back, "右后磁吸盖板", "#343942", group="磁吸侧键")

show("g_logo", g_logo, "背部 G Logo 发光件", "#00d2ff", group="灯效标识")
show("dpi_leds", dpi_leds, "DPI 指示灯", "#00d2ff", group="灯效标识")
show("usb_port", usb_port, "Micro-USB 充电口", "#a6b0bc")

show("skates", skates, "PTFE 特氟龙脚贴", "#525864", group="底部组件")
show("powerplay_puck", powerplay_puck, "Powerplay 磁吸仓盖", "#2a2e36", group="底部组件")
show("sensor_lens", sensor_lens, "HERO 传感器光学窗", "#0c1017", group="底部组件")
show("power_switch", power_switch, "底部电源拨片", "#474d59", group="底部组件")
show("power_indicator", power_indicator, "电源开启色标", "#00d2ff", group="底部组件")
show("dpi_button", dpi_button, "底部 DPI 切换键", "#474d59", group="底部组件")
