"""J2 Main Arm Side Harness Cover Plate (03_J2大臂组件)."""
import build123d as b3d


def build():
    # Local X = arm X (-28..28), Local Y = arm Z (-68..68), Local Z = outward thickness (0..6)
    plate = b3d.Box(
        54.0,
        136.0,
        6.0,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )
    plate = b3d.chamfer(plate.edges().filter_by(b3d.Axis.Z), 6.0)
    top_edges = plate.edges().filter_by(lambda e: abs(e.center().Z - 6.0) < 0.5)
    plate = b3d.chamfer(top_edges, 1.8)

    # Decorative recessed industrial accent groove
    groove = b3d.Pos(0.0, 0.0, 4.5) * b3d.Box(
        18.0, 92.0, 3.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = plate - groove

    # 4 corner mounting fastener bosses
    for sx in (-19.0, 19.0):
        for sy in (-56.0, 56.0):
            boss = b3d.Pos(sx, sy, 6.0) * b3d.Cylinder(
                2.5, 1.5, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
            )
            shape = shape + boss

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j2_arm_cover",
        shape,
        connectors=connectors,
        material="abs",
        color=COL_COVER_POLY,
    )
