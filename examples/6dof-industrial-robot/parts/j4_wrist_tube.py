"""J4 Rotating Wrist Forearm Tube & J5 Clevis Fork (05_三轴手腕组件)."""
import build123d as b3d


def _extrude_xz_y(face_xy: b3d.Face, y_min: float, y_max: float) -> b3d.Shape:
    solid_xy = b3d.extrude(b3d.Plane.XY.offset(-y_max) * face_xy, y_max - y_min)
    return b3d.Rot(90.0, 0.0, 0.0) * solid_xy


def build():
    x_j5 = J4_TUBE_TO_J5             # 233.0
    x_throat = J5_CLEVIS_THROAT_X_LOCAL  # 186.0
    y_in = J5_CLEVIS_INNER_Y         # 32.0
    y_out = J5_CLEVIS_OUTER_Y        # 50.0

    # 1. Rear mounting flange (X = 0..14, R = 40)
    flange = (
        b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(40.0, 14.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )

    # 2. Tapered cylindrical forearm wrist tube (X = 14..168, R = 37 -> 30)
    tube = (
        b3d.Pos(14.0, 0.0, 0.0)
        * b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cone(37.0, 30.0, 154.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )

    # 3. Clevis yoke shoulder block flaring from tube (X = 158..186, Y = -50..+50, Z = -28..+28)
    yoke_pts = [
        (158.0, -30.0),
        (x_throat, -y_out),
        (x_throat, y_out),
        (158.0, 30.0),
    ]
    yoke_xy = b3d.make_face(b3d.Polygon(*yoke_pts))
    yoke_base = b3d.extrude(b3d.Plane.XY.offset(-27.0) * yoke_xy, 54.0)

    # 4. Left (+Y) and Right (-Y) clevis cheeks (X = 186..233 + rounded R=28 boss at J5)
    cheek_pts = [
        (x_throat - 2.0, -27.0),
        (x_j5, -27.0),
        (x_j5, 27.0),
        (x_throat - 2.0, 27.0),
    ]
    cheek_profile = b3d.make_face(b3d.Polygon(*cheek_pts)) + (
        b3d.Pos(x_j5, 0.0) * b3d.Circle(28.0)
    )
    cheek_neg = _extrude_xz_y(cheek_profile, -y_out, -y_in)
    cheek_pos = _extrude_xz_y(cheek_profile, y_in, y_out)

    shape = flange + tube + yoke_base + cheek_neg + cheek_pos

    # 5. Internal hollow cable bore along tube (X = -1..180, R = 16)
    tube_bore = (
        b3d.Pos(-1.0, 0.0, 0.0)
        * b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(16.0, 180.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )
    shape = shape - tube_bore

    # 6. Coaxial J5 pivot bores through both clevis cheeks (R = 14)
    j5_bore = (
        b3d.Pos(x_j5, 0.0, 0.0)
        * b3d.Rot(90.0, 0.0, 0.0)
        * b3d.Cylinder(14.0, 120.0)
    )
    shape = shape - j5_bore

    connectors = {
        "j4_mount": Connector((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        "j5_red_mount": Connector((x_j5, -y_out, 0.0), (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
        "j5_cap_mount": Connector((x_j5, y_out, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
        "j5_pivot": Connector((x_j5, -y_in, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j4_wrist_tube",
        shape,
        connectors=connectors,
        material="aluminum",
        color=COL_ARM_ORANGE,
    )
