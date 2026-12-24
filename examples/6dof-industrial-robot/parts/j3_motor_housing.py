"""J3 Elbow AC Servo Motor Housing (03_J2大臂组件)."""
import build123d as b3d


def build():
    r_flange = J3_MOTOR_OD / 2.0  # 39.0
    r_body = r_flange - 3.5          # 35.5
    length = J3_MOTOR_L           # 82.0

    flange = b3d.Box(
        74.0, 74.0, 9.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    flange = b3d.chamfer(flange.edges().filter_by(b3d.Axis.Z), 10.0)

    stator = b3d.Pos(0.0, 0.0, 9.0) * b3d.Cylinder(
        r_body, 55.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = flange + stator
    for z_fin in (17.0, 26.0, 35.0, 44.0, 53.0):
        fin = b3d.Pos(0.0, 0.0, z_fin) * b3d.Cylinder(
            r_flange - 0.8, 2.8, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape + fin

    cap = b3d.Pos(0.0, 0.0, 64.0) * b3d.Cylinder(
        r_body - 3.5, length - 64.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    cap = b3d.chamfer(cap.edges().filter_by(b3d.GeomType.CIRCLE).sort_by(b3d.Axis.Z)[-1:], 2.5)
    shape = shape + cap

    tbox = b3d.Pos(0.0, r_body - 2.0, 38.0) * b3d.Box(20.0, 16.0, 24.0)
    shape = shape + tbox

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j3_motor_housing",
        shape,
        connectors=connectors,
        material="cast_iron",
        color=COL_MOTOR_DARK,
    )
