"""Base Rear Aviation Connector Panel (01_固定底座组件)."""
import build123d as b3d


def build():
    # Mounting plate: X = -34..34 (along Z_world), Y = -38..38 (along Y_world), z = 0..6
    plate = b3d.Box(
        68.0,
        76.0,
        6.0,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )
    plate = b3d.chamfer(plate.edges().filter_by(b3d.Axis.Z), 3.0)

    # Twin heavy-duty circular industrial aviation connectors (power + signal)
    plug_pwr = b3d.Pos(0.0, -17.0, 6.0) * b3d.Cylinder(
        13.0, 18.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    plug_pwr_ring = b3d.Pos(0.0, -17.0, 14.0) * b3d.Cylinder(
        15.0, 6.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    plug_sig = b3d.Pos(0.0, 17.0, 6.0) * b3d.Cylinder(
        11.0, 15.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    plug_sig_ring = b3d.Pos(0.0, 17.0, 12.0) * b3d.Cylinder(
        13.0, 5.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )

    # Corner mounting screw bosses
    shape = plate + plug_pwr + plug_pwr_ring + plug_sig + plug_sig_ring
    for sx in (-26.0, 26.0):
        for sy in (-30.0, 30.0):
            boss = b3d.Pos(sx, sy, 6.0) * b3d.Cylinder(
                3.2, 2.5, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
            )
            shape = shape + boss

    # Connector bore recesses
    shape = shape - (
        b3d.Pos(0.0, -17.0, 18.0)
        * b3d.Cylinder(9.5, 8.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )
    shape = shape - (
        b3d.Pos(0.0, 17.0, 16.0)
        * b3d.Cylinder(7.8, 7.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )

    connectors = {
        "mount": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "base_connector_panel",
        shape,
        connectors=connectors,
        material="brass",
        color=COL_BRASS,
    )
