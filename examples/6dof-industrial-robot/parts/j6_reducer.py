"""J6 Miniature Harmonic Reducer Housing (05_三轴手腕组件)."""
import build123d as b3d


def build():
    r_out = J6_RED_OD / 2.0  # 27.0
    length = J6_RED_L        # 16.0

    # Built along +X (matching wrist/tool axis directly)
    flange = (
        b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(r_out, 6.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )
    mid = (
        b3d.Pos(6.0, 0.0, 0.0)
        * b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(r_out - 2.0, length - 6.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )
    shape = flange + mid

    bore = (
        b3d.Pos(-1.0, 0.0, 0.0)
        * b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(11.0, length + 2.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )
    shape = shape - bore

    connectors = {
        "base": Connector((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        "output": Connector((length, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    }
    return define_part(
        "j6_reducer",
        shape,
        connectors=connectors,
        material="steel",
        color=COL_REDUCER,
    )
