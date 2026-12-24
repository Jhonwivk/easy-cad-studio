"""Bearing housing (轴承支座) supporting upper & lower crank shaft bearings."""

from build123d import Align, Box, BuildPart, Cylinder, Locations, Mode, Rotation
import skeleton as sk


def build():
    h_total = sk.Z_HOUSING_TOP - sk.Z_HOUSING_BOT  # 24.5 mm (-26 .. -1.5)
    m6_hole_r = sk.D_BOLT_M6 / 2.0 + sk.FIT_BOLT_HOLE_RAD

    with BuildPart() as bh:
        # Main cylindrical bearing boss around crank axis (0,0), Z: -26 .. -1.5
        with Locations((0.0, 0.0, sk.Z_HOUSING_BOT)):
            Cylinder(
                radius=sk.D_HOUSING_OD / 2.0,
                height=h_total,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        # Cantilever arm back to rear frame spine X = -48
        with Locations((-24.0, 0.0, -24.0)):
            Box(48.0, 38.0, 20.5, align=(Align.CENTER, Align.CENTER, Align.MIN))
        # Rear mounting flange at X = [-48, -40], Y = [-34, +34], Z = [-25, -2.5]
        with Locations((-44.0, 0.0, -25.0)):
            Box(8.0, 68.0, 22.5, align=(Align.CENTER, Align.CENTER, Align.MIN))

        # Stepped bore for bearings and spacer shoulders:
        # 1) Through clearance bore Ø26 mm (retains bearing outer races at bottom & mid)
        with Locations((0.0, 0.0, sk.Z_HOUSING_BOT - 0.5)):
            Cylinder(
                radius=13.0,
                height=h_total + 1.0,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )
        # 2) Upper bearing seat Ø32.04 mm, Z: -10.0 .. -1.5
        with Locations((0.0, 0.0, sk.Z_BEARING_UP_BOT)):
            Cylinder(
                radius=sk.D_HOUSING_BORE / 2.0,
                height=sk.Z_HOUSING_TOP - sk.Z_BEARING_UP_BOT + 0.5,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )
        # 3) Lower bearing seat Ø32.04 mm, Z: -24.0 .. -16.0
        with Locations((0.0, 0.0, sk.Z_BEARING_LOW_BOT)):
            Cylinder(
                radius=sk.D_HOUSING_BORE / 2.0,
                height=sk.Z_BEARING_LOW_TOP - sk.Z_BEARING_LOW_BOT,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )

        # 2 M6 mounting holes on rear flange (blind 7 mm deep from X = -48 into flange)
        for sy in (-1.0, 1.0):
            with Locations((sk.FRAME_REAR_MOUNT_X + 3.5, sy * sk.HOUSING_BOLT_Y, sk.HOUSING_BOLT_Z)):
                with Locations(Rotation(0, 90, 0)):
                    Cylinder(
                        radius=m6_hole_r,
                        height=7.5,
                        mode=Mode.SUBTRACT,
                    )

    connectors = {
        "frame_mount": Connector(
            (sk.FRAME_REAR_MOUNT_X, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
        ),
        "bearing_upper_seat": Connector(
            (0.0, 0.0, sk.Z_BEARING_UP_BOT), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        ),
        "bearing_lower_seat": Connector(
            (0.0, 0.0, sk.Z_BEARING_LOW_BOT), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        ),
        "shaft_axis": Connector(
            (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        ),
    }
    return define_part(
        "bearing_housing",
        bh.part,
        connectors=connectors,
        material="cast_iron",
        color="#556070",
    )
