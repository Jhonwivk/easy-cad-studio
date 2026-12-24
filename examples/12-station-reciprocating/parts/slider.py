"""Reciprocating slider block (滑块, 24x24x12 mm, with lateral prismatic retention grooves)."""

from build123d import Align, Box, BuildPart, Cylinder, Locations, Mode
import skeleton as sk


def build():
    z0 = sk.Z_SLIDER_BOT
    groove_h = sk.SLIDER_GROOVE_Z_TOP - sk.SLIDER_GROOVE_Z_BOT  # 5.0 mm (Z: 21.5 .. 26.5)
    groove_d = sk.SLIDER_GROOVE_DEPTH                           # 2.5 mm (|Y|: 9.5 .. 12.0)

    with BuildPart() as sl:
        # Main 24 x 24 x 12 mm slider block (X: -12..12, Y: -12..12, Z: 18..30)
        with Locations((0.0, 0.0, z0)):
            Box(
                sk.L_SLIDER,
                sk.W_SLIDER,
                sk.T_SLIDER,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )

        # Lateral prismatic retention grooves on +Y and -Y faces for guide rail tongues
        for sy in (-1.0, 1.0):
            y_cut = sy * (sk.W_SLIDER / 2.0 - groove_d / 2.0 + 0.25)
            with Locations((0.0, y_cut, sk.SLIDER_GROOVE_Z_BOT)):
                Box(
                    sk.L_SLIDER + 1.0,
                    groove_d + 0.5,
                    groove_h,
                    align=(Align.CENTER, Align.CENTER, Align.MIN),
                    mode=Mode.SUBTRACT,
                )

        # Central vertical pin bore (Ø10.04 mm, 0.02 mm radial locating clearance)
        with Locations((0.0, 0.0, z0 - 0.5)):
            Cylinder(
                radius=sk.D_SLIDER_PIN_BORE / 2.0,
                height=sk.T_SLIDER + 1.0,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )

    connectors = {
        "pin_bore": Connector((0.0, 0.0, sk.Z_SLIDER_TOP), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        # Slider prismatic joint axis along +X (Connector z_axis = +X)
        "rail_guide": Connector((0.0, 0.0, sk.Z_SLIDER_MID), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    }
    return define_part(
        "slider",
        sl.part,
        connectors=connectors,
        material="steel",
        color="#3a7ca5",
    )
