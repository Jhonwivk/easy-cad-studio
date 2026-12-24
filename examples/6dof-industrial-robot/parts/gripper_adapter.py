"""Gripper Mounting Adapter Flange (06_末端双指平行夹爪组件)."""
import build123d as b3d


def build():
    r_out = J6_FLANGE_OD / 2.0  # 37.0
    length = GRIP_ADAPTER_L     # 12.0

    plate = (
        b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(r_out, length, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )
    front_edges = plate.edges().filter_by(b3d.GeomType.CIRCLE).filter_by(
        lambda e: abs(e.center().X - length) < 0.5
    )
    if front_edges:
        plate = b3d.chamfer(front_edges, 1.5)

    shape = plate
    # 4 M5 flange bolt clearance holes (Ø5.6) at (Y = ±16, Z = ±28)
    for by, bz in GRIP_BOLT_POSITIONS:
        hole = (
            b3d.Pos(-1.0, by, bz)
            * b3d.Rot(0.0, 90.0, 0.0)
            * b3d.Cylinder(
                GRIP_BOLT_HOLE_D / 2.0,
                length + 2.0,
                align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
            )
        )
        shape = shape - hole

    connectors = {
        "base": Connector((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        "front": Connector((length, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    }
    for idx, (by, bz) in enumerate(GRIP_BOLT_POSITIONS, start=1):
        connectors[f"bolt_{idx}"] = Connector(
            (length, by, bz), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)
        )

    return define_part(
        "gripper_adapter",
        shape,
        connectors=connectors,
        material="aluminum",
        color=COL_ALU_RAW,
    )
