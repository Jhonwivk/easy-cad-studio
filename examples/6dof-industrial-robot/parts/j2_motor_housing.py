"""J2 Shoulder AC Servo Motor Housing (02_J1旋转腰座组件)."""
import build123d as b3d


def build():
    r_flange = J2_MOTOR_OD / 2.0  # 45.0
    r_body = r_flange - 4.0          # 41.0
    length = J2_MOTOR_L           # 90.0

    # Square-chamfered industrial servo mounting flange (z = 0..10)
    flange = b3d.Box(
        86.0, 86.0, 10.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    flange = b3d.chamfer(flange.edges().filter_by(b3d.Axis.Z), 12.0)

    # Stator body (z = 10..70)
    stator = b3d.Pos(0.0, 0.0, 10.0) * b3d.Cylinder(
        r_body, 60.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )

    shape = flange + stator
    # Cooling fins
    for z_fin in (18.0, 28.0, 38.0, 48.0, 58.0):
        fin = b3d.Pos(0.0, 0.0, z_fin) * b3d.Cylinder(
            r_flange - 1.0, 3.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape + fin

    # Rear brake & encoder cap (z = 70..90)
    cap = b3d.Pos(0.0, 0.0, 70.0) * b3d.Cylinder(
        r_body - 4.0, length - 70.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    cap = b3d.chamfer(cap.edges().filter_by(b3d.GeomType.CIRCLE).sort_by(b3d.Axis.Z)[-1:], 3.0)
    shape = shape + cap

    # Side power/encoder connector junction boss on +Y_local (+Z_world)
    tbox = b3d.Pos(0.0, r_body - 2.0, 44.0) * b3d.Box(24.0, 18.0, 28.0)
    shape = shape + tbox

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j2_motor_housing",
        shape,
        connectors=connectors,
        material="cast_iron",
        color=COL_MOTOR_DARK,
    )
