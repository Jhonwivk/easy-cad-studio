"""J4 Harmonic Drive Reducer Housing (04_J3小臂组件)."""
import build123d as b3d


def build():
    r_out = J4_RED_OD / 2.0  # 41.0
    length = J4_RED_L        # 32.0

    flange = b3d.Cylinder(
        r_out, 10.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    mid = b3d.Pos(0.0, 0.0, 10.0) * b3d.Cylinder(
        r_out - 3.0, 14.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    out_ring = b3d.Pos(0.0, 0.0, 24.0) * b3d.Cylinder(
        r_out - 5.0, length - 24.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = flange + mid + out_ring

    for i in range(10):
        gx, gy = polar_xy(r_out - 2.0, i * 36.0)
        flute = b3d.Pos(gx, gy, 11.0) * b3d.Cylinder(
            2.2, 12.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape - flute

    bore = b3d.Pos(0.0, 0.0, -1.0) * b3d.Cylinder(
        16.0, length + 2.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = shape - bore

    connectors = {
        "base": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "output": Connector((0.0, 0.0, length), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j4_reducer",
        shape,
        connectors=connectors,
        material="steel",
        color=COL_REDUCER,
    )
