"""J1 RV Cycloidal Reducer Housing (01_固定底座组件)."""
import math
import build123d as b3d


def build():
    # Lower mounting flange: z = 0..14, R = 98
    lower = b3d.Cylinder(
        98.0, 14.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    # Mid precision reducer drum: z = 14..42, R = 88
    mid = b3d.Pos(0.0, 0.0, 14.0) * b3d.Cylinder(
        88.0, 28.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    # Upper output bearing ring: z = 42..52, R = 76
    upper = b3d.Pos(0.0, 0.0, 42.0) * b3d.Cylinder(
        76.0, 10.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = lower + mid + upper

    # Radial cooling / bolt flutes around mid body (12x)
    for i in range(12):
        ang = i * 30.0
        gx, gy = polar_xy(89.5, ang)
        flute = b3d.Pos(gx, gy, 16.0) * b3d.Cylinder(
            4.0, 24.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape - flute

    # Central hollow cable pass-through bore (R = 30)
    bore = b3d.Pos(0.0, 0.0, -1.0) * b3d.Cylinder(
        30.0, J1_RED_H + 2.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = shape - bore

    # 8 counterbored mounting recesses on lower flange
    for i in range(8):
        ang = i * 45.0 + 22.5
        bx, by = polar_xy(91.0, ang)
        pocket = b3d.Pos(bx, by, 8.0) * b3d.Cylinder(
            4.5, 8.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape - pocket

    connectors = {
        "bottom": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "motor_mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, -1.0), (1.0, 0.0, 0.0)),
        "output": Connector((0.0, 0.0, J1_RED_H), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j1_reducer",
        shape,
        connectors=connectors,
        material="steel",
        color=COL_REDUCER,
    )
