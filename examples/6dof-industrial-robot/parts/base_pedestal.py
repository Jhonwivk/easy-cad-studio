"""Fixed Cast-Iron Base Pedestal (01_固定底座组件)."""
import math
import build123d as b3d


def build():
    # 1. Bottom circular mounting flange
    flange = b3d.Cylinder(
        BASE_FLANGE_R,
        BASE_FLANGE_H,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )

    # 4 outer anchor mounting ear lugs
    for ang in BASE_BOLT_ANGLES_DEG:
        bx, by = polar_xy(BASE_BOLT_PCD_R, ang)
        lug = b3d.Pos(bx, by, 0.0) * b3d.Cylinder(
            24.0,
            BASE_FLANGE_H,
            align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
        )
        flange = flange + lug

    # 2. Tapered pedestal column (Z = 24 .. 124)
    col_h = 100.0
    column = b3d.Pos(0.0, 0.0, BASE_FLANGE_H) * b3d.Cone(
        104.0,
        90.0,
        col_h,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )

    # 3. Top mounting flange (Z = 124 .. 140)
    top_flange = b3d.Pos(0.0, 0.0, 124.0) * b3d.Cylinder(
        98.0,
        16.0,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )

    # 4. 4 radial stiffening ribs at 0, 90, 180, 270 deg
    rib_pts = [
        (78.0, BASE_FLANGE_H - 1.0),
        (128.0, BASE_FLANGE_H - 1.0),
        (122.0, BASE_FLANGE_H + 14.0),
        (94.0, 125.0),
        (78.0, 125.0),
    ]
    rib_face = b3d.Plane.XZ * b3d.make_face(b3d.Polygon(*rib_pts))
    rib_base = b3d.extrude(rib_face, 8.0, both=True)

    shape = flange + column + top_flange
    for ang in (0.0, 90.0, 180.0, 270.0):
        shape = shape + (b3d.Rot(0.0, 0.0, ang) * rib_base)

    # 5. Rear cable junction box on -X side (X = -126 .. -80, Y = -42 .. 42, Z = 36 .. 114)
    rear_box = b3d.Pos(-103.0, 0.0, 75.0) * b3d.Box(46.0, 84.0, 78.0)
    shape = shape + rear_box

    # 6. Inner J1 motor recess bore (Z = 52 .. 142, R = 58)
    motor_bore = b3d.Pos(0.0, 0.0, 52.0) * b3d.Cylinder(
        BASE_BORE_R,
        92.0,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )
    shape = shape - motor_bore

    # 7. Side inspection windows along Y (allows visual inspection of J1 motor inside)
    win_slot = (
        b3d.Plane.XZ.offset(-120.0)
        * b3d.Pos(0.0, 82.0)
        * b3d.SlotOverall(54.0, 44.0)
    )
    win_cut = b3d.extrude(win_slot, 240.0)
    shape = shape - win_cut

    # 8. 4 anchor bolt clearance holes (Ø13.0) through base lugs
    for ang in BASE_BOLT_ANGLES_DEG:
        bx, by = polar_xy(BASE_BOLT_PCD_R, ang)
        hole = b3d.Pos(bx, by, -1.0) * b3d.Cylinder(
            BASE_BOLT_HOLE_D / 2.0,
            BASE_FLANGE_H + 4.0,
            align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
        )
        shape = shape - hole

    # Subtle top-edge chamfer on top flange
    top_edges = (
        shape.edges()
        .filter_by(b3d.GeomType.CIRCLE)
        .filter_by(lambda e: abs(e.center().Z - BASE_TOP_Z) < 0.5 and e.radius > 90.0)
    )
    if top_edges:
        shape = b3d.chamfer(top_edges, 2.0)

    connectors = {
        "j1_mount": Connector((0.0, 0.0, BASE_TOP_Z), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "rear_box": Connector((BASE_REAR_BOX_X, 0.0, 75.0), (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    }
    for idx, ang in enumerate(BASE_BOLT_ANGLES_DEG, start=1):
        bx, by = polar_xy(BASE_BOLT_PCD_R, ang)
        connectors[f"anchor_{idx}"] = Connector(
            (bx, by, BASE_FLANGE_H), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        )

    return define_part(
        "base_pedestal",
        shape,
        connectors=connectors,
        material="cast_iron",
        color=COL_CAST_DARK,
    )
