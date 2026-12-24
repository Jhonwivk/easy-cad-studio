"""M6x22 socket-head cap screw (M6x22 内六角圆柱头螺钉)."""

from build123d import Align, BuildPart, Cylinder, Locations, Mode, RegularPolygon, extrude
import skeleton as sk


def build():
    r_shank = sk.D_BOLT_M6 / 2.0       # 3.0 mm
    l_shank = sk.L_BOLT_M6             # 22.0 mm (Z: 0 .. +22.0 into hole)
    r_head = sk.D_BOLT_M6_HEAD / 2.0   # 5.0 mm
    h_head = sk.H_BOLT_M6_HEAD         # 5.5 mm (Z: -5.5 .. 0.0 outside face)

    with BuildPart() as b6:
        # Shank entering along +Z
        Cylinder(radius=r_shank, height=l_shank, align=(Align.CENTER, Align.CENTER, Align.MIN))
        # Cylindrical socket head on -Z side
        with Locations((0.0, 0.0, -h_head)):
            Cylinder(radius=r_head, height=h_head, align=(Align.CENTER, Align.CENTER, Align.MIN))
        # Hex socket recess (5 mm across flats, 3 mm deep)
        with Locations((0.0, 0.0, -h_head - 0.1)):
            Cylinder(
                radius=2.5,
                height=3.1,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )

    connectors = {
        "seat": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "bolt_m6",
        b6.part,
        connectors=connectors,
        material="stainless_steel",
        color="#aeb8c4",
    )
