"""Linear guide rail (直线导轨, L=110 mm, +Y left side; mirrored XZ for -Y right side)."""

from build123d import Align, Box, BuildPart, Cylinder, Locations, Mode, Rotation
import skeleton as sk


def build():
    rail_h = sk.Z_SLIDER_TOP - sk.Z_SLIDER_BOT       # 12.0 mm (Z: 18 .. 30)
    wall_w = sk.RAIL_WALL_Y_OUTER - sk.RAIL_WALL_Y_INNER  # 12.0 mm (Y: 12.5 .. 24.5)
    tongue_w = sk.RAIL_WALL_Y_INNER - sk.RAIL_TONGUE_Y_INNER  # 2.5 mm (Y: 10.0 .. 12.5)
    tongue_h = sk.RAIL_TONGUE_Z_TOP - sk.RAIL_TONGUE_Z_BOT    # 4.0 mm (Z: 22 .. 26)
    lug_w = sk.RAIL_COL_Y_INNER - sk.RAIL_WALL_Y_OUTER        # 13.5 mm (Y: 24.5 .. 38.0)
    m6_hole_r = sk.D_BOLT_M6 / 2.0 + sk.FIT_BOLT_HOLE_RAD

    # Local X is centered at 0 -> [-55, +55] (world X = 100 + X_local = [45, 155])
    lug_x_offsets = [sk.RAIL_COL_X1 - sk.RAIL_X_CENTER, sk.RAIL_COL_X2 - sk.RAIL_X_CENTER]  # [-40, +40]

    with BuildPart() as gr:
        # 1. Main rail beam (X: -55..+55, Y: 12.5..24.5, Z: 18..30)
        with Locations((0.0, sk.RAIL_WALL_Y_INNER, sk.Z_SLIDER_BOT)):
            Box(
                sk.L_RAIL,
                wall_w,
                rail_h,
                align=(Align.CENTER, Align.MIN, Align.MIN),
            )
        # 2. Prismatic axial-retention tongue (X: -55..+55, Y: 10.0..12.5, Z: 22..26)
        with Locations((0.0, sk.RAIL_TONGUE_Y_INNER, sk.RAIL_TONGUE_Z_BOT)):
            Box(
                sk.L_RAIL,
                tongue_w + 0.5,
                tongue_h,
                align=(Align.CENTER, Align.MIN, Align.MIN),
            )
        # 3. Two mounting lugs extending out to rail support columns (Y: 24.5..38.0)
        for lx in lug_x_offsets:
            with Locations((lx, sk.RAIL_WALL_Y_OUTER - 0.5, sk.Z_SLIDER_BOT)):
                Box(
                    sk.RAIL_COL_W_X,
                    lug_w + 0.5,
                    rail_h,
                    align=(Align.CENTER, Align.MIN, Align.MIN),
                )
        # 4. M6 blind mounting holes (7 mm deep from Y = 38.0 inward to Y = 31.0)
        for lx in lug_x_offsets:
            with Locations((lx, sk.RAIL_COL_Y_INNER - 3.5, sk.Z_SLIDER_MID)):
                with Locations(Rotation(90, 0, 0)):
                    Cylinder(
                        radius=m6_hole_r,
                        height=7.5,
                        mode=Mode.SUBTRACT,
                    )

    connectors = {
        "frame_mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        # Slider prismatic axis along +X (z_axis = +X)
        "slider_way": Connector((0.0, 0.0, sk.Z_SLIDER_MID), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    }
    return define_part(
        "guide_rail",
        gr.part,
        connectors=connectors,
        material="steel",
        color="#7b8794",
    )
