"""Deep-groove ball bearing 16x32x8 (深沟球轴承)."""

from build123d import Align, BuildPart, Cylinder, Locations, Mode
import skeleton as sk


def build():
    r_in = sk.D_BEARING_ID / 2.0      # 8.02 mm
    r_out = sk.D_BEARING_OD / 2.0     # 16.00 mm
    w = sk.W_BEARING                  # 8.00 mm

    with BuildPart() as brg:
        # Outer ring (R: 13.5 .. 16.0, full width)
        Cylinder(radius=r_out, height=w, align=(Align.CENTER, Align.CENTER, Align.MIN))
        with Locations((0.0, 0.0, -0.5)):
            Cylinder(
                radius=13.5,
                height=w + 1.0,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )
        # Inner ring (R: 8.02 .. 10.5, full width)
        Cylinder(radius=10.5, height=w, align=(Align.CENTER, Align.CENTER, Align.MIN))
        # Recessed sealed shield web connecting inner & outer rings (Z: 0.8 .. w-0.8)
        with Locations((0.0, 0.0, 0.8)):
            Cylinder(
                radius=13.7,
                height=w - 1.6,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        # Final clean central bore cut
        with Locations((0.0, 0.0, -0.5)):
            Cylinder(
                radius=r_in,
                height=w + 1.0,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )

    connectors = {
        "seat": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "top": Connector((0.0, 0.0, w), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "bearing_6002",
        brg.part,
        connectors=connectors,
        material="stainless_steel",
        color="#c6cfd8",
    )
