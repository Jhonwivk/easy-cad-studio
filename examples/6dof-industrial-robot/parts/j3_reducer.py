"""J3 RV Cycloidal Reducer Housing (03_J2大臂组件)."""
import build123d as b3d


def build():
    r_out = J3_RED_OD / 2.0  # 50.0
    length = J3_RED_L        # 26.0

    flange = b3d.Cylinder(
        r_out, 8.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    mid = b3d.Pos(0.0, 0.0, 8.0) * b3d.Cylinder(
        r_out - 3.5, 11.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    out_ring = b3d.Pos(0.0, 0.0, 19.0) * b3d.Cylinder(
        r_out - 7.0, length - 19.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = flange + mid + out_ring

    for i in range(10):
        gx, gy = polar_xy(r_out - 2.5, i * 36.0)
        flute = b3d.Pos(gx, gy, 9.0) * b3d.Cylinder(
            2.4, 9.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape - flute

    bore = b3d.Pos(0.0, 0.0, -1.0) * b3d.Cylinder(
        22.0, length + 2.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = shape - bore

    connectors = {
        "base": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "output": Connector((0.0, 0.0, length), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j3_reducer",
        shape,
        connectors=connectors,
        material="steel",
        color=COL_REDUCER,
    )
