"""J5 Wrist Bearing End Cap (05_三轴手腕组件)."""
import build123d as b3d


def build():
    r_out = J5_CAP_OD / 2.0  # 26.0
    length = J5_CAP_L        # 14.0

    flange = b3d.Cylinder(
        r_out, 5.5, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    boss = b3d.Pos(0.0, 0.0, 5.5) * b3d.Cylinder(
        18.0, length - 5.5, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    boss = b3d.chamfer(boss.edges().filter_by(b3d.GeomType.CIRCLE).sort_by(b3d.Axis.Z)[-1:], 1.8)
    shape = flange + boss

    for i in range(6):
        bx, by = polar_xy(21.5, i * 60.0)
        pocket = b3d.Pos(bx, by, 2.5) * b3d.Cylinder(
            2.2, 4.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape - pocket

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j5_bearing_cap",
        shape,
        connectors=connectors,
        material="aluminum",
        color=COL_ALU_RAW,
    )
