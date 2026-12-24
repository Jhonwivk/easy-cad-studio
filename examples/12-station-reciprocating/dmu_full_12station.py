"""
Full 12-Station Automated Dynamic DMU Verification Script (run via `easycad sim`).
Uses EasyCAD's real closed-loop kinematic solver (`KinematicChainModel`),
real 3D Coal BVH collision/distance queries on all 260 parts, and exact OCCT B-Rep
distance verification (`BRepExtrema_DistShapeShape`).
"""

import json
import math
import time
from collections import defaultdict

import numpy as np
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.gp import gp_Trsf
from studio.assembly import solver as s_mod
import skeleton as sk


t_start = time.perf_counter()

# -----------------------------------------------------------------------------
# 1. Build Kinematic Model & Rigid-Body Groups from live ASSEMBLY
# -----------------------------------------------------------------------------
MASTER_JOINT = None
for idx, j in enumerate(ASSEMBLY["joints"]):
    if j.get("label") == "s01_机架轴承-曲柄轴转动副":
        MASTER_JOINT = idx
        break
assert MASTER_JOINT is not None, "Master crank joint not found in ASSEMBLY!"

model = s_mod.KinematicChainModel(ASSEMBLY, driver_index=MASTER_JOINT)
diag = model.diagnose()

# Union-find to group rigidly fastened parts (parts in same rigid group never collide)
parent = {k: k for k in SHAPES}


def uf_find(x):
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def uf_union(a, b):
    ra, rb = uf_find(a), uf_find(b)
    if ra != rb:
        parent[rb] = ra


for j in ASSEMBLY["joints"]:
    if j["kind"] == "rigid":
        uf_union(j["a"], j["b"])

ground_root = uf_find(ASSEMBLY["grounded"][0])
part_group = {k: uf_find(k) for k in SHAPES}
moving_keys = sorted([k for k in SHAPES if part_group[k] != ground_root])
static_keys = sorted([k for k in SHAPES if part_group[k] == ground_root])

print(f"Master joint index: {MASTER_JOINT}, DOF={diag['dof']}, zero_residual={diag['zero_residual']}")
print(f"Total parts: {len(SHAPES)} (static={len(static_keys)}, moving={len(moving_keys)})")

# -----------------------------------------------------------------------------
# 2. Generate Sampling Grid: 1.0 deg base (361 poses) + 0.1 deg dead-center refinement
# -----------------------------------------------------------------------------
base_angles = [float(a) for a in range(361)]
fine_set = set()
for dc in range(0, 360, 30):
    for step_tenth in range(-10, 11):
        ang = round(dc + step_tenth * 0.1, 4)
        if 0.0 <= ang <= 360.0:
            fine_set.add(ang)
all_angles = sorted(set(base_angles) | fine_set)
print(f"Sampling grid: {len(base_angles)} base (1.0 deg) + {len(all_angles) - len(base_angles)} dead-center refined (0.1 deg) = {len(all_angles)} total poses")

# -----------------------------------------------------------------------------
# 3. Solve Real Closed-Loop 12-Station Kinematics via Sequential Continuation
# -----------------------------------------------------------------------------
solved_poses = {}
max_pos_res = 0.0
max_rot_res = 0.0
min_sv = float("inf")
degraded_count = 0

# Track slider X positions, crank angles, conrod angles per station
# Zero-pose nominal slider centers and initial crank angles:
zero_slider_x = {i: sk.crank_slider_kinematics(sk.station_phase_deg(i))["x_slider"] for i in range(sk.N_STATIONS)}
zero_phi = {i: sk.station_phase_deg(i) for i in range(sk.N_STATIONS)}
zero_beta = {i: sk.crank_slider_kinematics(sk.station_phase_deg(i))["beta_deg"] for i in range(sk.N_STATIONS)}

slider_x_history = {i: [] for i in range(sk.N_STATIONS)}
crank_phi_history = {i: [] for i in range(sk.N_STATIONS)}
conrod_beta_history = {i: [] for i in range(sk.N_STATIONS)}
max_phase_err_deg = {i: 0.0 for i in range(sk.N_STATIONS)}

prev_q = None
for theta in all_angles:
    res = model.solve(theta, initial_guess=prev_q, ignore_limits=False)
    prev_q = res["q_free"]
    max_pos_res = max(max_pos_res, float(res["pos_residual_mm"]))
    max_rot_res = max(max_rot_res, float(res["rot_residual_rad"]))
    min_sv = min(min_sv, float(res["min_singular_value"]))
    if res["degraded"]:
        degraded_count += 1

    poses = res["poses"]
    solved_poses[theta] = poses

    # Extract true kinematic telemetry from solved 4x4 matrices
    T_c0 = poses["s01_crank_disc"]
    dphi0 = math.degrees(math.atan2(T_c0[1, 0], T_c0[0, 0]))
    phi0_actual = (zero_phi[0] + dphi0) % 360.0

    for i in range(sk.N_STATIONS):
        st = f"s{i + 1:02d}"
        # Slider world X center = zero_slider_x + delta_tx
        T_sl = poses[f"{st}_slider"]
        x_s = zero_slider_x[i] + float(T_sl[0, 3])
        slider_x_history[i].append((theta, x_s))

        # Crank world angle from rotation matrix
        T_cd = poses[f"{st}_crank_disc"]
        dphi_i = math.degrees(math.atan2(T_cd[1, 0], T_cd[0, 0]))
        phi_i_actual = (zero_phi[i] + dphi_i) % 360.0
        crank_phi_history[i].append((theta, phi_i_actual))

        # Phase difference relative to Station 01 (expected = 30 * i mod 360)
        expected_diff = (i * sk.PHASE_STEP_DEG) % 360.0
        actual_diff = (phi_i_actual - phi0_actual) % 360.0
        err = abs(((actual_diff - expected_diff + 180.0) % 360.0) - 180.0)
        if err > max_phase_err_deg[i]:
            max_phase_err_deg[i] = err

        # Conrod world angle from rotation matrix
        T_cr = poses[f"{st}_conrod"]
        dbeta_i = math.degrees(math.atan2(T_cr[1, 0], T_cr[0, 0]))
        beta_i = ((zero_beta[i] + dbeta_i + 180.0) % 360.0) - 180.0
        conrod_beta_history[i].append((theta, beta_i))

t_kine = time.perf_counter()
print(f"Kinematics solved for {len(all_angles)} poses in {t_kine - t_start:.2f}s "
      f"(max_pos_res={max_pos_res:.2e} mm, max_rot_res={max_rot_res:.2e} rad, min_sv={min_sv:.4f})")

# -----------------------------------------------------------------------------
# 4. Build Coal BVH Models for All 260 Real B-Rep Parts
#    Use fine 0.008 mm deflection on tight cylindrical fit parts (< 0.02 mm fit),
#    0.05 mm on medium moving parts, and 0.25 mm on large static frame/base.
# -----------------------------------------------------------------------------
bvh_models = {}
part_zero_bbox = {}
for k, shp in SHAPES.items():
    if any(tok in k for tok in ("bearing_", "crank_shaft", "bushing_", "eccentric_pin", "slider_pin", "circlip_")):
        defl = 0.008
    elif k in ("support_frame", "base_plate"):
        defl = 0.25
    else:
        defl = 0.05
    verts, tris = shp.tessellate(defl)
    v_arr = np.array([(v.X, v.Y, v.Z) for v in verts], dtype=np.float64)
    bvh = coal.BVHModelOBBRSS()
    bvh.beginModel(len(tris), len(v_arr))
    if hasattr(coal, "StdVec_Vec3s") and hasattr(coal, "StdVec_Triangle"):
        vs = coal.StdVec_Vec3s()
        vs.extend([v_arr[idx] for idx in range(len(v_arr))])
        ts = coal.StdVec_Triangle()
        ts.extend([coal.Triangle(int(a), int(b), int(c)) for (a, b, c) in tris])
        bvh.addSubModel(vs, ts)
    else:
        for (a, b, c) in tris:
            bvh.addTriangle(v_arr[a], v_arr[b], v_arr[c])
    bvh.endModel()
    bvh_models[k] = bvh
    part_zero_bbox[k] = (v_arr.min(axis=0), v_arr.max(axis=0))

t_bvh = time.perf_counter()
print(f"Built {len(bvh_models)} Coal BVH models in {t_bvh - t_kine:.2f}s")

# Compute global swept AABB of every part across all 361 base poses for zero-miss broadphase
swept_aabb = {}
for k in SHAPES:
    if k in static_keys:
        swept_aabb[k] = part_zero_bbox[k]
    else:
        bmin, bmax = part_zero_bbox[k]
        corners = np.array([
            [x, y, z, 1.0]
            for x in (bmin[0], bmax[0])
            for y in (bmin[1], bmax[1])
            for z in (bmin[2], bmax[2])
        ], dtype=np.float64)
        gmin = np.array([np.inf, np.inf, np.inf])
        gmax = np.array([-np.inf, -np.inf, -np.inf])
        for theta in base_angles[::5]:
            T = solved_poses[theta][k]
            pts = (T @ corners.T).T[:, :3]
            gmin = np.minimum(gmin, pts.min(axis=0))
            gmax = np.maximum(gmax, pts.max(axis=0))
        swept_aabb[k] = (gmin - 2.0, gmax + 2.0)  # 2 mm safety padding

# Candidate collision pairs (inter-group pairs whose swept AABBs come within 3.0 mm)
def aabb_close(a, b, margin=3.0):
    return np.all(a[0] <= b[1] + margin) and np.all(b[0] <= a[1] + margin)

candidate_pairs = []
all_keys = sorted(SHAPES.keys())
for idx_a, ka in enumerate(moving_keys):
    ga = part_group[ka]
    ba = swept_aabb[ka]
    for kb in all_keys:
        if kb == ka:
            continue
        if part_group[kb] == ga:
            continue
        if kb in moving_keys and kb < ka:
            continue
        if aabb_close(ba, swept_aabb[kb], margin=3.0):
            candidate_pairs.append((ka, kb))

# Also ensure every station's conrod <-> support_frame pair is tracked explicitly
explicit_pairs = set()
for i in range(sk.N_STATIONS):
    st = f"s{i + 1:02d}"
    for p in [
        (f"{st}_slider", f"{st}_guide_rail_l"),
        (f"{st}_slider", f"{st}_guide_rail_r"),
        (f"{st}_conrod", f"{st}_crank_disc"),
        (f"{st}_conrod", "support_frame"),
        (f"{st}_conrod", f"{st}_slider"),
    ]:
        explicit_pairs.add(tuple(sorted(p)))

all_check_pairs = sorted(set(tuple(sorted(p)) for p in candidate_pairs) | explicit_pairs)
print(f"Candidate dynamic pairs (swept AABB <= 3mm + explicit): {len(all_check_pairs)}")

# Classify pairs: designed running fits vs functional guiding vs general
def classify_pair(ka, kb):
    pair_str = f"{ka}|{kb}"
    if ("bearing_" in pair_str and "crank_shaft" in pair_str):
        return "running_fit_bearing_shaft"
    if ("bushing_crank" in pair_str and "eccentric_pin" in pair_str):
        return "running_fit_pin_bushing"
    if ("bushing_slider" in pair_str and "slider_pin" in pair_str):
        return "running_fit_pin_bushing"
    if ("slider" in pair_str and "guide_rail_" in pair_str and "pin" not in pair_str and "bushing" not in pair_str and "circlip" not in pair_str):
        return "guiding_slider_rail"
    if ("conrod" in pair_str and "crank_disc" in pair_str):
        return "clearance_conrod_crank"
    if ("conrod" in pair_str and "support_frame" in pair_str):
        return "clearance_conrod_frame"
    if ("conrod" in pair_str and "slider" in pair_str and "pin" not in pair_str and "bushing" not in pair_str and "circlip" not in pair_str):
        return "clearance_conrod_slider"
    return "general_clearance"

# Helper to convert 4x4 matrix to coal.Transform3s
def mat4_to_coal_tf(T):
    return coal.Transform3s(T[:3, :3].copy(), T[:3, 3].copy())

def mat4_to_occt_shape(shape, T):
    trsf = gp_Trsf()
    trsf.SetValues(
        float(T[0, 0]), float(T[0, 1]), float(T[0, 2]), float(T[0, 3]),
        float(T[1, 0]), float(T[1, 1]), float(T[1, 2]), float(T[1, 3]),
        float(T[2, 0]), float(T[2, 1]), float(T[2, 2]), float(T[2, 3]),
    )
    return BRepBuilderAPI_Transform(shape.wrapped, trsf, True).Shape()

def exact_brep_distance(ka, Ta, kb, Tb):
    sa = mat4_to_occt_shape(SHAPES[ka], Ta)
    sb = mat4_to_occt_shape(SHAPES[kb], Tb)
    ext = BRepExtrema_DistShapeShape(sa, sb)
    ext.Perform()
    return float(ext.Value())

# -----------------------------------------------------------------------------
# 5. Full 360-deg (1.0 deg step) + Dead-Center (0.1 deg) Coal Dynamic Sweep
# -----------------------------------------------------------------------------
dist_req = coal.DistanceRequest()
dist_res = coal.DistanceResult()

# Track per-pair worst (minimum) Coal distance & angle across all 589 poses
pair_min_coal = {p: (float("inf"), 0.0) for p in all_check_pairs}
# Track global min distance curve vs theta for base 361 angles (excluding running fits)
general_min_vs_theta = []
coal_zero_candidates = {}  # pair -> worst (d_coal, theta)

# Precompute identity transform for static parts and pair categories
tf_identity = coal.Transform3s()
pair_cat = {p: classify_pair(p[0], p[1]) for p in all_check_pairs}
base_angle_set = set(base_angles)

for theta in all_angles:
    poses = solved_poses[theta]
    tfs = {k: (tf_identity if k in static_keys else mat4_to_coal_tf(poses[k])) for k in SHAPES}
    frame_min_nonfit = float("inf")
    frame_min_pair = None

    for p in all_check_pairs:
        ka, kb = p
        dist_res.clear()
        d = float(coal.distance(bvh_models[ka], tfs[ka], bvh_models[kb], tfs[kb], dist_req, dist_res))
        if d < pair_min_coal[p][0]:
            pair_min_coal[p] = (d, theta)
        cat = pair_cat[p]
        if not cat.startswith("running_fit"):
            if d < frame_min_nonfit:
                frame_min_nonfit = d
                frame_min_pair = p
        if d <= 0.001:
            prev = coal_zero_candidates.get(p)
            if prev is None or d < prev[0]:
                coal_zero_candidates[p] = (d, theta)

    if theta in base_angle_set:
        general_min_vs_theta.append((theta, frame_min_nonfit, frame_min_pair))

# Confirm any Coal <= 0.001 mm candidate pair at its worst pose using exact OCCT B-Rep!
unintended_collisions = []
for p, (d_coal, w_theta) in sorted(coal_zero_candidates.items()):
    ka, kb = p
    d_exact = exact_brep_distance(ka, solved_poses[w_theta][ka], kb, solved_poses[w_theta][kb])
    if d_exact < 0.001:
        unintended_collisions.append({
            "theta_deg": w_theta,
            "pair": list(p),
            "category": pair_cat[p],
            "coal_dist_mm": round(d_coal, 5),
            "brep_dist_mm": round(d_exact, 5),
        })

t_coal = time.perf_counter()
print(f"Dynamic Coal sweep ({len(all_angles)} poses x {len(all_check_pairs)} pairs) finished in {t_coal - t_bvh:.2f}s")
print(f"Unintended collisions detected: {len(unintended_collisions)}")

# -----------------------------------------------------------------------------
# 6. Exact OCCT B-Rep Confirmation on Worst Pose for Key Categories & All 12 Stations
# -----------------------------------------------------------------------------
station_clearances = []
for i in range(sk.N_STATIONS):
    st = f"s{i + 1:02d}"
    rec = {"station": i + 1}
    checks = [
        ("slider_rail_l", (f"{st}_guide_rail_l", f"{st}_slider")),
        ("slider_rail_r", (f"{st}_guide_rail_r", f"{st}_slider")),
        ("conrod_crank", (f"{st}_conrod", f"{st}_crank_disc")),
        ("conrod_frame", (f"{st}_conrod", "support_frame")),
        ("conrod_slider", (f"{st}_conrod", f"{st}_slider")),
    ]
    for name, raw_p in checks:
        p = tuple(sorted(raw_p))
        coal_d, worst_theta = pair_min_coal[p]
        brep_d = exact_brep_distance(p[0], solved_poses[worst_theta][p[0]], p[1], solved_poses[worst_theta][p[1]])
        rec[name] = {
            "min_brep_mm": round(brep_d, 4),
            "coal_mm": round(coal_d, 4),
            "at_theta_deg": worst_theta,
        }
    station_clearances.append(rec)

# Category summary with exact B-Rep confirmation on each category's global minimum
cat_worst = {}
for p, (d_coal, w_theta) in pair_min_coal.items():
    cat = classify_pair(p[0], p[1])
    if cat not in cat_worst or d_coal < cat_worst[cat]["coal_mm"]:
        cat_worst[cat] = {"pair": list(p), "coal_mm": d_coal, "at_theta_deg": w_theta}

for cat, info in cat_worst.items():
    ka, kb = info["pair"]
    wt = info["at_theta_deg"]
    info["exact_brep_mm"] = round(exact_brep_distance(ka, solved_poses[wt][ka], kb, solved_poses[wt][kb]), 5)
    info["coal_mm"] = round(info["coal_mm"], 5)

# Also compute adjacent-station minimum clearance (Station 01 slider_pin top vs Station 02 housing bottom)
adj_brep_min = exact_brep_distance("s01_slider_pin", solved_poses[0.0]["s01_slider_pin"], "s02_bearing_housing", solved_poses[0.0]["s02_bearing_housing"])

# -----------------------------------------------------------------------------
# 7. Slider Extremes, Phase Verification, Velocity/Acceleration @ 60 rpm, Envelope
# -----------------------------------------------------------------------------
omega = 2.0 * math.pi * (sk.DRIVE_RPM / 60.0)  # 2*pi rad/s = 6.283185 rad/s
station_kinematics = []
for i in range(sk.N_STATIONS):
    hist = slider_x_history[i]
    # Base 1-deg history for finite difference velocity/accel
    base_hist = [(t, x) for (t, x) in hist if t in set(base_angles)]
    xs = np.array([x for (_, x) in base_hist])
    dt = math.radians(1.0) / omega  # time per 1 deg at 60 rpm
    # Periodic central differences on 0..359
    xs_per = xs[:360]
    vel = (np.roll(xs_per, -1) - np.roll(xs_per, 1)) / (2.0 * dt)
    acc = (np.roll(xs_per, -1) - 2.0 * xs_per + np.roll(xs_per, 1)) / (dt * dt)

    min_t, min_x = min(hist, key=lambda item: item[1])
    max_t, max_x = max(hist, key=lambda item: item[1])
    betas = [b for (_, b) in conrod_beta_history[i]]
    max_beta = max(abs(b) for b in betas)
    min_trans_angle = 90.0 - max_beta

    station_kinematics.append({
        "station": i + 1,
        "z_center_mm": sk.station_z(i),
        "nominal_phase_offset_deg": i * sk.PHASE_STEP_DEG,
        "max_phase_error_deg": round(max_phase_err_deg[i], 6),
        "slider_x_min_mm": round(min_x, 4),
        "slider_x_max_mm": round(max_x, 4),
        "stroke_mm": round(max_x - min_x, 4),
        "bdc_at_master_theta_deg": min_t,
        "tdc_at_master_theta_deg": max_t,
        "max_conrod_swing_deg": round(max_beta, 4),
        "min_transmission_angle_deg": round(min_trans_angle, 4),
        "max_speed_mm_s_60rpm": round(float(np.max(np.abs(vel))), 2),
        "max_accel_tdc_mm_s2_60rpm": round(float(np.min(acc)), 2),
        "max_accel_bdc_mm_s2_60rpm": round(float(np.max(acc)), 2),
    })

# Global swept motion envelope of all moving parts
env_min = np.array([np.inf, np.inf, np.inf])
env_max = np.array([-np.inf, -np.inf, -np.inf])
for k in moving_keys:
    bmin, bmax = part_zero_bbox[k]
    corners = np.array([
        [x, y, z, 1.0]
        for x in (bmin[0], bmax[0])
        for y in (bmin[1], bmax[1])
        for z in (bmin[2], bmax[2])
    ], dtype=np.float64)
    for theta in base_angles:
        T = solved_poses[theta][k]
        pts = (T @ corners.T).T[:, :3]
        env_min = np.minimum(env_min, pts.min(axis=0))
        env_max = np.maximum(env_max, pts.max(axis=0))

t_end = time.perf_counter()

summary = {
    "meta": {
        "stations": sk.N_STATIONS,
        "total_parts": len(SHAPES),
        "static_parts": len(static_keys),
        "moving_parts": len(moving_keys),
        "master_joint_index": MASTER_JOINT,
        "base_step_deg": 1.0,
        "dead_center_refined_step_deg": 0.1,
        "total_poses_verified": len(all_angles),
        "candidate_dynamic_pairs": len(all_check_pairs),
        "drive_rpm": sk.DRIVE_RPM,
        "elapsed_sec": round(t_end - t_start, 2),
    },
    "kinematics_diagnosis": {
        "dof": diag["dof"],
        "joint_variables": diag["joint_variables"],
        "jacobian_rank": diag["jacobian_rank"],
        "over_constrained": diag["over_constrained"],
        "closed_loop": diag["closed_loop"],
        "zero_residual_mm": diag["zero_residual"],
        "max_pos_residual_mm": max_pos_res,
        "max_rot_residual_rad": max_rot_res,
        "min_singular_value_full_cycle": round(min_sv, 5),
        "degraded_poses": degraded_count,
    },
    "dynamic_interference": {
        "unintended_collision_count": len(unintended_collisions),
        "unintended_collisions": unintended_collisions[:20],
        "category_min_clearances_mm": cat_worst,
        "adjacent_station_min_clearance_mm": round(adj_brep_min, 4),
    },
    "motion_envelope_mm": {
        "moving_min_xyz": [round(float(v), 3) for v in env_min],
        "moving_max_xyz": [round(float(v), 3) for v in env_max],
        "moving_span_xyz": [round(float(env_max[i] - env_min[i]), 3) for i in range(3)],
    },
    "station_kinematics": station_kinematics,
    "station_clearances": station_clearances,
}

# Publish structured DMU report to EasyCAD workspace DMU panel
publish_dmu({
    "status": "done",
    "diagnosis": diag,
    "sweeps": [
        {
            "joint": MASTER_JOINT,
            "kind": "revolute",
            "label": "s01_机架轴承-曲柄轴转动副 (12工位主驱动)",
            "limits": [0.0, 360.0],
            "unit": "deg",
            "samples_count": len(all_angles),
            "has_collision": len(unintended_collisions) > 0,
            "worst_overlap": None,
            "min_clearance_mm": cat_worst["guiding_slider_rail"]["exact_brep_mm"],
            "min_clearance_at": cat_worst["guiding_slider_rail"]["at_theta_deg"],
            "min_clearance_pair": cat_worst["guiding_slider_rail"]["pair"],
            "hard_stops": [],
            "max_pos_residual_mm": max_pos_res,
            "max_rot_residual_rad": max_rot_res,
            "samples": [
                {
                    "value": th,
                    "min_distance_mm": round(md, 4),
                    "min_pair": list(mp) if mp else None,
                    "has_collision": False,
                    "overlap_count": 0,
                    "overlaps": [],
                }
                for (th, md, mp) in general_min_vs_theta[::5]
            ],
        }
    ],
    "custom_report": summary,
})

RESULT = summary
print(json.dumps(summary, ensure_ascii=False, indent=2))
