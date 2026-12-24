"""J3 Blind-Side CNC Bearing End Cap (04_J3小臂组件)."""
import build123d as b3d


def build():
    r_out = J3_CAP_OD / 2.0  # 40.0
    length = J3_CAP_L        # 14.0

    flange = b3d.Cylinder(
        r_out, 6.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    boss = b3d.Pos(0.0, 0.0, 6.0) * b3d.Cylinder(
        28.0, length - 6.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    boss = b3d.chamfer(boss.edges().filter_by(b3d.GeomType.CIRCLE).sort_by(b3d.Axis.Z)[-1:], 2.0)
    shape = flange + boss

    for i in range(6):
        bx, by = polar_xy(33.5, i * 60.0)
        pocket = b3d.Pos(bx, by, 3.0) * b3d.Cylinder(
            3.0, 5.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape - pocket

    dimple = b3d.Pos(0.0, 0.0, length - 3.5) * b3d.Cylinder(
        6.5, 5.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = shape - dimple

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j3_bearing_cap",
        shape,
        connectors=connectors,
        material="aluminum",
        color=COL_ALU_RAW,
    )
