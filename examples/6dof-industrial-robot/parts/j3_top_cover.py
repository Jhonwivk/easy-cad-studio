"""J3 Forearm Top Service Cover & Dress-Pack Clamp (04_J3小臂组件)."""
import build123d as b3d


def build():
    # Base cover plate: X = -44..44, Y = -24..24, z = 0..8
    plate = b3d.Box(
        88.0, 48.0, 8.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    plate = b3d.chamfer(plate.edges().filter_by(b3d.Axis.Z), 5.0)
    top_edges = plate.edges().filter_by(lambda e: abs(e.center().Z - 8.0) < 0.5)
    plate = b3d.chamfer(top_edges, 2.0)

    # Dual industrial dress-pack cable clamp arches along X
    shape = plate
    for cx in (-22.0, 22.0):
        clamp_outer = (
            b3d.Pos(cx, 0.0, 8.0)
            * b3d.Box(14.0, 28.0, 14.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
        )
        clamp_bore = (
            b3d.Pos(cx, 0.0, 15.0)
            * b3d.Rot(0.0, 90.0, 0.0)
            * b3d.Cylinder(7.0, 20.0)
        )
        shape = shape + (clamp_outer - clamp_bore)

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j3_top_cover",
        shape,
        connectors=connectors,
        material="abs",
        color=COL_COVER_POLY,
    )
