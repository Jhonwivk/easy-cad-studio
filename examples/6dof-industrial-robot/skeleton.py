"""6-Axis Industrial Robot Arm — Global Skeleton Parameters & Hardpoints.

Coordinate System (mm, Z-up):
- Origin (0, 0, 0): Center of fixed base mounting flange bottom face (Z = 0).
- +Z: Vertical upward (J1 axis).
- +X: Forward reach direction (J4 & J6 axes in zero pose).
- +Y: Robot left side (J2, J3, J5 pitch axes).
"""
import math

# =============================================================================
# Industrial Paint & Metal Color Palette
# =============================================================================
COL_ARM_ORANGE = "#e85d1a"     # Industrial safety orange (cast aluminum arms)
COL_CAST_DARK = "#2f3542"      # Dark graphite cast iron (base & wrist body)
COL_MOTOR_DARK = "#374151"     # Matte dark charcoal (servo motor housings)
COL_REDUCER = "#4b5563"        # Precision gunmetal steel (RV / harmonic reducers)
COL_ALU_RAW = "#cbd5e1"        # CNC machined aluminum (bearing caps, jaws, adapters)
COL_STEEL_BRIGHT = "#b8c2cc"   # Stainless steel (flanges, guide rails, bolts)
COL_COVER_POLY = "#1f2937"     # Industrial matte black ABS (covers & grommets)
COL_GRIPPER_BODY = "#334155"   # Hard-anodized slate aluminum (gripper body)
COL_BRASS = "#d4a84f"          # Brass industrial connectors & fittings
COL_RUBBER = "#23272f"         # Anti-slip black elastomer (finger pads)

# =============================================================================
# Kinematic Chain Hardpoints (World Zero Pose, mm)
# =============================================================================
BASE_TOP_Z = 140.0             # Base pedestal top flange face
J1_RED_H = 52.0                # J1 RV reducer height
J1_TOP_Z = BASE_TOP_Z + J1_RED_H  # 192.0 mm (J1 revolute mating plane)

J2_X = 80.0                    # Forward shoulder offset a1
J2_Z = 300.0                   # Shoulder height d1
J2_Z_LOCAL = J2_Z - J1_TOP_Z   # 108.0 mm above J1 mating plane

L2 = 380.0                     # Main arm length (J2 -> J3)
J3_X = J2_X                    # 80.0 mm
J3_Z = J2_Z + L2               # 680.0 mm

A3_OFFSET_Z = 40.0             # Forearm vertical offset from J3 to J4 axis
J4_Z = J3_Z + A3_OFFSET_Z      # 720.0 mm

J3_FRONT_X_LOCAL = 135.0       # Forearm housing front flange from J3 X
J4_RED_L = 32.0                # J4 harmonic reducer length
J4_TUBE_START_X = J3_X + J3_FRONT_X_LOCAL + J4_RED_L  # 80 + 135 + 32 = 247.0 mm

D4_WRIST = 400.0               # J3 X -> J5 X along +X
J5_X = J3_X + D4_WRIST         # 480.0 mm
J4_TUBE_TO_J5 = J5_X - J4_TUBE_START_X  # 233.0 mm

L5_BODY = 56.0                 # J5 center -> J6 reducer mounting face
J6_RED_L = 16.0                # J6 harmonic reducer length
J6_FLANGE_L = 14.0             # J6 ISO tool flange length
J6_FACE_X = J5_X + L5_BODY + J6_RED_L + J6_FLANGE_L   # 566.0 mm

GRIP_ADAPTER_L = 12.0          # Gripper adapter plate thickness
GRIP_BODY_L = 48.0             # Parallel gripper actuator body length
GRIP_RAIL_DEPTH = 6.0          # Recess depth into gripper body front
GRIP_RAIL_PROTRUSION = 4.0     # Rail protrusion forward of body face
GRIP_RAIL_FACE_X = J6_FACE_X + GRIP_ADAPTER_L + GRIP_BODY_L + GRIP_RAIL_PROTRUSION  # 630.0 mm

# =============================================================================
# Joint Y-Stack & Structural Dimensions (mm)
# =============================================================================
# Base pedestal & anchor bolts
BASE_FLANGE_R = 138.0
BASE_FLANGE_H = 24.0
BASE_BOLT_PCD_R = 122.0
BASE_BOLT_ANGLES_DEG = (45.0, 135.0, 225.0, 315.0)
BASE_BOLT_HOLE_D = 13.0        # M12 shank (12.0) -> 0.5 mm radial clearance
BASE_BORE_R = 58.0             # Recess bore for J1 motor (OD 88 -> 14 mm clearance)
BASE_REAR_BOX_X = -126.0       # Rear connector box outer face

# J1 motor (mounted below J1 reducer inside base bore)
J1_MOTOR_OD = 88.0
J1_MOTOR_L = 78.0

# J1 waist turret & J1 flange bolts
WAIST_FLANGE_R = 96.0
WAIST_FLANGE_H = 18.0
J1_BOLT_PCD_R = 84.0
J1_BOLT_ANGLES_DEG = (0.0, 135.0, 180.0, 225.0)
J1_BOLT_HOLE_D = 9.0           # M8 shank (8.0) -> 0.5 mm radial clearance
WAIST_REAR_X = -66.0           # Rear service face for dust cover

# J2 shoulder Y-stack (around Y = 0)
J2_CHEEK_NEG_OUTER_Y = -104.0  # -Y cheek outer face (J2 motor mount)
J2_CHEEK_NEG_INNER_Y = -74.0   # -Y cheek inner face (J2 reducer mount)
J2_ARM_NEG_Y = -44.0           # J2 reducer output / J2 arm -Y face
J2_ARM_POS_Y = 44.0            # J2 arm +Y face
J2_CHEEK_POS_INNER_Y = 46.0    # +Y idle cheek inner face (2 mm clearance to arm)
J2_CHEEK_POS_OUTER_Y = 76.0    # +Y idle cheek outer face (J2 bearing cap mount)
J2_RED_L = J2_ARM_NEG_Y - J2_CHEEK_NEG_INNER_Y  # 30.0 mm
J2_RED_OD = 124.0
J2_MOTOR_OD = 90.0
J2_MOTOR_L = 90.0
J2_CAP_OD = 98.0
J2_CAP_L = 18.0

# J3 elbow Y-stack (around Y = 0)
J3_ARM_HALF_Y = 38.0           # J3 forearm symmetric width: Y = -38..+38 (76 mm)
J3_RED_L = 26.0                # J3 reducer: Y = +38..+64
J3_CHEEK_INNER_Y = J3_ARM_HALF_Y + J3_RED_L     # +64.0 mm
J3_CHEEK_OUTER_Y = J3_CHEEK_INNER_Y + 28.0      # +92.0 mm
J3_RED_OD = 100.0
J3_MOTOR_OD = 78.0
J3_MOTOR_L = 82.0
J3_CAP_OD = 80.0
J3_CAP_L = 14.0

# J3 forearm & J4 inline drive
J3_REAR_X_LOCAL = -62.0        # J4 motor mounting face behind J3 X
J4_MOTOR_OD = 68.0
J4_MOTOR_L = 74.0
J4_RED_OD = 82.0

# J5 clevis & wrist Y-stack (around Y = 0)
J5_CLEVIS_INNER_Y = 32.0       # Inner clearance width: Y = -32..+32 (64 mm)
J5_CLEVIS_OUTER_Y = 50.0       # Outer clevis cheek faces: Y = ±50 mm
J5_CLEVIS_THROAT_X_LOCAL = 186.0  # 47 mm behind J5 axis (233 - 186)
J5_BODY_HALF_Y = 30.0          # Main body Y = -30..+30 (+ 2 mm thrust collar to -32)
J5_RED_OD = 56.0
J5_RED_L = 22.0
J5_CAP_OD = 52.0
J5_CAP_L = 14.0

# J6 flange & parallel gripper
J6_RED_OD = 54.0
J6_FLANGE_OD = 74.0
GRIP_BOLT_POSITIONS = (        # (Y, Z) offsets on J6/adapter face (clear of gripper Z=±19)
    (16.0, 28.0),
    (-16.0, 28.0),
    (16.0, -28.0),
    (-16.0, -28.0),
)
GRIP_BOLT_HOLE_D = 5.6         # M5 shank (5.0) -> 0.3 mm radial clearance
GRIP_BODY_W_Y = 96.0           # Y = -48..+48
GRIP_BODY_H_Z = 38.0           # Z = -19..+19
GRIP_JAW_Y0 = 22.0             # Jaw carriage center Y at zero pose (pad inner face at Y=10)
GRIP_JAW_STROKE = 14.0         # Slider travel per finger (0..14 mm -> 20..48 mm opening)

# =============================================================================
# Joint Motion Limits (deg for revolute, mm for slider)
# =============================================================================
LIMITS_J1 = (-165.0, 165.0)
LIMITS_J2 = (-65.0, 100.0)
LIMITS_J3 = (-60.0, 65.0)
LIMITS_J4 = (-180.0, 180.0)
LIMITS_J5 = (-110.0, 110.0)
LIMITS_J6 = (-180.0, 180.0)
LIMITS_GRIP = (0.0, GRIP_JAW_STROKE)


def polar_xy(radius: float, angle_deg: float) -> tuple[float, float]:
    rad = math.radians(angle_deg)
    return (radius * math.cos(rad), radius * math.sin(rad))
