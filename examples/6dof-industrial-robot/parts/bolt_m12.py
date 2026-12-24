"""M12 Socket-Head Cap Screw (Base Anchor Bolt)."""
import build123d as b3d


def build():
    head_r = 9.5
    head_h = 12.0
    shank_r = 6.0
    shank_l = 22.0

    # Head extends z = 0 .. head_h; shank extends z = -shank_l .. 0
    head = b3d.Cylinder(head_r, head_h, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    head = b3d.chamfer(head.edges().filter_by(b3d.GeomType.CIRCLE).sort_by(b3d.Axis.Z)[-1:], 1.0)

    # Hex socket recess on top of head
    hex_sk = b3d.RegularPolygon(5.5, 6)
    hex_cut = b3d.extrude(b3d.Plane.XY.offset(head_h + 0.5) * hex_sk, -6.5)
    head = head - hex_cut

    # Shank below z = 0
    shank = b3d.Cylinder(shank_r, shank_l, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MAX))
    shank = b3d.chamfer(shank.edges().filter_by(b3d.GeomType.CIRCLE).sort_by(b3d.Axis.Z)[:1], 0.8)

    shape = head + shank
    connectors = {
        "seat": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "bolt_m12",
        shape,
        connectors=connectors,
        material="stainless_steel",
        color=COL_STEEL_BRIGHT,
    )
