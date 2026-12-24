"""Cast-iron machine base plate (整体底座)."""

from build123d import (
    Align,
    BuildPart,
    BuildSketch,
    Circle,
    Cylinder,
    Locations,
    Mode,
    Plane,
    RectangleRounded,
    extrude,
)
import skeleton as sk


def build():
    base_len_x = sk.BASE_X_MAX - sk.BASE_X_MIN
    base_mid_x = (sk.BASE_X_MAX + sk.BASE_X_MIN) / 2.0
    base_w_y = 2.0 * sk.BASE_Y_HALF
    base_h_z = sk.Z_BASE_TOP - sk.Z_BASE_BOT
    bolt_hole_r = sk.D_BOLT_M10 / 2.0 + sk.FIT_BOLT_HOLE_RAD

    anchor_pts = [
        (sk.BASE_X_MIN + 14.0, -sk.BASE_Y_HALF + 14.0),
        (sk.BASE_X_MIN + 14.0, +sk.BASE_Y_HALF - 14.0),
        (sk.BASE_X_MAX - 14.0, -sk.BASE_Y_HALF + 14.0),
        (sk.BASE_X_MAX - 14.0, +sk.BASE_Y_HALF - 14.0),
    ]

    with BuildPart() as bp:
        # Extrude rounded base slab with 4 corner anchor through-holes directly from 2D sketch
        with BuildSketch(Plane.XY.offset(sk.Z_BASE_BOT)):
            with Locations((base_mid_x, 0.0)):
                RectangleRounded(base_len_x, base_w_y, radius=6.0)
            for ax, ay in anchor_pts:
                with Locations((ax, ay)):
                    Circle(radius=6.0, mode=Mode.SUBTRACT)
        extrude(amount=base_h_z)

        # 6 M10 blind mounting holes (14 mm deep from Z_BASE_TOP)
        for bx, by in sk.BASE_BOLT_POSITIONS:
            with Locations((bx, by, sk.Z_BASE_TOP - 14.0)):
                Cylinder(
                    radius=bolt_hole_r,
                    height=15.0,
                    align=(Align.CENTER, Align.CENTER, Align.MIN),
                    mode=Mode.SUBTRACT,
                )

    connectors = {
        "frame_mount": Connector((0.0, 0.0, sk.Z_BASE_TOP), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    for idx, (bx, by) in enumerate(sk.BASE_BOLT_POSITIONS, start=1):
        connectors[f"bolt_{idx}"] = Connector(
            (bx, by, sk.Z_BASE_TOP), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        )

    return define_part(
        "base_plate",
        bp.part,
        connectors=connectors,
        material="cast_iron",
        color="#434954",
    )
