"""M5 Socket-Head Cap Screw (J6 / Gripper Adapter Flange Bolt)."""
import build123d as b3d


def build():
    head_r = 4.25
    head_h = 5.0
    shank_r = 2.5
    shank_l = 20.0

    head = b3d.Cylinder(head_r, head_h, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    head = b3d.chamfer(head.edges().filter_by(b3d.GeomType.CIRCLE).sort_by(b3d.Axis.Z)[-1:], 0.5)

    hex_sk = b3d.RegularPolygon(2.3, 6)
    hex_cut = b3d.extrude(b3d.Plane.XY.offset(head_h + 0.5) * hex_sk, -3.0)
    head = head - hex_cut

    shank = b3d.Cylinder(shank_r, shank_l, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MAX))
    shank = b3d.chamfer(shank.edges().filter_by(b3d.GeomType.CIRCLE).sort_by(b3d.Axis.Z)[:1], 0.4)

    shape = head + shank
    connectors = {
        "seat": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "bolt_m5",
        shape,
        connectors=connectors,
        material="stainless_steel",
        color=COL_STEEL_BRIGHT,
    )
