"""J5 Pitch Wrist Housing Body (05_三轴手腕组件)."""
import build123d as b3d


def build():
    half_y = J5_BODY_HALF_Y   # 30.0 (main body Y = -30..+30; +2 mm axial clearance on +Y)
    y_neg_mate = -J5_CLEVIS_INNER_Y  # -32.0 (thrust collar touches -Y clevis cheek flush)
    l5 = L5_BODY              # 56.0

    # 1. Central pivot cylinder around J5 axis (R = 28, Y = -30..+30)
    pivot = b3d.Rot(90.0, 0.0, 0.0) * b3d.Cylinder(28.0, 2.0 * half_y)

    # 2. Stepped thrust collar on -Y side (Y = -32..-30, R = 21) for flush zero-gap J5 mate
    collar = (
        b3d.Pos(0.0, -half_y - 1.0, 0.0)
        * b3d.Rot(90.0, 0.0, 0.0)
        * b3d.Cylinder(21.0, 2.0)
    )

    # 3. Forward J6 housing snout along +X (X = 0..56, R = 28 -> 27)
    snout = (
        b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cone(28.0, 27.0, l5, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )

    shape = pivot + collar + snout

    # 4. Through-bore for J6 drive shaft along +X (R = 11)
    bore = (
        b3d.Pos(-10.0, 0.0, 0.0)
        * b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(11.0, l5 + 12.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )
    shape = shape - bore

    connectors = {
        "j5_mount": Connector((0.0, y_neg_mate, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
        "j6_red_mount": Connector((l5, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    }
    return define_part(
        "j5_wrist_body",
        shape,
        connectors=connectors,
        material="cast_iron",
        color=COL_CAST_DARK,
    )
