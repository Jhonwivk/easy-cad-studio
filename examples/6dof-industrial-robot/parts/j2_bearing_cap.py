"""J2 Idle-Side CNC Bearing End Cap (02_J1旋转腰座组件)."""
import build123d as b3d


def build():
    r_out = J2_CAP_OD / 2.0  # 49.0
    length = J2_CAP_L        # 18.0

    # Outer bolted flange (z = 0..8)
    flange = b3d.Cylinder(
        r_out, 8.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    # Central bearing preload dome (z = 8..18)
    boss = b3d.Pos(0.0, 0.0, 8.0) * b3d.Cylinder(
        34.0, length - 8.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    boss = b3d.chamfer(boss.edges().filter_by(b3d.GeomType.CIRCLE).sort_by(b3d.Axis.Z)[-1:], 2.5)
    shape = flange + boss

    # 6 bolt counterbore pockets around perimeter
    for i in range(6):
        bx, by = polar_xy(41.5, i * 60.0)
        pocket = b3d.Pos(bx, by, 4.0) * b3d.Cylinder(
            3.6, 6.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape - pocket

    # Center inspection grease-nipple dimple
    center_dimple = b3d.Pos(0.0, 0.0, length - 4.0) * b3d.Cylinder(
        8.0, 6.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = shape - center_dimple

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j2_bearing_cap",
        shape,
        connectors=connectors,
        material="aluminum",
        color=COL_ALU_RAW,
    )
