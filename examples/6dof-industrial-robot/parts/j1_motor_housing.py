"""J1 AC Servo Motor Housing (mounted below J1 reducer inside base bore)."""
import build123d as b3d


def build():
    r_flange = J1_MOTOR_OD / 2.0  # 44.0
    r_body = r_flange - 3.5          # 40.5
    total_l = J1_MOTOR_L          # 78.0

    # Front mounting flange (z = 0..8)
    flange = b3d.Cylinder(
        r_flange, 8.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    # Main stator cylinder (z = 8..60)
    stator = b3d.Pos(0.0, 0.0, 8.0) * b3d.Cylinder(
        r_body, 52.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    # Circumferential cooling ribs
    shape = flange + stator
    for z_fin in (16.0, 26.0, 36.0, 46.0, 54.0):
        fin = b3d.Pos(0.0, 0.0, z_fin) * b3d.Cylinder(
            r_flange - 0.5, 3.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape + fin

    # Rear brake & encoder cap (z = 60..78)
    cap = b3d.Pos(0.0, 0.0, 60.0) * b3d.Cylinder(
        r_body - 4.0, total_l - 60.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    cap = b3d.chamfer(cap.edges().filter_by(b3d.GeomType.CIRCLE).sort_by(b3d.Axis.Z)[-1:], 2.5)
    shape = shape + cap

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j1_motor_housing",
        shape,
        connectors=connectors,
        material="cast_iron",
        color=COL_MOTOR_DARK,
    )
