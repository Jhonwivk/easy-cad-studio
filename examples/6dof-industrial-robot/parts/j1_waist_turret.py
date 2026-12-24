"""J1 Rotating Waist Turret Casting (02_J1旋转腰座组件)."""
import math
import build123d as b3d


def _make_cheek(y_min: float, y_max: float, hub_r: float, x_back: float) -> b3d.Shape:
    """Build a sculpted shoulder cheek spanning y_min..y_max rising to J2 hub."""
    thickness = y_max - y_min
    z_base = WAIST_FLANGE_H
    cx = J2_X
    cz = J2_Z_LOCAL

    # Base-to-hub tapered polygon in XZ (y=0 plane, then extruded along Y)
    pts = [
        (x_back, z_base - 1.0),
        (cx + hub_r - 2.0, z_base - 1.0),
        (cx + hub_r, cz),
        (cx - hub_r, cz),
        (x_back, z_base + 24.0),
    ]
    # Note: Plane.XZ has normal -Y (right-handed: X=+X, Y=+Z, Z=-Y).
    # Build on Plane.XZ offset to y_min, extrude along -normal (+Y) by thickness.
    # Even simpler & unambiguous: build in XY plane (u=X, v=Z) and rotate -90 around X,
    # Wait: Rot(90, 0, 0) maps (x, y, z) -> (x, -z, y)!
    # Let's verify: (1,0,0)->(1,0,0), (0,1,0)->(0,0,1), (0,0,1)->(0,-1,0).
    # So extruding from z = -y_max to z = -y_min in local XY, then Rot(90,0,0) maps z -> -y => y in [y_min, y_max]!
    poly_face = b3d.make_face(b3d.Polygon(*pts))
    hub_circle = b3d.Pos(cx, cz) * b3d.Circle(hub_r)
    profile = poly_face + hub_circle

    solid_xy = b3d.extrude(b3d.Plane.XY.offset(-y_max) * profile, thickness)
    return b3d.Rot(90.0, 0.0, 0.0) * solid_xy


def build():
    # 1. Rotary bottom flange (z = 0..18, R = 96)
    base_flange = b3d.Cylinder(
        WAIST_FLANGE_R,
        WAIST_FLANGE_H,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )

    # 2. Rear structural deck & service housing (X = -66..4, Y = -44..44, z = 18..72)
    rear_block = b3d.Pos(-31.0, 0.0, WAIST_FLANGE_H) * b3d.Box(
        70.0,
        88.0,
        54.0,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )
    rear_top_edges = rear_block.edges().filter_by(lambda e: abs(e.center().Z - 72.0) < 0.5)
    rear_block = b3d.chamfer(rear_top_edges, 6.0)

    # 3. Cantilevered base bridge connecting rotary flange cleanly out to -Y and +Y cheeks
    # Spans X = -12..136, Y = -104..-56 (under -Y cheek) and Y = +46..+76 (under +Y cheek), z = 18..34
    neg_bridge = b3d.Pos(56.0, -78.0, WAIST_FLANGE_H - 1.0) * b3d.Box(
        136.0,
        52.0,
        18.0,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )
    pos_bridge = b3d.Pos(56.0, 61.0, WAIST_FLANGE_H - 1.0) * b3d.Box(
        136.0,
        30.0,
        18.0,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )
    # Center front lip between cheeks at z = 18..30, X = 10..62 (leaves bolt at (84, 0) open!)
    mid_deck = b3d.Pos(28.0, 0.0, WAIST_FLANGE_H - 1.0) * b3d.Box(
        56.0,
        104.0,
        14.0,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )

    # 4. Left (+Y) and Right (-Y) shoulder yoke cheeks
    neg_cheek = _make_cheek(J2_CHEEK_NEG_OUTER_Y, J2_CHEEK_NEG_INNER_Y, 64.0, -10.0)
    pos_cheek = _make_cheek(J2_CHEEK_POS_INNER_Y, J2_CHEEK_POS_OUTER_Y, 58.0, -6.0)

    shape = base_flange + rear_block + neg_bridge + pos_bridge + mid_deck + neg_cheek + pos_cheek

    # 5. Trim bottom cleanly at z = 0 in case any bridge extended below z = 18
    # (none do, bridges start at z = 17 inside the z = 0..18 flange)

    # 6. J2 coaxial bores through both cheeks (R = 37 -> Ø74, gives 4 mm clearance to Ø66 idle journal)
    j2_bore = (
        b3d.Pos(J2_X, 0.0, J2_Z_LOCAL)
        * b3d.Rot(90.0, 0.0, 0.0)
        * b3d.Cylinder(37.0, 240.0)
    )
    shape = shape - j2_bore

    # 7. Central hollow cable pass-through bore at base center (R = 26)
    center_bore = b3d.Pos(0.0, 0.0, -1.0) * b3d.Cylinder(
        26.0, 42.0, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    shape = shape - center_bore

    # 8. 4 J1 flange bolt clearance holes (Ø9.0 for M8 shanks)
    for ang in J1_BOLT_ANGLES_DEG:
        bx, by = polar_xy(J1_BOLT_PCD_R, ang)
        hole = b3d.Pos(bx, by, -1.0) * b3d.Cylinder(
            J1_BOLT_HOLE_D / 2.0,
            WAIST_FLANGE_H + 4.0,
            align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
        )
        shape = shape - hole

    connectors = {
        "j1_base": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "rear_cover": Connector((WAIST_REAR_X, 0.0, 45.0), (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        "j2_red_mount": Connector(
            (J2_X, J2_CHEEK_NEG_INNER_Y, J2_Z_LOCAL), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)
        ),
        "j2_motor_mount": Connector(
            (J2_X, J2_CHEEK_NEG_OUTER_Y, J2_Z_LOCAL), (0.0, -1.0, 0.0), (1.0, 0.0, 0.0)
        ),
        "j2_cap_mount": Connector(
            (J2_X, J2_CHEEK_POS_OUTER_Y, J2_Z_LOCAL), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)
        ),
    }
    for idx, ang in enumerate(J1_BOLT_ANGLES_DEG, start=1):
        bx, by = polar_xy(J1_BOLT_PCD_R, ang)
        connectors[f"bolt_{idx}"] = Connector(
            (bx, by, WAIST_FLANGE_H), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        )

    return define_part(
        "j1_waist_turret",
        shape,
        connectors=connectors,
        material="aluminum",
        color=COL_ARM_ORANGE,
    )
