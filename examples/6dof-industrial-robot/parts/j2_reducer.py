"""J2 RV Cycloidal Reducer Housing (02_J1旋转腰座组件)."""
import build123d as b3d


def build():
    r_out = J2_RED_OD / 2.0  # 62.0
    length = J2_RED_L        # 30.0

    flange = b3d.Cylinder(
        r_out, 10.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    mid = b3d.Pos(0.0, 0.0, 10.0) * b3d.Cylinder(
        r_out - 4.0, 12.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    out_ring = b3d.Pos(0.0, 0.0, 22.0) * b3d.Cylinder(
        r_out - 8.0, length - 22.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = flange + mid + out_ring

    # 12 radial precision flutes around mid drum
    for i in range(12):
        gx, gy = polar_xy(r_out - 3.0, i * 30.0)
        flute = b3d.Pos(gx, gy, 11.0) * b3d.Cylinder(
            2.8, 10.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape - flute

    # Central hollow bore
    bore = b3d.Pos(0.0, 0.0, -1.0) * b3d.Cylinder(
        26.0, length + 2.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = shape - bore

    connectors = {
        "base": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "output": Connector((0.0, 0.0, length), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j2_reducer",
        shape,
        connectors=connectors,
        material="steel",
        color=COL_REDUCER,
    )
