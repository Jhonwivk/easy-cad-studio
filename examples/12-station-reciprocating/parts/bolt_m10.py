"""M10x22 socket-head cap screw (M10x22 内六角圆柱头螺钉)."""

from build123d import Align, BuildPart, Cylinder, Locations, Mode
import skeleton as sk


def build():
    r_shank = sk.D_BOLT_M10 / 2.0      # 5.0 mm
    l_shank = sk.L_BOLT_M10            # 22.0 mm (Z: 0 .. +22.0 into flange + base)
    r_head = sk.D_BOLT_M10_HEAD / 2.0  # 8.0 mm
    h_head = sk.H_BOLT_M10_HEAD        # 8.0 mm (Z: -8.0 .. 0.0 above flange)

    with BuildPart() as b10:
        Cylinder(radius=r_shank, height=l_shank, align=(Align.CENTER, Align.CENTER, Align.MIN))
        with Locations((0.0, 0.0, -h_head)):
            Cylinder(radius=r_head, height=h_head, align=(Align.CENTER, Align.CENTER, Align.MIN))
        with Locations((0.0, 0.0, -h_head - 0.1)):
            Cylinder(
                radius=4.0,
                height=4.5,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )

    connectors = {
        "seat": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "bolt_m10",
        b10.part,
        connectors=connectors,
        material="stainless_steel",
        color="#aeb8c4",
    )
