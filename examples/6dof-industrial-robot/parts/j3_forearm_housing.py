"""J3 Forearm Gearbox Housing Casting (04_J3小臂组件)."""
import build123d as b3d


def _extrude_xz_y(face_xy: b3d.Face, y_min: float, y_max: float) -> b3d.Shape:
    solid_xy = b3d.extrude(b3d.Plane.XY.offset(-y_max) * face_xy, y_max - y_min)
    return b3d.Rot(90.0, 0.0, 0.0) * solid_xy


def build():
    half_y = J3_ARM_HALF_Y        # 38.0
    z_j4 = A3_OFFSET_Z            # 40.0
    x_rear = J3_REAR_X_LOCAL      # -62.0
    x_front = J3_FRONT_X_LOCAL    # 135.0

    # 1. Elbow rotary drum around (0, 0, 0), R = 48, Y = -38..+38
    elbow = b3d.Rot(90.0, 0.0, 0.0) * b3d.Cylinder(48.0, 2.0 * half_y)

    # 2. Main cast forearm gearbox profile in XZ (Y = -36..+36)
    body_pts = [
        (x_rear, z_j4 - 36.0),
        (0.0, -46.0),
        (56.0, -24.0),
        (x_front - 14.0, z_j4 - 38.0),
        (x_front - 14.0, z_j4 + 38.0),
        (78.0, 80.0),
        (-30.0, 80.0),
        (x_rear, z_j4 + 36.0),
    ]
    body_face = b3d.make_face(b3d.Polygon(*body_pts))
    body = _extrude_xz_y(body_face, -(half_y - 2.0), half_y - 2.0)

    # 3. Rear J4 motor mounting boss centered at (x_rear, 0, z_j4)
    rear_boss = (
        b3d.Pos(x_rear, 0.0, z_j4)
        * b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(37.0, 18.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )

    # 4. Front J4 reducer mounting flange centered at (x_front, 0, z_j4), OD = 84
    front_barrel = (
        b3d.Pos(x_front - 30.0, 0.0, z_j4)
        * b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(42.0, 30.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )

    # 5. Flat top service pad at Z = 80 (X = -26..+74, Y = -28..+28)
    top_pad = b3d.Pos(24.0, 0.0, 68.0) * b3d.Box(
        100.0, 56.0, 12.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )

    shape = elbow + body + rear_boss + front_barrel + top_pad

    # 6. Hollow J4 drive shaft bore along X at Z = z_j4
    j4_bore = (
        b3d.Pos(x_rear - 2.0, 0.0, z_j4)
        * b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(18.0, x_front - x_rear + 4.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN))
    )
    shape = shape - j4_bore

    # 7. Side cast weight-reduction pockets on ±Y faces of forearm body
    for side in (-1.0, 1.0):
        y0 = side * (half_y - 9.0)
        y1 = side * (half_y + 2.0)
        p_pts = [(32.0, 12.0), (96.0, 16.0), (96.0, 62.0), (32.0, 62.0)]
        p_cut = _extrude_xz_y(b3d.make_face(b3d.Polygon(*p_pts)), min(y0, y1), max(y0, y1))
        shape = shape - p_cut

    connectors = {
        "j3_mount": Connector((0.0, half_y, 0.0), (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
        "j3_cap_mount": Connector((0.0, -half_y, 0.0), (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
        "j4_motor_mount": Connector((x_rear, 0.0, z_j4), (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        "j4_red_mount": Connector((x_front, 0.0, z_j4), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        "top_cover_mount": Connector((24.0, 0.0, 80.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j3_forearm_housing",
        shape,
        connectors=connectors,
        material="aluminum",
        color=COL_ARM_ORANGE,
    )
