"""Crank disc (曲柄盘, Ø80 x 8 mm, eccentricity 25 mm)."""

from build123d import Align, BuildPart, Cylinder, Locations, Mode, chamfer
import skeleton as sk


def build():
    with BuildPart() as cd:
        # Main Ø80 x 8 mm disc (Z: 0 .. 8)
        Cylinder(
            radius=sk.R_CRANK,
            height=sk.T_CRANK,
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        )
        # Subtle perimeter chamfers on top and bottom outer rims
        rim_edges = cd.edges().filter_by(
            lambda e: abs(e.center().Z - sk.Z_CRANK_TOP) < 0.01
            or abs(e.center().Z - sk.Z_CRANK_BOT) < 0.01
        )
        chamfer(rim_edges, length=0.6)

        # Central shaft bore (Ø16.04 mm, 0.02 mm radial locating clearance)
        with Locations((0.0, 0.0, -0.5)):
            Cylinder(
                radius=sk.D_CRANK_SHAFT_BORE / 2.0,
                height=sk.T_CRANK + 1.0,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )

        # Eccentric pin bore at (+25, 0) (Ø10.04 mm, 0.02 mm radial clearance)
        with Locations((sk.R_ECC, 0.0, -0.5)):
            Cylinder(
                radius=sk.D_CRANK_PIN_BORE / 2.0,
                height=sk.T_CRANK + 1.0,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )

        # Counterbalance / phase-indicator lightening bores on opposite side (-X)
        # Makes the 30-degree helical phase progression clearly readable visually
        for ang_deg, rad, hole_r in [(180.0, 23.0, 8.0), (135.0, 24.0, 5.0), (-135.0, 24.0, 5.0)]:
            import math
            ang = math.radians(ang_deg)
            with Locations((rad * math.cos(ang), rad * math.sin(ang), -0.5)):
                Cylinder(
                    radius=hole_r,
                    height=sk.T_CRANK + 1.0,
                    align=(Align.CENTER, Align.CENTER, Align.MIN),
                    mode=Mode.SUBTRACT,
                )

    connectors = {
        "shaft_bore": Connector((0.0, 0.0, sk.Z_CRANK_BOT), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "pin_mount": Connector((sk.R_ECC, 0.0, sk.Z_CRANK_BOT), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "crank_disc",
        cd.part,
        connectors=connectors,
        material="aluminum",
        color="#d97736",
    )
