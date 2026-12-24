"""CNC Machined Parallel Gripper Finger Jaw (mirrored for Left & Right)."""
import build123d as b3d


def build():
    # Local origin (0, 0, 0) at carriage back center -> world (630, +22, 720) for left jaw.
    # Slides along +Y (0..14 mm). Inner gripping mount face is at Y = -8 (world Y = +14).

    # 1. Rear slide carriage block (X = 0..16, Y = -10..+10, Z = -12..+12)
    carriage = b3d.Box(
        16.0, 20.0, 24.0, align=(b3d.Align.MIN, b3d.Align.CENTER, b3d.Align.CENTER)
    )

    # 2. Forward finger blade (X = 16..68, Y = -8..+4, Z = -10..+10)
    finger = b3d.Pos(16.0, -2.0, 0.0) * b3d.Box(
        52.0, 12.0, 20.0, align=(b3d.Align.MIN, b3d.Align.CENTER, b3d.Align.CENTER)
    )

    # Angled nose taper on outer front corner (+Y, +X)
    nose_cut = (
        b3d.Pos(62.0, 6.0, 0.0)
        * b3d.Rot(0.0, 0.0, -30.0)
        * b3d.Box(16.0, 10.0, 24.0)
    )
    finger = finger - nose_cut

    shape = carriage + finger

    # 3. CNC lightening slot through Z along mid finger
    slot = b3d.Pos(34.0, -2.0, 0.0) * b3d.Box(20.0, 5.0, 24.0)
    shape = shape - slot

    connectors = {
        "slide": Connector((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
        "pad_mount": Connector((50.0, -8.0, 0.0), (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "gripper_jaw",
        shape,
        connectors=connectors,
        material="aluminum",
        color=COL_ALU_RAW,
    )
