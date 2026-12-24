"""J4 Inline Rear AC Servo Motor Housing (04_J3小臂组件)."""
import build123d as b3d


def build():
    r_flange = J4_MOTOR_OD / 2.0  # 34.0
    r_body = r_flange - 3.0          # 31.0
    length = J4_MOTOR_L           # 74.0

    flange = b3d.Box(
        64.0, 64.0, 8.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    flange = b3d.chamfer(flange.edges().filter_by(b3d.Axis.Z), 8.0)

    stator = b3d.Pos(0.0, 0.0, 8.0) * b3d.Cylinder(
        r_body, 48.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = flange + stator
    for z_fin in (16.0, 25.0, 34.0, 43.0, 51.0):
        fin = b3d.Pos(0.0, 0.0, z_fin) * b3d.Cylinder(
            r_flange - 0.8, 2.5, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape + fin

    cap = b3d.Pos(0.0, 0.0, 56.0) * b3d.Cylinder(
        r_body - 3.0, length - 56.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    cap = b3d.chamfer(cap.edges().filter_by(b3d.GeomType.CIRCLE).sort_by(b3d.Axis.Z)[-1:], 2.5)
    shape = shape + cap

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j4_motor_housing",
        shape,
        connectors=connectors,
        material="cast_iron",
        color=COL_MOTOR_DARK,
    )
