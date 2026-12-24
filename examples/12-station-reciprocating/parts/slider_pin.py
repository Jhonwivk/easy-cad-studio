"""Slider connecting pin (滑块连接销, nominal Ø10 mm, with top head, collar & bottom circlip groove)."""

from build123d import Align, BuildPart, Cylinder, Locations, Mode, chamfer
import skeleton as sk


def build():
    r_pin = sk.D_PIN_SLIDER / 2.0  # 5.0 mm
    h_shank = sk.Z_SLIDER_TOP - sk.Z_SLIDER_PIN_BOT  # 21.8 mm (Z: 8.2 .. 30.0)
    h_head = sk.Z_SLIDER_PIN_TOP - sk.Z_SLIDER_TOP   # 1.5 mm (Z: 30.0 .. 31.5)

    with BuildPart() as sp:
        # Main Ø10 mm shaft (Z: 8.2 .. 30.0)
        with Locations((0.0, 0.0, sk.Z_SLIDER_PIN_BOT)):
            Cylinder(
                radius=r_pin,
                height=h_shank,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        # Top retaining head Ø14 mm resting on slider top (Z: 30.0 .. 31.5)
        with Locations((0.0, 0.0, sk.Z_SLIDER_TOP)):
            Cylinder(
                radius=7.0,
                height=h_head,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        # Integral thrust spacer collar directly below slider (Z: 17.2 .. 18.0, Ø12.5 mm)
        # Leaves 1.2 mm axial clearance above conrod top (Z = 16.0)
        with Locations((0.0, 0.0, sk.Z_SLIDER_BOT - 0.8)):
            Cylinder(
                radius=6.25,
                height=0.8,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        # Bottom circlip groove at Z: 8.6 .. 9.6 (Ø8.6 mm bottom, 0.4 mm below conrod)
        with Locations((0.0, 0.0, sk.Z_SLIDER_GROOVE_BOT)):
            Cylinder(
                radius=r_pin + 0.5,
                height=sk.Z_SLIDER_GROOVE_TOP - sk.Z_SLIDER_GROOVE_BOT,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )
        with Locations((0.0, 0.0, sk.Z_SLIDER_GROOVE_BOT - 0.1)):
            Cylinder(
                radius=sk.D_CIRCLIP_GROOVE / 2.0,
                height=(sk.Z_SLIDER_GROOVE_TOP - sk.Z_SLIDER_GROOVE_BOT) + 0.2,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        # Chamfer top head rim and bottom shaft tip
        end_edges = sp.edges().filter_by(
            lambda e: abs(e.center().Z - sk.Z_SLIDER_PIN_TOP) < 0.01
            or abs(e.center().Z - sk.Z_SLIDER_PIN_BOT) < 0.01
        )
        chamfer(end_edges, length=0.35)

    connectors = {
        "rod_pivot": Connector((0.0, 0.0, sk.Z_CONROD_MID), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "slider_seat": Connector((0.0, 0.0, sk.Z_SLIDER_TOP), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "circlip_groove": Connector(
            (0.0, 0.0, sk.Z_SLIDER_CIRCLIP_MID), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        ),
    }
    return define_part(
        "slider_pin",
        sp.part,
        connectors=connectors,
        material="stainless_steel",
        color="#dde4ec",
    )
