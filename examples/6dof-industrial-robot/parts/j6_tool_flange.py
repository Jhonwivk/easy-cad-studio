"""J6 ISO End-of-Arm Tool Flange (05_三轴手腕组件)."""
import build123d as b3d


def build():
    r_out = J6_FLANGE_OD / 2.0  # 37.0
    length = J6_FLANGE_L        # 14.0

    # Rear stepped boss (X = 0..4, R = 26)
    boss = (
        b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(26.0, 4.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )
    # Main ISO flange plate (X = 4..14, R = 37)
    plate = (
        b3d.Pos(4.0, 0.0, 0.0)
        * b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(r_out, length - 4.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )
    shape = boss + plate

    # Center pilot bore (R = 11)
    bore = (
        b3d.Pos(-1.0, 0.0, 0.0)
        * b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(11.0, length + 2.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )
    shape = shape - bore

    # 4 M5 bolt clearance holes (Ø5.6) at (Y = ±16, Z = ±28) through flange plate
    for by, bz in GRIP_BOLT_POSITIONS:
        hole = (
            b3d.Pos(3.0, by, bz)
            * b3d.Rot(0.0, 90.0, 0.0)
            * b3d.Cylinder(
                GRIP_BOLT_HOLE_D / 2.0,
                length,
                align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
            )
        )
        shape = shape - hole

    connectors = {
        "j6_mount": Connector((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        "tool_face": Connector((length, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    }
    return define_part(
        "j6_tool_flange",
        shape,
        connectors=connectors,
        material="stainless_steel",
        color=COL_STEEL_BRIGHT,
    )
