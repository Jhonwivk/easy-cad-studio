"""Parallel Gripper Actuator Body (06_末端双指平行夹爪组件)."""
import build123d as b3d


def build():
    lx = GRIP_BODY_L     # 48.0
    wy = GRIP_BODY_W_Y   # 96.0
    hz = GRIP_BODY_H_Z   # 38.0
    recess_d = GRIP_RAIL_DEPTH  # 6.0

    # Main CNC actuator block: X = 0..48, Y = -48..+48, Z = -19..+19
    body = b3d.Box(
        lx, wy, hz, align=(b3d.Align.MIN, b3d.Align.CENTER, b3d.Align.CENTER)
    )
    body = b3d.chamfer(body.edges().filter_by(b3d.Axis.X), 3.0)

    # Dual top pneumatic/sensor port fittings on +Z face
    shape = body
    for py in (-20.0, 20.0):
        port = b3d.Pos(20.0, py, hz / 2.0) * b3d.Cylinder(
            5.0, 7.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
        )
        shape = shape + port

    # Side proximity-sensor grooves along ±Z faces
    for sz in (-hz / 2.0, hz / 2.0):
        slot = b3d.Pos(32.0, 0.0, sz) * b3d.Box(4.0, 72.0, 3.0)
        shape = shape - slot

    # Front linear guide rail recess channel (X = 42..50, Y = -44..+44, Z = -9..+9)
    recess = b3d.Pos(lx - recess_d, 0.0, 0.0) * b3d.Box(
        recess_d + 2.0,
        88.0,
        18.0,
        align=(b3d.Align.MIN, b3d.Align.CENTER, b3d.Align.CENTER),
    )
    shape = shape - recess

    connectors = {
        "base": Connector((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        "rail_seat": Connector((lx - recess_d, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    }
    return define_part(
        "gripper_body",
        shape,
        connectors=connectors,
        material="aluminum",
        color=COL_GRIPPER_BODY,
    )
