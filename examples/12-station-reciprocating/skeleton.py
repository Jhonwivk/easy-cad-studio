"""
Global parametric skeleton for the 12-Station Phase-Synchronized Crank-Slider
Reciprocating Mechanical System.

Units: mm, deg. Coordinate system: Z-up.
  X: Slider reciprocating axis (+X away from crank center)
  Y: Lateral axis in crank plane
  Z: Crank rotation axis & station array axis (Station i at Z = 80*(i-1))
"""

import math

# =============================================================================
# 1. Core Design Parameters (Nominal Specifications)
# =============================================================================
N_STATIONS = 12
STATION_PITCH = 80.0          # mm, center-to-center Z spacing
PHASE_STEP_DEG = 30.0         # deg, phase advance between adjacent stations
DRIVE_RPM = 60.0              # rpm, nominal master drive speed

# Crank mechanism
D_CRANK = 80.0                # mm, crank disc outer diameter
R_CRANK = D_CRANK / 2.0       # 40.0 mm
T_CRANK = 8.0                 # mm, crank disc thickness (Z: 0..8)
R_ECC = 25.0                  # mm, crank eccentricity / throw
D_SHAFT = 16.0                # mm, crank shaft nominal diameter
D_PIN_ECC = 10.0              # mm, eccentric pin nominal diameter

# Connecting rod
L_ROD = 100.0                 # mm, center-to-center distance
W_ROD = 14.0                  # mm, shank width
T_ROD = 6.0                   # mm, thickness (Z: 10..16)
D_ROD_EYE_OD = 20.0           # mm, outer diameter of both rod eyes
D_BUSHING_OD = 14.0           # mm, bronze bushing outer diameter

# Slider
L_SLIDER = 24.0               # mm, slider length (X)
W_SLIDER = 24.0               # mm, slider width (Y)
T_SLIDER = 12.0               # mm, slider thickness (Z: 18..30)
D_PIN_SLIDER = 10.0           # mm, slider connecting pin nominal diameter
THEORETICAL_STROKE = 50.0     # mm, 2 * R_ECC

# Linear guide rails
L_RAIL = 110.0                # mm, effective rail length
RAIL_INNER_SPAN = 25.0        # mm, inner distance between left & right rails
SLIDER_SIDE_GAP = 0.5         # mm, nominal clearance per side: (25-24)/2
RAIL_X_CENTER = L_ROD         # 100.0 mm (midpoint of [75, 125] slider travel)
RAIL_X_MIN = RAIL_X_CENTER - L_RAIL / 2.0   # 45.0 mm
RAIL_X_MAX = RAIL_X_CENTER + L_RAIL / 2.0   # 155.0 mm

# =============================================================================
# 2. Engineering Fit Clearances (Zero-Interference Parametric Fits)
# =============================================================================
FIT_PIN_BUSHING_RAD = 0.05    # mm radial running clearance (0.10 mm diametral)
FIT_LOCATING_RAD = 0.02       # mm radial locating clearance (0.04 mm diametral)
FIT_BOLT_HOLE_RAD = 0.20      # mm radial clearance for M6/M10 through-holes
FIT_CIRCLIP_AXIAL = 0.05      # mm axial clearance in groove
FIT_CIRCLIP_RAD = 0.05        # mm radial clearance to groove bottom

D_BUSHING_ID = D_PIN_ECC + 2.0 * FIT_PIN_BUSHING_RAD        # 10.10 mm
D_ROD_EYE_BORE = D_BUSHING_OD + 2.0 * FIT_LOCATING_RAD      # 14.04 mm
D_CRANK_SHAFT_BORE = D_SHAFT + 2.0 * FIT_LOCATING_RAD       # 16.04 mm
D_CRANK_PIN_BORE = D_PIN_ECC + 2.0 * FIT_LOCATING_RAD       # 10.04 mm
D_SLIDER_PIN_BORE = D_PIN_SLIDER + 2.0 * FIT_LOCATING_RAD   # 10.04 mm

# Bearings (16x32x8 deep-groove ball bearing, 2 per station)
D_BEARING_ID = D_SHAFT + 2.0 * FIT_LOCATING_RAD             # 16.04 mm
D_BEARING_OD = 32.0                                         # mm
W_BEARING = 8.0                                             # mm
D_HOUSING_BORE = D_BEARING_OD + 2.0 * FIT_LOCATING_RAD      # 32.04 mm
D_HOUSING_OD = 46.0                                         # mm

# =============================================================================
# 3. Local Axial Z Layout per Station (Relative to Station Origin Z_i)
# =============================================================================
Z_HOUSING_BOT = -26.0
Z_HOUSING_TOP = -1.5          # 1.5 mm clearance below crank disc (Z=0)

Z_BEARING_LOW_BOT = -24.0
Z_BEARING_LOW_TOP = -16.0     # W = 8.0 mm
Z_BEARING_UP_BOT = -10.0
Z_BEARING_UP_TOP = -2.0       # W = 8.0 mm (6.0 mm spacer rib between bearings)

Z_SHAFT_BOT = -25.5
Z_SHAFT_TOP = 8.5             # 1.5 mm below conrod (Z=10)
Z_SHAFT_SHOULDER_BOT = -1.95  # 0.05 mm above upper bearing inner race (-2.0)

Z_CRANK_BOT = 0.0
Z_CRANK_TOP = T_CRANK         # 8.0 mm

Z_CONROD_BOT = 10.0           # 2.0 mm gap above crank disc
Z_CONROD_TOP = Z_CONROD_BOT + T_ROD  # 16.0 mm
Z_CONROD_MID = (Z_CONROD_BOT + Z_CONROD_TOP) / 2.0  # 13.0 mm

Z_SLIDER_BOT = 18.0           # 2.0 mm gap above conrod
Z_SLIDER_TOP = Z_SLIDER_BOT + T_SLIDER  # 30.0 mm
Z_SLIDER_MID = (Z_SLIDER_BOT + Z_SLIDER_TOP) / 2.0  # 24.0 mm

# Prismatic tongue-and-groove axial retention for slider in guide rails
SLIDER_GROOVE_Z_BOT = 21.5
SLIDER_GROOVE_Z_TOP = 26.5    # 5.0 mm high groove
SLIDER_GROOVE_DEPTH = 2.5     # |Y| = 12.0 -> 9.5 mm
RAIL_TONGUE_Z_BOT = 22.0      # 0.5 mm axial clearance to groove bottom
RAIL_TONGUE_Z_TOP = 26.0      # 0.5 mm axial clearance to groove top (4.0 mm thick)
RAIL_TONGUE_Y_INNER = 10.0    # 0.5 mm lateral clearance to groove floor (9.5 mm)
RAIL_WALL_Y_INNER = RAIL_INNER_SPAN / 2.0  # 12.5 mm (0.5 mm clearance to slider 12.0)
RAIL_WALL_Y_OUTER = 24.5      # 12.0 mm solid rail wall

# Eccentric pin & slider pin axial spans (with retaining circlip grooves)
Z_ECC_PIN_BOT = 0.0
Z_ECC_PIN_TOP = 17.8
Z_ECC_GROOVE_BOT = 16.4       # 0.4 mm above conrod top (16.0)
Z_ECC_GROOVE_TOP = 17.4       # 1.0 mm wide groove
Z_ECC_CIRCLIP_MID = 16.9      # circlip thickness 0.90 mm -> [16.45, 17.35]

Z_SLIDER_PIN_BOT = 8.2        # 1.8 mm below conrod bottom (10.0)
Z_SLIDER_PIN_TOP = 31.5       # 1.5 mm head above slider top (30.0)
Z_SLIDER_GROOVE_BOT = 8.6
Z_SLIDER_GROOVE_TOP = 9.6     # 0.4 mm below conrod bottom (10.0)
Z_SLIDER_CIRCLIP_MID = 9.1    # circlip thickness 0.90 mm -> [8.65, 9.55]

D_CIRCLIP_GROOVE = 8.6        # mm groove diameter on Ø10 pin
D_CIRCLIP_ID = D_CIRCLIP_GROOVE + 2.0 * FIT_CIRCLIP_RAD  # 8.70 mm
D_CIRCLIP_OD = 14.0           # mm outer diameter
T_CIRCLIP = 0.90              # mm thickness

# =============================================================================
# 4. Frame, Mounting & Base Geometry
# =============================================================================
FRAME_REAR_MOUNT_X = -48.0    # Front face of rear frame spine (8 mm clear of crank R=40)
FRAME_REAR_WALL_T = 16.0      # Rear spine wall X: [-64, -48]
FRAME_REAR_BACK_X = FRAME_REAR_MOUNT_X - FRAME_REAR_WALL_T  # -64.0 mm
FRAME_REAR_RIB_BACK_X = -76.0 # Stiffening side ribs X: [-76, -64]
FRAME_REAR_HALF_Y = 38.0      # Rear spine Y: [-38, +38]

HOUSING_BOLT_Y = 23.0         # 2x M6 bolts per bearing housing at Y = ±23 (clear of rear ribs)
HOUSING_BOLT_Z = -13.75       # Mid-height of bearing housing flange

RAIL_COL_X1 = 60.0            # Front-side rail column pair 1 center X
RAIL_COL_X2 = 140.0           # Front-side rail column pair 2 center X
RAIL_COL_W_X = 16.0           # Column X width: [52,68] and [132,148]
RAIL_COL_Y_INNER = 38.0       # Inner face of rail columns (mount face for rail lugs)
RAIL_COL_Y_OUTER = 54.0       # Outer face of rail columns (16 mm thick)

# Base & Frame Z bounds
Z_BASE_BOT = -60.0
Z_BASE_TOP = -40.0            # Base plate thickness = 20.0 mm
Z_FRAME_BOT = Z_BASE_TOP      # -40.0 mm
Z_FRAME_FLANGE_TOP = -28.0    # 2.0 mm below Station 1 housing bottom (-26.0)
Z_FRAME_COL_TOP = (N_STATIONS - 1) * STATION_PITCH + 58.0   # 880 + 58 = 938.0 mm
Z_FRAME_TOP = Z_FRAME_COL_TOP + 12.0                        # 950.0 mm

BASE_X_MIN = -96.0
BASE_X_MAX = 176.0
BASE_Y_HALF = 76.0

# M10 Base-to-Frame Bolt Coordinates (6 bolts, all clear of vertical columns)
BASE_BOLT_POSITIONS = [
    (-62.0, -50.0),
    (-62.0, +50.0),
    (100.0, -50.0),
    (100.0, +50.0),
    (160.0, -50.0),
    (160.0, +50.0),
]
D_BOLT_M10 = 10.0
L_BOLT_M10 = 22.0
D_BOLT_M10_HEAD = 16.0
H_BOLT_M10_HEAD = 8.0

# M6 Station Mounting Bolts (2 per housing + 2 per rail = 6 per station)
D_BOLT_M6 = 6.0
L_BOLT_M6 = 22.0              # Passes through 16 mm frame wall + 6 mm into bracket/lug
D_BOLT_M6_HEAD = 10.0
H_BOLT_M6_HEAD = 5.5


# =============================================================================
# 5. Exact Crank-Slider Kinematics Helpers
# =============================================================================
def station_z(index: int) -> float:
    """Return global Z origin for 0-based station index (0..11)."""
    return index * STATION_PITCH


def station_phase_deg(index: int, master_theta_deg: float = 0.0) -> float:
    """Return crank angle phi_i (deg) for 0-based station index."""
    return master_theta_deg + index * PHASE_STEP_DEG


def crank_slider_kinematics(phi_deg: float) -> dict[str, float]:
    """
    Exact planar crank-slider kinematics for crank angle phi_deg (CCW from +X).
    Returns:
      phi_deg: crank angle (deg)
      x_pin, y_pin: eccentric pin center (mm)
      x_slider: slider pin center X (mm)
      beta_deg: connecting rod angle from +X (deg)
      rod_rel_crank_deg: angle of conrod relative to crank (beta - phi)
      slider_rel_rod_deg: angle of slider relative to conrod (-beta)
    """
    phi = math.radians(phi_deg)
    x_pin = R_ECC * math.cos(phi)
    y_pin = R_ECC * math.sin(phi)
    sin_beta = -y_pin / L_ROD
    cos_beta = math.sqrt(max(0.0, 1.0 - sin_beta * sin_beta))
    beta = math.atan2(sin_beta, cos_beta)
    x_slider = x_pin + L_ROD * cos_beta
    beta_deg = math.degrees(beta)
    return {
        "phi_deg": phi_deg,
        "x_pin": x_pin,
        "y_pin": y_pin,
        "x_slider": x_slider,
        "beta_deg": beta_deg,
        "rod_rel_crank_deg": beta_deg - phi_deg,
        "slider_rel_rod_deg": -beta_deg,
    }
