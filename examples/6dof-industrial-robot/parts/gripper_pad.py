"""Anti-Slip Elastomer Gripper Finger Pad (mirrored for Left & Right)."""
import build123d as b3d


def build():
    # Local X = -18..+18 (36 mm length), Local Y = -10..+10 (20 mm height along Z_world),
    # Local Z = 0..4 (4 mm thickness protruding inward toward centerline)
    pad = b3d.Box(
        36.0, 20.0, 4.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = pad

    # 3 anti-slip vertical grip grooves on contact face (Z = 4)
    for gx in (-10.0, 0.0, 10.0):
        groove = b3d.Pos(gx, 0.0, 2.8) * b3d.Box(
            2.2, 22.0, 2.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape - groove

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "gripper_pad",
        shape,
        connectors=connectors,
        material="rubber",
        color=COL_RUBBER,
    )
