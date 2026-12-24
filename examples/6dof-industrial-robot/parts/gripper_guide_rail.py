"""Precision Stainless Linear Guide Rail (06_末端双指平行夹爪组件)."""
import build123d as b3d


def build():
    d_in = GRIP_RAIL_DEPTH       # 6.0 (seated inside body recess)
    d_out = GRIP_RAIL_PROTRUSION # 4.0 (protruding track)
    total_x = d_in + d_out          # 10.0

    # Rear base seated inside body recess (0.5 mm clearance on Y & Z walls -> zero overlap!)
    base = b3d.Box(
        d_in, 87.0, 17.0, align=(b3d.Align.MIN, b3d.Align.CENTER, b3d.Align.CENTER)
    )
    # Front precision guide track (X = 6..10, Y = -44..+44, Z = -7..+7)
    track = b3d.Pos(d_in, 0.0, 0.0) * b3d.Box(
        d_out, 88.0, 14.0, align=(b3d.Align.MIN, b3d.Align.CENTER, b3d.Align.CENTER)
    )
    shape = base + track

    # Center V-guide groove along front face (visual detail)
    groove = b3d.Pos(total_x - 1.2, 0.0, 0.0) * b3d.Box(
        2.5, 86.0, 3.0, align=(b3d.Align.MIN, b3d.Align.CENTER, b3d.Align.CENTER)
    )
    shape = shape - groove

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        "jaw_left": Connector((total_x, GRIP_JAW_Y0, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
        "jaw_right": Connector((total_x, -GRIP_JAW_Y0, 0.0), (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "gripper_guide_rail",
        shape,
        connectors=connectors,
        material="stainless_steel",
        color=COL_STEEL_BRIGHT,
    )
