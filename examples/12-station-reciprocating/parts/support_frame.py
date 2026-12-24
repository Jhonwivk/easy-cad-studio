"""Fixed structural support gantry frame (固定支撑机架) for all 12 stations."""

from build123d import Align, Box, BuildPart, Cylinder, Locations, Mode, Rotation
import skeleton as sk


def build():
    col_h = sk.Z_FRAME_COL_TOP - sk.Z_FRAME_BOT
    flange_h = sk.Z_FRAME_FLANGE_TOP - sk.Z_FRAME_BOT
    crown_h = sk.Z_FRAME_TOP - sk.Z_FRAME_COL_TOP
    m6_hole_r = sk.D_BOLT_M6 / 2.0 + sk.FIT_BOLT_HOLE_RAD
    m10_hole_r = sk.D_BOLT_M10 / 2.0 + sk.FIT_BOLT_HOLE_RAD

    with BuildPart() as fp:
        # 1. Lower base mounting flange rails & cross-ties (Z: -40 .. -28)
        # Rear base foot
        with Locations((-62.0, 0.0, sk.Z_FRAME_BOT)):
            Box(36.0, 120.0, flange_h, align=(Align.CENTER, Align.CENTER, Align.MIN))
        # Left & right longitudinal base rails (Y = ±50, X = [-80, 172])
        for sy in (-1.0, 1.0):
            with Locations((46.0, sy * 50.0, sk.Z_FRAME_BOT)):
                Box(252.0, 22.0, flange_h, align=(Align.CENTER, Align.CENTER, Align.MIN))
            # Pad extensions inward under rail columns
            for cx in (sk.RAIL_COL_X1, sk.RAIL_COL_X2):
                with Locations((cx, sy * 46.0, sk.Z_FRAME_BOT)):
                    Box(24.0, 20.0, flange_h, align=(Align.CENTER, Align.CENTER, Align.MIN))

        # 2. Rear spine wall (X: -64 .. -48, Y: -38 .. +38, Z: -40 .. 938)
        rear_mid_x = (sk.FRAME_REAR_MOUNT_X + sk.FRAME_REAR_BACK_X) / 2.0
        with Locations((rear_mid_x, 0.0, sk.Z_FRAME_BOT)):
            Box(
                sk.FRAME_REAR_WALL_T,
                2.0 * sk.FRAME_REAR_HALF_Y,
                col_h,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        # Rear spine stiffening ribs (X: -76 .. -64, |Y|: 30 .. 38)
        rib_t_x = sk.FRAME_REAR_BACK_X - sk.FRAME_REAR_RIB_BACK_X
        rib_mid_x = (sk.FRAME_REAR_BACK_X + sk.FRAME_REAR_RIB_BACK_X) / 2.0
        for sy in (-1.0, 1.0):
            with Locations((rib_mid_x, sy * 34.0, sk.Z_FRAME_BOT)):
                Box(rib_t_x, 8.0, col_h, align=(Align.CENTER, Align.CENTER, Align.MIN))

        # 3. Four vertical rail-support columns (X=60, 140; |Y|: 38..54)
        col_mid_y = (sk.RAIL_COL_Y_INNER + sk.RAIL_COL_Y_OUTER) / 2.0
        col_t_y = sk.RAIL_COL_Y_OUTER - sk.RAIL_COL_Y_INNER
        for cx in (sk.RAIL_COL_X1, sk.RAIL_COL_X2):
            for sy in (-1.0, 1.0):
                with Locations((cx, sy * col_mid_y, sk.Z_FRAME_BOT)):
                    Box(
                        sk.RAIL_COL_W_X,
                        col_t_y,
                        col_h,
                        align=(Align.CENTER, Align.CENTER, Align.MIN),
                    )

        # Mid-height side bracing beams connecting front & mid rail columns (Z: 428..444)
        for sy in (-1.0, 1.0):
            with Locations((100.0, sy * 50.0, 428.0)):
                Box(64.0, 8.0, 16.0, align=(Align.CENTER, Align.CENTER, Align.MIN))

        # 4. Top crown tie ring (Z: 938 .. 950) uniting rear spine & all 4 columns
        # Left & right top side beams (X: -64 .. 148, |Y|: 38 .. 54)
        for sy in (-1.0, 1.0):
            with Locations((42.0, sy * col_mid_y, sk.Z_FRAME_COL_TOP)):
                Box(212.0, col_t_y, crown_h, align=(Align.CENTER, Align.CENTER, Align.MIN))
        # Rear top beam (X: -76 .. -48, Y: -54 .. +54)
        with Locations((-62.0, 0.0, sk.Z_FRAME_COL_TOP)):
            Box(28.0, 2.0 * sk.RAIL_COL_Y_OUTER, crown_h, align=(Align.CENTER, Align.CENTER, Align.MIN))
        # Front top crossbar (X: 132 .. 148, Y: -54 .. +54)
        with Locations((sk.RAIL_COL_X2, 0.0, sk.Z_FRAME_COL_TOP)):
            Box(sk.RAIL_COL_W_X, 2.0 * sk.RAIL_COL_Y_OUTER, crown_h, align=(Align.CENTER, Align.CENTER, Align.MIN))

        # 5. Weight-reduction windows in rear spine between stations (Z_i + 24 .. Z_i + 48)
        for i in range(sk.N_STATIONS - 1):
            z_win = sk.station_z(i) + 36.0
            with Locations((rear_mid_x, 0.0, z_win)):
                Box(
                    sk.FRAME_REAR_WALL_T + 2.0,
                    36.0,
                    24.0,
                    align=(Align.CENTER, Align.CENTER, Align.CENTER),
                    mode=Mode.SUBTRACT,
                )

        # 6. M10 base mounting through-holes in lower flange
        with Locations([(x, y, sk.Z_FRAME_BOT - 0.5) for x, y in sk.BASE_BOLT_POSITIONS]):
            Cylinder(
                radius=m10_hole_r,
                height=flange_h + 1.0,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )

        # 7. Per-station M6 through-holes in rear spine & rail columns
        for i in range(sk.N_STATIONS):
            zi = sk.station_z(i)
            # Rear spine M6 holes for bearing housing
            for sy in (-1.0, 1.0):
                with Locations((rear_mid_x, sy * sk.HOUSING_BOLT_Y, zi + sk.HOUSING_BOLT_Z)):
                    with Locations(Rotation(0, 90, 0)):
                        Cylinder(
                            radius=m6_hole_r,
                            height=sk.FRAME_REAR_WALL_T + 1.0,
                            mode=Mode.SUBTRACT,
                        )
            # Rail column M6 holes (left & right rails, 2 holes each)
            for cx in (sk.RAIL_COL_X1, sk.RAIL_COL_X2):
                for sy in (-1.0, 1.0):
                    with Locations((cx, sy * col_mid_y, zi + sk.Z_SLIDER_MID)):
                        with Locations(Rotation(90, 0, 0)):
                            Cylinder(
                                radius=m6_hole_r,
                                height=col_t_y + 1.0,
                                mode=Mode.SUBTRACT,
                            )

    # Named Connectors for base, base bolts, and all 12 stations
    connectors = {
        "base_seat": Connector((0.0, 0.0, sk.Z_FRAME_BOT), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    for idx, (bx, by) in enumerate(sk.BASE_BOLT_POSITIONS, start=1):
        connectors[f"base_bolt_{idx}"] = Connector(
            (bx, by, sk.Z_FRAME_FLANGE_TOP), (0.0, 0.0, -1.0), (1.0, 0.0, 0.0)
        )

    for i in range(sk.N_STATIONS):
        st = f"s{i + 1:02d}"
        zi = sk.station_z(i)
        # Crank rotation axis on frame for revolute joint to crank shaft
        connectors[f"{st}_crank_axis"] = Connector(
            (0.0, 0.0, zi), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        )
        # Bearing housing mount on rear spine front face (X = -48)
        connectors[f"{st}_housing_mount"] = Connector(
            (sk.FRAME_REAR_MOUNT_X, 0.0, zi), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
        )
        # Housing bolts enter from rear face (X = -64) in +X direction
        connectors[f"{st}_housing_bolt_l"] = Connector(
            (sk.FRAME_REAR_BACK_X, +sk.HOUSING_BOLT_Y, zi + sk.HOUSING_BOLT_Z),
            (1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0),
        )
        connectors[f"{st}_housing_bolt_r"] = Connector(
            (sk.FRAME_REAR_BACK_X, -sk.HOUSING_BOLT_Y, zi + sk.HOUSING_BOLT_Z),
            (1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0),
        )
        # Left (+Y) and Right (-Y) rail mounts
        # Left rail connector has z_axis=(0,0,1), x_axis=(1,0,0) at (100, 0, zi)
        connectors[f"{st}_rail_l_mount"] = Connector(
            (sk.RAIL_X_CENTER, 0.0, zi), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        )
        connectors[f"{st}_rail_r_mount"] = Connector(
            (sk.RAIL_X_CENTER, 0.0, zi), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        )
        # Rail bolts enter from outer column faces (|Y| = 54) inward toward Y=0
        for b_idx, cx in enumerate((sk.RAIL_COL_X1, sk.RAIL_COL_X2), start=1):
            connectors[f"{st}_rail_l_bolt_{b_idx}"] = Connector(
                (cx, +sk.RAIL_COL_Y_OUTER, zi + sk.Z_SLIDER_MID),
                (0.0, -1.0, 0.0),
                (1.0, 0.0, 0.0),
            )
            connectors[f"{st}_rail_r_bolt_{b_idx}"] = Connector(
                (cx, -sk.RAIL_COL_Y_OUTER, zi + sk.Z_SLIDER_MID),
                (0.0, +1.0, 0.0),
                (1.0, 0.0, 0.0),
            )

    return define_part(
        "support_frame",
        fp.part,
        connectors=connectors,
        material="steel",
        color="#6b7585",
    )
