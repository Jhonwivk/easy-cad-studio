"""External shaft retaining ring / circlip for Ø10 mm pin (轴用弹性挡圈 Ø10)."""

from build123d import Align, Box, BuildPart, Cylinder, Locations, Mode
import skeleton as sk


def build():
    r_out = sk.D_CIRCLIP_OD / 2.0   # 7.00 mm
    r_in = sk.D_CIRCLIP_ID / 2.0    # 4.35 mm (0.05 mm radial clearance to Ø8.60 groove)
    t = sk.T_CIRCLIP                # 0.90 mm (centered Z: -0.45 .. +0.45)

    with BuildPart() as cc:
        Cylinder(radius=r_out, height=t, align=(Align.CENTER, Align.CENTER, Align.CENTER))
        Cylinder(
            radius=r_in,
            height=t + 0.5,
            align=(Align.CENTER, Align.CENTER, Align.CENTER),
            mode=Mode.SUBTRACT,
        )
        # C-ring opening slot on +X side (width 2.4 mm)
        with Locations((r_out / 2.0 + 1.0, 0.0, 0.0)):
            Box(r_out + 2.0, 2.4, t + 0.5, mode=Mode.SUBTRACT)

    connectors = {
        "center": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "circlip_10",
        cc.part,
        connectors=connectors,
        material="steel",
        color="#2d333b",
    )
