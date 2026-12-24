"""J5 Harmonic Drive Reducer Housing (05_三轴手腕组件)."""
import build123d as b3d


def build():
    r_out = J5_RED_OD / 2.0  # 28.0
    length = J5_RED_L        # 22.0

    flange = b3d.Cylinder(
        r_out, 6.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    body = b3d.Pos(0.0, 0.0, 6.0) * b3d.Cylinder(
        r_out - 2.5, 11.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    cap = b3d.Pos(0.0, 0.0, 17.0) * b3d.Cylinder(
        r_out - 5.0, length - 17.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    cap = b3d.chamfer(cap.edges().filter_by(b3d.GeomType.CIRCLE).sort_by(b3d.Axis.Z)[-1:], 1.5)
    shape = flange + body + cap

    for i in range(8):
        gx, gy = polar_xy(r_out - 1.8, i * 45.0)
        flute = b3d.Pos(gx, gy, 7.0) * b3d.Cylinder(
            1.6, 9.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape - flute

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j5_reducer",
        shape,
        connectors=connectors,
        material="steel",
        color=COL_REDUCER,
    )
