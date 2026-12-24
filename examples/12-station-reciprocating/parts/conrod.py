"""Connecting rod (连杆, L=100 mm, W=14 mm, T=6 mm, eye OD=20 mm)."""

from build123d import Align, Box, BuildPart, Cylinder, Locations, Mode, chamfer
import skeleton as sk


def build():
    r_eye = sk.D_ROD_EYE_OD / 2.0        # 10.0 mm
    r_bore = sk.D_ROD_EYE_BORE / 2.0     # 7.02 mm (for Ø14.00 bushing)
    t = sk.T_ROD                          # 6.0 mm (Z: 10.0 .. 16.0)
    z0 = sk.Z_CONROD_BOT                  # 10.0 mm

    with BuildPart() as cr:
        # Crank eye at (0, 0) and Slider eye at (100, 0)
        with Locations((0.0, 0.0, z0), (sk.L_ROD, 0.0, z0)):
            Cylinder(radius=r_eye, height=t, align=(Align.CENTER, Align.CENTER, Align.MIN))

        # Shank body connecting both eyes (width = 14 mm, length = 100 mm)
        with Locations((sk.L_ROD / 2.0, 0.0, z0)):
            Box(sk.L_ROD, sk.W_ROD, t, align=(Align.CENTER, Align.CENTER, Align.MIN))

        # Machined weight-reduction pockets on top and bottom of shank (1.2 mm deep, leaving 3.6 mm web)
        pocket_len = 56.0
        pocket_w = 7.0
        pocket_depth = 1.2
        with Locations((sk.L_ROD / 2.0, 0.0, z0 + t - pocket_depth)):
            Box(
                pocket_len,
                pocket_w,
                pocket_depth + 0.2,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )
        with Locations((sk.L_ROD / 2.0, 0.0, z0 - 0.2)):
            Box(
                pocket_len,
                pocket_w,
                pocket_depth + 0.2,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )

        # Eye bores for bronze bushings (Ø14.04 mm)
        with Locations((0.0, 0.0, z0 - 0.5), (sk.L_ROD, 0.0, z0 - 0.5)):
            Cylinder(
                radius=r_bore,
                height=t + 1.0,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )

    connectors = {
        "crank_eye": Connector((0.0, 0.0, sk.Z_CONROD_MID), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "slider_eye": Connector((sk.L_ROD, 0.0, sk.Z_CONROD_MID), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "conrod",
        cr.part,
        connectors=connectors,
        material="aluminum",
        color="#cbd5e1",
    )
