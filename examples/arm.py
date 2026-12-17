"""Example lower control arm. All dimensions are illustrative, in mm.
Adjust the web, relief and seats independently. Production fits and loads are outside this fixture.
"""

import math

from build123d import Cone, Cylinder, Edge, Face, Plane, Pos, Rot, Solid, Vector, Wire, fillet

PARAMS = {
    "front_d": {"value": 43, "min": 41, "max": 45, "step": 0.5, "unit": "mm"},
    "rear_d": {"value": 61, "min": 58, "max": 64, "step": 0.5, "unit": "mm"},
    "damper_d": {"value": 38, "min": 36, "max": 40, "step": 0.5, "unit": "mm"},
    "joint_d": {"value": 40, "min": 38, "max": 42, "step": 0.5, "unit": "mm"},
    "web": {"value": 8, "min": 6, "max": 10, "step": 0.5, "unit": "mm"},
    "relief_d": {"value": 21, "min": 18, "max": 24, "step": 0.5, "unit": "mm"},
    "link_d": {"value": 10.5, "min": 9, "max": 12, "step": 0.5, "unit": "mm"},
}


def outline(start, project, segments):
    edges = []
    a = start
    for s in segments:
        pts = [project(*pt) for pt in (a, *s)]
        if len(pts) == 2:
            edges.append(Edge.make_line(*pts))
        elif len(pts) == 3:
            edges.append(Edge.make_three_point_arc(*pts))
        else:
            edges.append(Edge.make_bezier(*pts))
        a = s[-1]
    return Face(Wire(edges))


def plan(z, spread):
    # Tangencies at the two vertical eyes.
    R = 38 + spread
    r = math.sqrt(38**2 - 20**2)
    t = math.sqrt(38**2 - 18**2)
    b = math.sqrt(27**2 - 15**2)
    start = (-150 + r * R / 38, -20 * R / 38)
    tail = (-150 + 18 * R / 38, t * R / 38)
    return outline(
        start,
        lambda x, y: (x, y, z),
        [
            [(start[0] + 12, start[1] + 12 * r / 20), (-25, -7 - 1.4 * spread), (64, 51 - 1.4 * spread)],
            [(64 + 89 * 0.37, 51 + 58 * 0.37 - 1.4 * spread), (128, 57), (128, 26)],
            [(128, -32)],
            [(172, -32)],
            [(172, 30)],
            [(172, 90), (164.5 + 3 * spread, 149), (157, 183.25), (157, 211)],
            [(157, 274)],
            [(157, 286), (134 + b - 6, 298 - 6 * b / 15), (134 + b, 298)],
            [(134, 340), (134 - b, 298)],
            [(134 - b + 6, 298 - 6 * b / 15), (111, 286), (111, 274)],
            [(111, 211)],
            [(111, 188), (102 - spread, 167.2 + spread), (92 - spread, 155 + spread)],
            [(42 - spread, 94 + spread), (tail[0] + 30, tail[1] - 30 * 18 / t), tail],
            [(-150 - R, 0), start],
        ],
    )


def elevation():
    # The forged arches run across the entire width of each horizontal eye.
    f = math.sqrt(28**2 - 14**2)
    d = math.sqrt(26**2 - 14**2)
    return outline(
        (14, -f),
        lambda y, z: (-205, y, z),
        [
            [(-28, 0), (14, f)],
            [(14 + f * 0.4, f - 5.6), (35, 16), (49, 16)],
            [(200, 16)],
            [(216, 16), (231 - d * 0.36, d - 14 * 0.36), (231, d)],
            [(245, 26), (259, d)],
            [(259 + d * 0.5, d - 14 * 0.5), (279, 13), (287, 13)],
            [(347, 13)],
            [(347, -9)],
            [(287, -9)],
            [(278, -9), (259 + d * 0.5, -d + 14 * 0.5), (259, -d)],
            [(245, -26), (231, -d)],
            [(231 - d * 0.36, -d + 14 * 0.36), (216, -16), (200, -16)],
            [(49, -16)],
            [(35, -16), (14 + f * 0.4, -f + 5.6), (14, -f)],
        ],
    )


def web_section(z, s):
    # Positive s opens the die towards the rim. Shared displacements at
    # adjacent Bezier handles keep the web boundary tangent at each join.
    start = (-77 + 0.2 * s, 13 - s)
    return outline(
        start,
        lambda x, y: (x, y, z),
        [
            [(-23 + 0.2 * s, 24 - s), (10 + 0.55 * s, 34 - 0.85 * s), (60 + 0.55 * s, 68 - 0.85 * s)],
            [
                (97.5 + 0.55 * s, 93.5 - 0.85 * s),
                (121 - 0.5 * s, 72 - 0.9 * s),
                (136 - 0.5 * s, 62 - 0.9 * s),
            ],
            [(146.5 - 0.5 * s, 55 - 0.9 * s), (156 + s, 59 + 0.1 * s), (155 + s, 76 + 0.1 * s)],
            [(154 + s, 93 + 0.1 * s), (151 + s, 121 + 0.25 * s), (146 + s, 142 + 0.25 * s)],
            [(141 + s, 163 + 0.25 * s), (123.2 - 0.75 * s, 166.2 + 0.7 * s), (106 - 0.75 * s, 147 + 0.7 * s)],
            [(63 - 0.75 * s, 99 + 0.7 * s), (-18 - 0.35 * s, 51 + s), (-81 - 0.35 * s, 29 + s)],
            [(-91.08 - 1.61 * s, 25.48 + 0.56 * s), (-88.88 - 1.15 * s, 10.58 - 1.275 * s), start],
        ],
    ).outer_wire()


def web_tool(z):
    tool = Solid.make_loft([web_section(z, -1.4), web_section(z + 22, 3.0)], ruled=True)
    return tool.fillet(6, [e for e in tool.edges() if abs(e.center().Z - z) < 0.001])


def tab_tool():
    face = outline(
        (70, 170),
        lambda x, y: (x, y, 6),
        [
            [(125, 170)],
            [(125 + 17 / math.sqrt(2), 187 - 17 / math.sqrt(2)), (142, 187)],
            [(142, 188)],
            [(125 + 17 / math.sqrt(2), 188 + 17 / math.sqrt(2)), (125, 205)],
            [(70, 205)],
            [(70, 170)],
        ],
    )
    tool = Solid.extrude(face, (0, 0, 35))
    return tool.fillet(4.5, [e for e in tool.edges() if abs(e.center().Z - 6) < 0.001])


def build(p):
    # Narrow trimming land about the XY split, drafted flanks above and below.
    stations = [plan(z, s).outer_wire() for z, s in [(-35, -2.25), (-1, 1.15), (1, 1.15), (35, -2.25)]]
    blank = Solid.make_loft(stations, ruled=True).clean()
    stock = Solid.extrude(elevation(), (400, 0, 0))
    # Divide inside the open throat so only the front limb has the barrel.
    envelope = stock.intersect(Solid.make_box(400, 400, 80, Plane((-205, 49, -40))))
    front = stock.intersect(Solid.make_box(100, 120, 80, Plane((95, -60, -40))))
    heel = Solid.make_box(300, 104, 32, Plane((-205, -55, -16)))
    (upper,) = envelope
    (barrel,) = front
    (body,) = blank.intersect(upper.fuse(barrel, heel).clean())
    # Continuous die edge around the shoulders and both faces.
    edges = [e for e in body.edges() if abs(e.center().Z) > 15.9 and e.length > 140]
    body = body.fillet(4.5, edges)
    pocket = web_tool(p["web"] / 2)
    body = body.cut(pocket, pocket.mirror(Plane.XY))
    rims = [
        e
        for e in body.edges()
        if abs(abs(e.center().Z) - 16) < 0.001
        and (e.start_point().X + 77) ** 2 + (e.start_point().Y - 13) ** 2 < 9
    ]
    body = body.fillet(5.5, rims)
    tab = tab_tool()
    body = body.cut(tab, tab.mirror(Plane.XY))
    lips = [
        e
        for e in body.edges()
        if abs(abs(e.center().Z) - 16) < 0.001
        and abs(e.center().X - 142) < 0.01
        and abs(e.center().Y - 187.5) < 0.01
    ]
    body = body.fillet(2.5, lips)
    # Machine the seats after forming. Break both edges of each bore 0.9 x 45 deg.
    for x, y, z, diam, axis, width in [
        (150, 0, 0, p["front_d"], (1, 0, 0), 44),
        (-150, 0, 0, p["rear_d"], (0, 0, 1), 32),
        (134, 245, 0, p["damper_d"], (1, 0, 0), 46),
        (134, 313, 2, p["joint_d"], (0, 0, 1), 22),
        (121, 119, 0, p["relief_d"], (0, 0, 1), p["web"]),
        (123, 187.5, 0, p["link_d"], (0, 0, 1), 12),
    ]:
        c = Vector(x, y, z)
        n = Vector(axis)
        radius = diam / 2
        body = body.cut(Solid.make_cylinder(radius, width + 6, Plane(c - n * (width / 2 + 3), z_dir=n)))
        for sign in [-1, 1]:
            end = Plane(c + n * sign * (width / 2 - 0.9), z_dir=n * sign)
            body = body.cut(Solid.make_cone(radius, radius + 2, 2, end))
    body.label = "Lower control arm"
    return body


# Concept assembly. Positive Z is up, XY in the plane of the arm.


p = {k: v["value"] for k, v in PARAMS.items()}
show("arm", build(p), "下控制臂本体", "#91a4b4")


def ring(outer, inner, length, rounding=0.7):
    return fillet((Cylinder(outer, length) - Cylinder(inner, length + 4)).edges(), rounding)


def bushing(key, name, station, outer, half_length):
    rubber = ring(outer - 0.12, 11, 2 * half_length, 1.5)
    liner = ring(10.96, 6.2, 2 * half_length + 7, 0.5)
    show(key, station * rubber, name + "衬套", "#303c4a")
    show(key + "_liner", station * liner, name + "内管", "#c9d2db")


bushing("front", "前安装", Pos(150, 0, 0) * Rot(0, 90, 0), p["front_d"] / 2, 24)
bushing("rear", "后安装", Pos(-150, 0, 0), p["rear_d"] / 2, 19)
bushing("damper", "减振器", Pos(134, 245, 0) * Rot(0, 90, 0), p["damper_d"] / 2, 25)
mount = Pos(134, 313, 0)
seat = ring(19.88, 15.3, 28, 0.6).moved(Pos(0, 0, 1))
seat += Pos(0, 0, 16) * ring(23, 15.3, 4, 0.6)
show("socket", mount * seat, "球销座圈", "#e39039")
boot = ring(15.16, 9.6, 32).moved(Pos(0, 0, 2)) + Pos(0, 0, 21) * ring(20, 9.6, 7)
boot += Pos(0, 0, 26) * ring(17, 9.6, 4)
show("boot", mount * boot, "球销防尘套", "#263342")
pin = (
    Cylinder(9.45, 45).moved(Pos(0, 0, 10))
    + Pos(0, 0, 40) * Cone(9.45, 7.5, 16)
    + Pos(0, 0, 55) * Cylinder(6.5, 15)
)
pin += Pos(0, 0, -13) * Cylinder(14, 4)
show("pin", mount * pin, "球头销", "#b1bec7")
