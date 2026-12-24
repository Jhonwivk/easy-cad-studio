"""J2 Main Lower Arm Casting (03_J2大臂组件)."""
import build123d as b3d


def _extrude_xz_y(face_xy: b3d.Face, y_min: float, y_max: float) -> b3d.Shape:
    """Extrude a 2D face defined in (u=X, v=Z) across Y in [y_min, y_max]."""
    solid_xy = b3d.extrude(b3d.Plane.XY.offset(-y_max) * face_xy, y_max - y_min)
    return b3d.Rot(90.0, 0.0, 0.0) * solid_xy


def build():
    # 1. Lower J2 rotary hub (Y = -44..+44, R = 62)
    hub_cyl = (
        b3d.Rot(90.0, 0.0, 0.0)
        * b3d.Cylinder(62.0, J2_ARM_POS_Y - J2_ARM_NEG_Y)
    )

    # 2. Idle bearing journal extending into waist +Y cheek bore (Y = +44..+74, R = 33)
    # Waist +Y cheek bore is R = 37 -> 4 mm radial clearance; bearing cap is at Y = +76 -> 2 mm axial clearance
    idle_journal = (
        b3d.Pos(0.0, 59.0, 0.0)
        * b3d.Rot(90.0, 0.0, 0.0)
        * b3d.Cylinder(33.0, 30.0)
    )

    # 3. Main tapered cast arm beam (Z = 0..280, Y = -35..+35, widened +6 mm from 64 to 70 mm)
    # Kept 100 mm below J3 axis (Z = 380) so J3 forearm clears cleanly across full [-60, +65] deg pitch!
    beam_half_y = 35.0
    beam_pts = [
        (-52.0, 0.0),
        (52.0, 0.0),
        (38.0, 280.0),
        (-38.0, 280.0),
    ]
    beam_face = b3d.make_face(b3d.Polygon(*beam_pts))
    beam = _extrude_xz_y(beam_face, -beam_half_y, beam_half_y)

    # 4. Offset shoulder bridge flaring from main beam out to +Y J3 elbow cheek (Z = 236..280)
    bridge = b3d.Pos(0.0, 55.0, 236.0) * b3d.Box(
        74.0,
        74.0,
        44.0,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )
    # Lower angled gusset rib under bridge (Z = 192..238, Y = 30..88)
    gusset_pts = [
        (30.0, 192.0),
        (88.0, 238.0),
        (30.0, 238.0),
    ]
    gusset_yz = b3d.Plane.YZ.offset(-28.0) * b3d.make_face(b3d.Polygon(*gusset_pts))
    gusset = b3d.extrude(gusset_yz, 56.0)

    # 5. Upper J3 elbow cheek strictly at Y = +64..+92 rising from Z = 238 to J3 hub (Z = 380, R = 52)
    cheek_pts = [
        (-37.0, 238.0),
        (37.0, 238.0),
        (52.0, L2),
        (-52.0, L2),
    ]
    cheek_profile = b3d.make_face(b3d.Polygon(*cheek_pts)) + (
        b3d.Pos(0.0, L2) * b3d.Circle(52.0)
    )
    j3_cheek = _extrude_xz_y(cheek_profile, J3_CHEEK_INNER_Y, J3_CHEEK_OUTER_Y)

    shape = hub_cyl + idle_journal + beam + bridge + gusset + j3_cheek

    # 6. Sculpted cast lightening pockets on +Y face (two bays separated by rib, 12 mm deep from Y = +35)
    for z_lo, z_hi in ((84.0, 156.0), (174.0, 232.0)):
        pocket_pts = [
            (-24.0, z_lo),
            (24.0, z_lo),
            (20.0, z_hi),
            (-20.0, z_hi),
        ]
        p_face = b3d.make_face(b3d.Polygon(*pocket_pts))
        p_cut = _extrude_xz_y(p_face, beam_half_y - 12.0, beam_half_y + 1.0)
        shape = shape - p_cut

    # 7. Harness channel recess on -Y face (covered by j2_arm_cover flush at Y = -35, 12 mm deep)
    recess_pts = [
        (-22.0, 114.0),
        (22.0, 114.0),
        (19.0, 232.0),
        (-19.0, 232.0),
    ]
    recess_cut = _extrude_xz_y(
        b3d.make_face(b3d.Polygon(*recess_pts)),
        -(beam_half_y + 4.0),
        -(beam_half_y - 12.0),
    )
    shape = shape - recess_cut

    # 7b. Sculpted lightening & stiffening rib groove along the +X sloped side wall
    # +X wall connects (X=52, Z=0) to (X=38, Z=280): X(z) = 52 - 0.05*z, outward normal (+280, 0, +14)
    z_groove_mid = 158.0
    x_groove_mid = 52.0 - 0.05 * z_groove_mid
    wall_plane = b3d.Plane(
        origin=(x_groove_mid, 0.0, z_groove_mid),
        x_dir=(0.0, 1.0, 0.0),
        z_dir=(280.0, 0.0, 14.0),
    )
    groove_depth = 10.0
    groove_width = 26.0
    groove_len = 148.0
    groove_slot_2d = b3d.Rot(0.0, 0.0, 90.0) * b3d.make_face(
        b3d.SlotOverall(groove_len, groove_width)
    )
    groove_cut = b3d.extrude(
        wall_plane.offset(-groove_depth) * groove_slot_2d,
        groove_depth + 4.0,
        dir=wall_plane.z_dir,
    )
    shape = shape - groove_cut

    # Two integral transverse stiffening ribs inside the +X lightening groove (recessed 3 mm below wall)
    for rib_offset in (-28.0, 28.0):
        rib = (
            wall_plane
            * b3d.Pos(0.0, rib_offset, -groove_depth - 1.0)
            * b3d.Box(
                groove_width + 2.0,
                6.0,
                groove_depth - 2.0,
                align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
            )
        )
        shape = shape + rib

    # 8. J3 elbow coaxial bore through +Y cheek (R = 26)
    j3_bore = (
        b3d.Pos(0.0, 78.0, L2)
        * b3d.Rot(90.0, 0.0, 0.0)
        * b3d.Cylinder(26.0, 40.0)
    )
    shape = shape - j3_bore

    # 9. Central cable bore through J2 lower hub (R = 22)
    j2_bore = (
        b3d.Pos(0.0, 0.0, 0.0)
        * b3d.Rot(90.0, 0.0, 0.0)
        * b3d.Cylinder(22.0, 160.0)
    )
    shape = shape - j2_bore

    connectors = {
        "j2_mount": Connector((0.0, J2_ARM_NEG_Y, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
        "cover_mount": Connector((0.0, -beam_half_y, 173.0), (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
        "j3_red_mount": Connector((0.0, J3_CHEEK_INNER_Y, L2), (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
        "j3_motor_mount": Connector((0.0, J3_CHEEK_OUTER_Y, L2), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "j2_main_arm",
        shape,
        connectors=connectors,
        material="aluminum",
        color=COL_ARM_ORANGE,
    )
