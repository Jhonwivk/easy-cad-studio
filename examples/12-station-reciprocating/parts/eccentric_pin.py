"""Eccentric crank pin (偏心销, nominal Ø10 mm, with spacer collar & circlip groove)."""

from build123d import Align, BuildPart, Cylinder, Locations, Mode, chamfer
import skeleton as sk


def build():
    r_pin = sk.D_PIN_ECC / 2.0  # 5.0 mm
    h_pin = sk.Z_ECC_PIN_TOP - sk.Z_ECC_PIN_BOT  # 17.8 mm (Z: 0 .. 17.8)

    with BuildPart() as ep:
        # Main Ø10 mm pin shaft
        with Locations((0.0, 0.0, sk.Z_ECC_PIN_BOT)):
            Cylinder(
                radius=r_pin,
                height=h_pin,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        # Integral thrust spacer collar above crank disc (Z: 8.0 .. 8.8, Ø12.5 mm)
        # Leaves 1.2 mm axial clearance below conrod (Z = 10.0)
        with Locations((0.0, 0.0, sk.Z_CRANK_TOP)):
            Cylinder(
                radius=6.25,
                height=0.8,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        # Circlip retaining groove at Z: 16.4 .. 17.4 (Ø8.6 mm bottom)
        with Locations((0.0, 0.0, sk.Z_ECC_GROOVE_BOT)):
            Cylinder(
                radius=r_pin + 0.5,
                height=sk.Z_ECC_GROOVE_TOP - sk.Z_ECC_GROOVE_BOT,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )
        # Restore groove core Ø8.6 mm
        with Locations((0.0, 0.0, sk.Z_ECC_GROOVE_BOT - 0.1)):
            Cylinder(
                radius=sk.D_CIRCLIP_GROOVE / 2.0,
                height=(sk.Z_ECC_GROOVE_TOP - sk.Z_ECC_GROOVE_BOT) + 0.2,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        # Chamfer top and bottom ends
        end_edges = ep.edges().filter_by(
            lambda e: abs(e.center().Z - sk.Z_ECC_PIN_TOP) < 0.01
            or abs(e.center().Z - sk.Z_ECC_PIN_BOT) < 0.01
        )
        chamfer(end_edges, length=0.35)

    connectors = {
        "crank_seat": Connector((0.0, 0.0, sk.Z_CRANK_BOT), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "rod_pivot": Connector((0.0, 0.0, sk.Z_CONROD_MID), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "circlip_groove": Connector(
            (0.0, 0.0, sk.Z_ECC_CIRCLIP_MID), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        ),
    }
    return define_part(
        "eccentric_pin",
        ep.part,
        connectors=connectors,
        material="stainless_steel",
        color="#dde4ec",
    )
