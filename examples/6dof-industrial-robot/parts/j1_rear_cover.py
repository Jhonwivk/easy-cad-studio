"""J1 Waist Rear Service & Dust Cover (02_J1旋转腰座组件)."""
import build123d as b3d


def build():
    # Local z = 0..10 (mounts flush on rear face X = -66, extends along -X)
    # Local X aligns with +Z_world, local Y aligns with +Y_world
    body = b3d.Box(
        42.0,
        74.0,
        10.0,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )
    top_edges = body.edges().filter_by(lambda e: abs(e.center().Z - 10.0) < 0.5)
    body = b3d.chamfer(top_edges, 2.5)

    # Molded cooling louver grooves on outer face
    shape = body
    for sx in (-10.0, 0.0, 10.0):
        slot = b3d.Pos(sx, 0.0, 7.5) * b3d.Box(
            3.5, 48.0, 4.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape - slot

    # 4 recessed corner screw bosses
    for sx in (-15.0, 15.0):
        for sy in (-30.0, 30.0):
            boss = b3d.Pos(sx, sy, 10.0) * b3d.Cylinder(
                2.8, 1.5, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
            )
            shape = shape + boss

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j1_rear_cover",
        shape,
        connectors=connectors,
        material="abs",
        color=COL_COVER_POLY,
    )
