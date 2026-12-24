"""Industrial precision rigid kinematics and analytical Jacobian diagnosis powered by CasADi.

Inputs: assembly dicts (grounded, joints, constraints, optional mechanical couplings).
Outputs: exact 4x4 rigid pose transforms, closure residuals (mm / rad), analytical Jacobian SVD
mobility (DOF), over-constraint count, dead-center singularity detection, and velocity bounds
for Lipschitz swept-DMU collision checking.
"""

from __future__ import annotations

from math import inf, isfinite, pi
from typing import Any

import casadi as ca
import numpy as np
from scipy.optimize import least_squares

POS_TOL_MM = 1e-6
ROT_TOL_RAD = 1e-7
_SVD_TOL = 1e-6


class _LimitExceededError(ValueError):
    """Raised when an explicit driver value exceeds declared joint limits (never trigger graceful loop drop)."""

JOINT_DOF = {
    "rigid": 0,
    "revolute": 1,
    "slider": 1,
    "cylindrical": 2,
    "ball": 3,
    "planar": 3,
}


def _unit_np(v: Any) -> np.ndarray:
    arr = np.asarray(v, dtype=np.float64)
    n = float(np.linalg.norm(arr))
    if n < 1e-10:
        raise ValueError("轴向量不能为零")
    return arr / n


def _skew_sx(v: ca.SX) -> ca.SX:
    return ca.vertcat(
        ca.horzcat(0, -v[2], v[1]),
        ca.horzcat(v[2], 0, -v[0]),
        ca.horzcat(-v[1], v[0], 0),
    )


def _rodrigues_sx(axis: np.ndarray, angle_rad: ca.SX) -> ca.SX:
    """Exact symbolic Rodrigues rotation matrix for unit axis and angle in radians."""
    k = ca.SX(axis.tolist())
    K = _skew_sx(k)
    I3 = ca.SX.eye(3)
    return I3 + ca.sin(angle_rad) * K + (1 - ca.cos(angle_rad)) * (K @ K)


def _rotvec_sx(vec_rad: ca.SX) -> ca.SX:
    """Symbolic rotation matrix from 3D rotation vector (radians), smooth near zero."""
    theta2 = ca.dot(vec_rad, vec_rad)
    theta = ca.sqrt(theta2 + 1e-18)
    K = _skew_sx(vec_rad)
    # Taylor-safe coefficients: sin(t)/t and (1-cos(t))/t^2
    c1 = ca.if_else(theta2 < 1e-10, 1.0 - theta2 / 6.0, ca.sin(theta) / theta)
    c2 = ca.if_else(theta2 < 1e-10, 0.5 - theta2 / 24.0, (1.0 - ca.cos(theta)) / (theta2 + 1e-18))
    return ca.SX.eye(3) + c1 * K + c2 * (K @ K)


def _joint_transform_sx(joint: dict, q_slice: ca.SX) -> ca.SX:
    """Symbolic 4x4 relative rigid transform from shared zero frame."""
    kind = joint["kind"]
    T = ca.SX.eye(4)
    if kind == "rigid":
        return T
    axis = _unit_np(joint.get("axis") or [0.0, 0.0, 1.0])
    center = np.asarray(joint.get("origin") or [0.0, 0.0, 0.0], dtype=np.float64)
    c_sx = ca.SX(center.tolist())

    if kind == "slider":
        T[0:3, 3] = ca.SX(axis.tolist()) * q_slice[0]
        return T

    if kind == "ball":
        R = _rotvec_sx(q_slice * (pi / 180.0))
        T[0:3, 0:3] = R
        T[0:3, 3] = c_sx - R @ c_sx
        return T

    # revolute, cylindrical, planar all rotate about `axis` by q[0] degrees
    R = _rodrigues_sx(axis, q_slice[0] * (pi / 180.0))
    t = c_sx - R @ c_sx
    if kind == "cylindrical":
        t = t + ca.SX(axis.tolist()) * q_slice[1]
    elif kind == "planar":
        ref = np.zeros(3)
        ref[int(np.argmin(np.abs(axis)))] = 1.0
        u = _unit_np(np.cross(axis, ref))
        w = np.cross(axis, u)
        t = t + ca.SX(u.tolist()) * q_slice[1] + ca.SX(w.tolist()) * q_slice[2]
    T[0:3, 0:3] = R
    T[0:3, 3] = t
    return T


def _inv_se3_sx(T: ca.SX) -> ca.SX:
    R = T[0:3, 0:3]
    p = T[0:3, 3]
    inv = ca.SX.eye(4)
    inv[0:3, 0:3] = R.T
    inv[0:3, 3] = -(R.T @ p)
    return inv


def _rot_error_sx(Ra: ca.SX, Rb: ca.SX) -> ca.SX:
    """SO(3) orientation residual (radians near identity).

    The 3 skew components also vanish at a 180 deg flip, so a fourth term (3 - trace) / 2 makes the
    residual zero only at identity; its gradient is zero at the solution, so DOF/rank diagnosis is unchanged.
    """
    Rerr = Ra.T @ Rb
    return ca.vertcat(
        0.5 * (Rerr[2, 1] - Rerr[1, 2]),
        0.5 * (Rerr[0, 2] - Rerr[2, 0]),
        0.5 * (Rerr[1, 0] - Rerr[0, 1]),
        0.5 * (3.0 - (Rerr[0, 0] + Rerr[1, 1] + Rerr[2, 2])),
    )


def _mate_residual_sx(link: dict, poses: dict[str, ca.SX]) -> tuple[list[ca.SX], list[ca.SX]]:
    """Return (position_residuals_mm, rotation_residuals_rad) for a verified face mate."""
    o = []
    n = []
    for key, ref in zip((link["a"], link["b"]), link["references"], strict=True):
        delta = poses.get(key, ca.SX.eye(4))
        ref_o = ca.SX(list(ref["origin"]))
        ref_d = ca.SX(list(ref["direction"]))
        o.append(delta[0:3, 0:3] @ ref_o + delta[0:3, 3])
        n.append(delta[0:3, 0:3] @ ref_d)
    cross = ca.cross(n[0], n[1])
    kind = link["kind"]
    if kind == "perpendicular":
        return [], [ca.dot(n[0], n[1])]
    if kind == "parallel":
        return [], [cross[0], cross[1], cross[2]]
    sep = o[1] - o[0]
    if kind == "coaxial":
        pos_c = ca.cross(n[0], sep)
        return [pos_c[0], pos_c[1], pos_c[2]], [cross[0], cross[1], cross[2]]
    value = float(link.get("value") or 0.0) if kind == "distance" else 0.0
    # Signed projection preserves smooth differentiability across zero
    dot_proj = ca.dot(sep, n[0])
    # Determine initial sign at zero pose (when value > 0)
    if value > 0.0:
        ref0 = np.asarray(link["references"][0]["origin"], dtype=np.float64)
        ref1 = np.asarray(link["references"][1]["origin"], dtype=np.float64)
        dir0 = np.asarray(link["references"][0]["direction"], dtype=np.float64)
        sign0 = -1.0 if float(np.dot(ref1 - ref0, dir0)) < 0 else 1.0
        pos_err = sign0 * dot_proj - value
    else:
        pos_err = dot_proj
    return [pos_err], [cross[0], cross[1], cross[2]]


def _coupling_joint_indices(coupling: dict, n_joints: int) -> list[int]:
    """Return all valid joint indices participating in a coupling relation."""
    raw: list[int] = []
    if coupling.get("terms"):
        raw.extend(int(t["joint"]) for t in coupling["terms"] if isinstance(t, dict) and t.get("joint") is not None)
    for field in ("joint_a", "joint_b", "joint_sun", "joint_ring", "joint_carrier"):
        if coupling.get(field) is not None:
            raw.append(int(coupling[field]))
    out: list[int] = []
    for idx in raw:
        if 0 <= idx < n_joints and idx not in out:
            out.append(idx)
    return out


def _coupling_residual_sx(
    coupling: dict,
    joint_vars: dict[int, ca.SX],
    joints: list[dict],
) -> ca.SX | None:
    """Symbolic residual for mechanical couplings: gear, phase, rack_pinion, screw, planetary, or general linear terms."""
    kind = coupling.get("kind") or "gear"
    offset = float(coupling.get("offset") or 0.0)

    if coupling.get("terms"):
        expr = ca.SX(offset)
        used = False
        for term in coupling["terms"]:
            j_idx = int(term["joint"])
            coeff = float(term.get("coeff", 1.0))
            if j_idx in joint_vars and int(joint_vars[j_idx].shape[0]) >= 1:
                expr = expr + coeff * joint_vars[j_idx][0]
                used = True
        return expr if used else None

    if kind == "planetary" or (coupling.get("z_sun") is not None and coupling.get("z_ring") is not None):
        zs = float(coupling.get("z_sun") or 1.0)
        zr = float(coupling.get("z_ring") or 1.0)
        expr = ca.SX(offset)
        used = False
        js = coupling.get("joint_sun")
        jr = coupling.get("joint_ring")
        jc = coupling.get("joint_carrier")
        if js is not None and int(js) in joint_vars and int(joint_vars[int(js)].shape[0]) >= 1:
            expr = expr + zs * joint_vars[int(js)][0]
            used = True
        if jr is not None and int(jr) in joint_vars and int(joint_vars[int(jr)].shape[0]) >= 1:
            expr = expr + zr * joint_vars[int(jr)][0]
            used = True
        if jc is not None and int(jc) in joint_vars and int(joint_vars[int(jc)].shape[0]) >= 1:
            expr = expr - (zs + zr) * joint_vars[int(jc)][0]
            used = True
        return expr if used else None

    ja = coupling.get("joint_a")
    jb = coupling.get("joint_b")
    if ja is None or jb is None:
        return None
    ja, jb = int(ja), int(jb)
    if ja not in joint_vars or jb not in joint_vars:
        return None
    if int(joint_vars[ja].shape[0]) < 1 or int(joint_vars[jb].shape[0]) < 1:
        return None
    qa = joint_vars[ja][0]
    qb = joint_vars[jb][0]
    ratio = float(coupling.get("ratio", 1.0))
    if kind in ("gear", "phase", "linear"):
        return qb - ratio * qa + offset
    if kind == "rack_pinion":
        radius = float(coupling.get("radius_mm") or coupling.get("pitch_radius") or ratio)
        if joints[ja]["kind"] == "revolute" and joints[jb]["kind"] == "slider":
            return qb - (qa * (pi / 180.0)) * radius + offset
        if joints[jb]["kind"] == "revolute" and joints[ja]["kind"] == "slider":
            return qa - (qb * (pi / 180.0)) * radius + offset
        return qb - ratio * qa + offset
    if kind == "screw":
        pitch = float(coupling.get("pitch_mm") or coupling.get("lead_mm") or ratio)
        if joints[ja]["kind"] == "revolute" and joints[jb]["kind"] == "slider":
            return qb - (qa / 360.0) * pitch + offset
        if joints[jb]["kind"] == "revolute" and joints[ja]["kind"] == "slider":
            return qa - (qb / 360.0) * pitch + offset
        return qb - ratio * qa + offset
    return qb - ratio * qa + offset


class KinematicChainModel:
    """Compiled CasADi symbolic kinematics + analytical Jacobian for a connected assembly chain."""

    def __init__(
        self,
        assembly: dict,
        driver_index: int | None = None,
        *,
        driver_indices: list[int] | None = None,
    ) -> None:
        if not assembly or assembly.get("issues"):
            raise ValueError("缺少有效关系或存在冲突，请先检查装配")
        self.assembly = assembly
        self.joints: list[dict] = list(assembly.get("joints") or [])
        self.couplings: list[dict] = list(assembly.get("couplings") or [])

        if driver_indices is not None:
            ordered = list(dict.fromkeys(int(idx) for idx in driver_indices))
        elif driver_index is not None:
            ordered = [int(driver_index)]
        else:
            ordered = []
        self.driver_indices: list[int] = ordered
        self.driver_index: int | None = ordered[0] if len(ordered) == 1 else None

        if self.driver_indices:
            active: set[str] = set()
            for idx in self.driver_indices:
                if not 0 <= idx < len(self.joints):
                    raise ValueError("运动副序号不存在")
                if self.joints[idx]["kind"] not in ("slider", "revolute"):
                    raise ValueError("仅可直接驱动移动副或转动副")
                drv = self.joints[idx]
                active.update((drv["a"], drv["b"]))
            while True:
                prev = len(active)
                for j in self.joints:
                    if j["a"] in active or j["b"] in active:
                        active.update((j["a"], j["b"]))
                for c in self.couplings:
                    c_idxs = _coupling_joint_indices(c, len(self.joints))
                    if len(c_idxs) >= 2:
                        c_parts = {pt for idx in c_idxs for pt in (self.joints[idx]["a"], self.joints[idx]["b"])}
                        if c_parts & active:
                            active.update(c_parts)
                if len(active) == prev:
                    break
        else:
            active = set(assembly.get("grounded") or [])
            for j in self.joints:
                active.update((j["a"], j["b"]))

        self.active_parts = sorted(active)
        self.grounds = sorted(set(assembly.get("grounded") or []) & active)
        if not self.grounds:
            raise ValueError("该运动链没有固定基准，不能确定绝对位置")

        self.mates = [
            m for m in (assembly.get("constraints") or []) if ({m["a"], m["b"]} & active)
        ]
        if any(m.get("status") != "verified" for m in self.mates):
            raise ValueError("有未核实的配合面，无法确认机构联动")

        # Spanning tree from grounded bodies + loop-closing edges (Prim-style: exhaust reachable rigid edges
        # before adding each movable edge so welded/fastened multi-part assemblies condense into clean rigid clusters)
        connected = set(self.grounds)
        pending = sorted(
            [i for i, j in enumerate(self.joints) if j["a"] in active and j["b"] in active],
            key=lambda idx: (0 if self.joints[idx]["kind"] == "rigid" else 1, idx),
        )
        self.tree_edges: list[tuple[int, str, str, bool]] = []
        while True:
            rigid_added = True
            while rigid_added:
                rigid_added = False
                for i in list(pending):
                    if self.joints[i]["kind"] != "rigid":
                        continue
                    a, b = self.joints[i]["a"], self.joints[i]["b"]
                    if (a in connected) == (b in connected):
                        continue
                    reverse = b in connected
                    self.tree_edges.append((i, b if reverse else a, a if reverse else b, reverse))
                    pending.remove(i)
                    connected.update((a, b))
                    rigid_added = True
            nonrigid_added = False
            for i in list(pending):
                if self.joints[i]["kind"] == "rigid":
                    continue
                a, b = self.joints[i]["a"], self.joints[i]["b"]
                if (a in connected) == (b in connected):
                    continue
                reverse = b in connected
                self.tree_edges.append((i, b if reverse else a, a if reverse else b, reverse))
                pending.remove(i)
                connected.update((a, b))
                nonrigid_added = True
                break
            if not nonrigid_added:
                break
        self.connected_parts = sorted(connected)
        self.ungrounded_parts = sorted(active - connected)
        if self.driver_indices and self.ungrounded_parts:
            raise ValueError(
                f"存在未连接至固定基准的驱动运动链（未接地零件: {', '.join(self.ungrounded_parts[:6])}）"
            )
        self.loop_joints: list[int] = [
            i for i in pending if self.joints[i]["a"] in connected and self.joints[i]["b"] in connected
        ]
        # Filter active parts/mates/joints to grounded component when diagnosing full assembly
        if not self.driver_indices:
            active = connected
            self.active_parts = sorted(active)
            self.mates = [
                m for m in self.mates if m["a"] in active and m["b"] in active
            ]

        # Rigid cluster condensation: union parts joined by rigid tree edges so stationary/welded parts share 1 pose
        ground_root = self.grounds[0]
        uf_parent: dict[str, str] = {k: (ground_root if k in self.grounds else k) for k in self.connected_parts}

        def _uf_find(x: str) -> str:
            while uf_parent[x] != x:
                uf_parent[x] = uf_parent[uf_parent[x]]
                x = uf_parent[x]
            return x

        for i, parent, child, _ in self.tree_edges:
            if self.joints[i]["kind"] == "rigid":
                rp, rc = _uf_find(parent), _uf_find(child)
                if rp != rc:
                    if rp == ground_root:
                        uf_parent[rc] = rp
                    elif rc == ground_root:
                        uf_parent[rp] = rc
                    else:
                        uf_parent[rc] = rp

        self.ground_cluster = ground_root
        self.cluster_of: dict[str, str] = {k: _uf_find(k) for k in self.connected_parts}
        self.cluster_members: dict[str, list[str]] = {}
        for k, leader in self.cluster_of.items():
            self.cluster_members.setdefault(leader, []).append(k)
        self.moving_leaders: list[str] = sorted(c for c in self.cluster_members if c != self.ground_cluster)

        # Detect Ball-Ball (S-S) two-force links (e.g. steering tie-rods / ARB drop-links) to stabilize passive axial spin
        cluster_nonrigid: dict[str, list[int]] = {c: [] for c in self.moving_leaders}
        for i, j in enumerate(self.joints):
            if j["a"] not in connected or j["b"] not in connected or j["kind"] == "rigid":
                continue
            ca_id, cb_id = self.cluster_of[j["a"]], self.cluster_of[j["b"]]
            if ca_id == cb_id:
                continue
            if ca_id in cluster_nonrigid:
                cluster_nonrigid[ca_id].append(i)
            if cb_id in cluster_nonrigid:
                cluster_nonrigid[cb_id].append(i)
        mated_clusters = {
            self.cluster_of[pt]
            for m in self.mates
            for pt in (m.get("a"), m.get("b"))
            if pt in self.cluster_of
        }
        self.ss_spin_stabilizers: list[tuple[str, list[float], list[float]]] = []
        for c_leader, inc_idxs in cluster_nonrigid.items():
            if len(inc_idxs) == 2 and c_leader not in mated_clusters:
                j0, j1 = self.joints[inc_idxs[0]], self.joints[inc_idxs[1]]
                if j0["kind"] == "ball" and j1["kind"] == "ball" and j0.get("origin") and j1.get("origin"):
                    d_vec = np.asarray(j1["origin"], dtype=np.float64) - np.asarray(j0["origin"], dtype=np.float64)
                    d_norm = float(np.linalg.norm(d_vec))
                    if d_norm > 1.0:
                        d_hat = d_vec / d_norm
                        ref = np.zeros(3, dtype=np.float64)
                        ref[int(np.argmin(np.abs(d_hat)))] = 1.0
                        u0 = _unit_np(np.cross(ref, d_hat))
                        w0 = _unit_np(np.cross(d_hat, u0))
                        self.ss_spin_stabilizers.append((c_leader, u0.tolist(), w0.tolist()))

        # Build symbolic variables: all joint coordinates (for full Jacobian) and free coordinates (given driver(s))
        self.all_var_slices: dict[int, slice] = {}
        self.free_var_slices: dict[int, slice] = {}
        self.free_lower: list[float] = []
        self.free_upper: list[float] = []
        self.all_lower: list[float] = []
        self.all_upper: list[float] = []

        all_sx_list: list[ca.SX] = []
        free_sx_list: list[ca.SX] = []
        n_drv = max(1, len(self.driver_indices))
        driver_sx = ca.SX.sym("q_driver", n_drv)
        self.driver_sx = driver_sx
        driver_pos_map = {idx: pos for pos, idx in enumerate(self.driver_indices)}

        joint_sx_map_full: dict[int, ca.SX] = {}
        joint_sx_map_driven: dict[int, ca.SX] = {}

        all_offset = 0
        free_offset = 0
        for i, j in enumerate(self.joints):
            if j["a"] not in active or j["b"] not in active:
                continue
            dof = JOINT_DOF[j["kind"]]
            if dof == 0:
                joint_sx_map_full[i] = ca.SX.zeros(0, 1)
                joint_sx_map_driven[i] = ca.SX.zeros(0, 1)
                continue
            v_all = ca.SX.sym(f"qa_{i}", dof)
            all_sx_list.append(v_all)
            self.all_var_slices[i] = slice(all_offset, all_offset + dof)
            all_offset += dof
            joint_sx_map_full[i] = v_all
            lo, hi = j.get("limits") or (-inf, inf)
            # A revolute joint spanning >=360 deg (e.g. [0, 360] or [-180, 180]) is continuous full rotation,
            # not a hard physical end-stop; leave passive angle unwrapped so coupled gears/phases never jam at 360 deg.
            if j["kind"] == "revolute" and isfinite(float(lo)) and isfinite(float(hi)) and (float(hi) - float(lo)) >= 360.0 - 1e-6:
                free_lo, free_hi = -inf, inf
            else:
                free_lo, free_hi = float(lo), float(hi)
            for _ in range(dof):
                self.all_lower.append(float(lo))
                self.all_upper.append(float(hi))

            if i in driver_pos_map:
                joint_sx_map_driven[i] = driver_sx[driver_pos_map[i]]
            else:
                v_free = ca.SX.sym(f"qf_{i}", dof)
                free_sx_list.append(v_free)
                self.free_var_slices[i] = slice(free_offset, free_offset + dof)
                free_offset += dof
                joint_sx_map_driven[i] = v_free
                for _ in range(dof):
                    self.free_lower.append(free_lo)
                    self.free_upper.append(free_hi)

        self.q_all_sx = ca.vertcat(*all_sx_list) if all_sx_list else ca.SX.zeros(0, 1)
        self.q_free_sx = ca.vertcat(*free_sx_list) if free_sx_list else ca.SX.zeros(0, 1)
        self.n_all = int(self.q_all_sx.shape[0])
        self.n_free = int(self.q_free_sx.shape[0])

        # Forward kinematics helper (reuses identical symbolic pose reference within each rigid cluster)
        def _build_fk_and_residuals(jmap: dict[int, ca.SX]):
            eye_sx = ca.SX.eye(4)
            poses: dict[str, ca.SX] = {k: eye_sx for k in self.grounds}
            for i, parent, child, reverse in self.tree_edges:
                if self.joints[i]["kind"] == "rigid":
                    poses[child] = poses[parent]
                else:
                    rel = _joint_transform_sx(self.joints[i], jmap[i])
                    poses[child] = poses[parent] @ (_inv_se3_sx(rel) if reverse else rel)
            pos_res: list[ca.SX] = []
            rot_res: list[ca.SX] = []
            pos_owners: list[tuple[str, int]] = []
            rot_owners: list[tuple[str, int]] = []
            for i in self.loop_joints:
                j = self.joints[i]
                rel = _joint_transform_sx(j, jmap[i])
                Ta = poses[j["a"]] @ rel
                Tb = poses[j["b"]]
                dp = Ta[0:3, 3] - Tb[0:3, 3]
                dr = _rot_error_sx(Ta[0:3, 0:3], Tb[0:3, 0:3])
                pos_res.extend([dp[0], dp[1], dp[2]])
                pos_owners.extend([("loop_joint", i)] * 3)
                rot_res.extend([dr[k] for k in range(dr.shape[0])])
                rot_owners.extend([("loop_joint", i)] * int(dr.shape[0]))
            for m_idx, m in enumerate(self.mates):
                mp, mr = _mate_residual_sx(m, poses)
                pos_res.extend(mp)
                pos_owners.extend([("mate", m_idx)] * len(mp))
                rot_res.extend(mr)
                rot_owners.extend([("mate", m_idx)] * len(mr))
            for c_idx, c in enumerate(self.couplings):
                cr = _coupling_residual_sx(c, jmap, self.joints)
                if cr is not None:
                    pos_res.append(cr)
                    pos_owners.append(("coupling", c_idx))
            for s_idx, (c_leader, u0_vec, w0_vec) in enumerate(self.ss_spin_stabilizers):
                Rc = poses[c_leader][0:3, 0:3]
                rot_res.append(ca.dot(Rc @ ca.SX(u0_vec), ca.SX(w0_vec)))
                rot_owners.append(("ss_spin", s_idx))
            return poses, pos_res, rot_res, pos_owners + rot_owners

        # Driven system (driver fixed to q_driver, solve q_free)
        poses_d, pos_d, rot_d, _ = _build_fk_and_residuals(joint_sx_map_driven)
        self.n_pos_res = len(pos_d)
        self.n_rot_res = len(rot_d)
        # Scale rotation residuals (rad -> ~100 mm lever equivalent) for balanced Gauss-Newton conditioning
        self._rot_weight = 100.0
        res_d_vec = ca.vertcat(*pos_d, *[r * self._rot_weight for r in rot_d]) if (pos_d or rot_d) else ca.SX.zeros(0, 1)
        pos_d_vec = ca.vertcat(*pos_d) if pos_d else ca.SX.zeros(0, 1)
        rot_d_vec = ca.vertcat(*rot_d) if rot_d else ca.SX.zeros(0, 1)

        jac_d_free = ca.jacobian(res_d_vec, self.q_free_sx) if (res_d_vec.shape[0] > 0 and self.n_free > 0) else ca.SX.zeros(res_d_vec.shape[0], self.n_free)
        jac_d_drv = ca.jacobian(res_d_vec, driver_sx) if res_d_vec.shape[0] > 0 else ca.SX.zeros(0, 1)

        self.part_keys = sorted(poses_d.keys())
        # Only compile 4x4 poses for distinct moving rigid-cluster leaders; broadcast to cluster members in O(1)
        leaders_flat_sx = (
            ca.vertcat(*[ca.reshape(poses_d[c].T, 16, 1) for c in self.moving_leaders])
            if self.moving_leaders
            else ca.SX.zeros(0, 1)
        )

        self._f_res = ca.Function("f_res", [self.q_free_sx, driver_sx], [res_d_vec, pos_d_vec, rot_d_vec])
        self._f_jac_free = ca.Function("f_jac_free", [self.q_free_sx, driver_sx], [jac_d_free])
        self._f_jac_drv = ca.Function("f_jac_drv", [self.q_free_sx, driver_sx], [jac_d_drv])
        self._f_poses = ca.Function("f_poses", [self.q_free_sx, driver_sx], [leaders_flat_sx])

        # Partition jac_d_free sparsity into decoupled sub-mechanism blocks for fast O(K) parallel loop solving
        self._blocks: list[dict[str, Any]] = []
        n_res_total = int(res_d_vec.shape[0])
        if n_res_total > 0 and self.n_free > 0:
            sp = jac_d_free.sparsity()
            col_to_rows: list[list[int]] = [[] for _ in range(self.n_free)]
            row_to_cols: list[list[int]] = [[] for _ in range(n_res_total)]
            sp_rows = list(sp.row())
            sp_colind = list(sp.colind())
            for col in range(self.n_free):
                for row in sp_rows[sp_colind[col] : sp_colind[col + 1]]:
                    col_to_rows[col].append(int(row))
                    row_to_cols[int(row)].append(col)
            seen_cols: set[int] = set()
            seen_rows: set[int] = set()
            comps: list[tuple[list[int], list[int]]] = []
            for start_col in range(self.n_free):
                if start_col in seen_cols or not col_to_rows[start_col]:
                    continue
                q_cols = [start_col]
                seen_cols.add(start_col)
                c_list: list[int] = []
                r_list: list[int] = []
                while q_cols:
                    cc = q_cols.pop()
                    c_list.append(cc)
                    for rr in col_to_rows[cc]:
                        if rr not in seen_rows:
                            seen_rows.add(rr)
                            r_list.append(rr)
                            for nc in row_to_cols[rr]:
                                if nc not in seen_cols:
                                    seen_cols.add(nc)
                                    q_cols.append(nc)
                if r_list and c_list:
                    comps.append((sorted(r_list), sorted(c_list)))
            # Only compile sub-block functions when there are >=2 decoupled blocks (e.g. 12 stations)
            if len(comps) >= 2 and len(seen_rows) == n_res_total:
                for b_idx, (r_idxs, c_idxs) in enumerate(comps):
                    xb_sx = ca.SX.sym(f"xb_{b_idx}", len(c_idxs))
                    q_sub = ca.SX.zeros(self.n_free, 1)
                    for loc_i, glob_c in enumerate(c_idxs):
                        q_sub[glob_c] = xb_sx[loc_i]
                    rb_all = self._f_res(q_sub, driver_sx)[0]
                    rb_sx = ca.vertcat(*[rb_all[r] for r in r_idxs])
                    jb_sx = ca.jacobian(rb_sx, xb_sx)
                    self._blocks.append(
                        {
                            "rows": r_idxs,
                            "cols": c_idxs,
                            "f_res": ca.Function(f"f_bres_{b_idx}", [xb_sx, driver_sx], [rb_sx]),
                            "f_jac": ca.Function(f"f_bjac_{b_idx}", [xb_sx, driver_sx], [jb_sx]),
                        }
                    )

        # Full-system analytical Jacobian J_all(q_all) for DOF & singularity diagnosis
        _, pos_all, rot_all, all_owners = _build_fk_and_residuals(joint_sx_map_full)
        self._all_row_owners: list[tuple[str, int]] = all_owners
        res_all_vec = ca.vertcat(*pos_all, *rot_all) if (pos_all or rot_all) else ca.SX.zeros(0, 1)
        jac_all = ca.jacobian(res_all_vec, self.q_all_sx) if (res_all_vec.shape[0] > 0 and self.n_all > 0) else ca.SX.zeros(res_all_vec.shape[0], self.n_all)
        self._f_res_all = ca.Function("f_res_all", [self.q_all_sx], [res_all_vec])
        self._f_jac_all = ca.Function("f_jac_all", [self.q_all_sx], [jac_all])

        # Single forward-mode AD directional tangent pass (`ca.jtimes`) across moving cluster leaders ONLY
        q_comb = ca.vertcat(self.q_free_sx, driver_sx)
        dq_sx = ca.SX.sym("dq_comb", int(q_comb.shape[0]))
        vel_chunks: list[ca.SX] = []
        for c_leader in self.moving_leaders:
            T_c = poses_d[c_leader]
            p_c = T_c[0:3, 3]
            R_c = T_c[0:3, 0:3]
            v_lin_sx = ca.jtimes(p_c, q_comb, dq_sx)
            dR_sx = ca.reshape(ca.jtimes(ca.reshape(R_c, 9, 1), q_comb, dq_sx), 3, 3)
            W_sx = dR_sx @ R_c.T
            w_ang_sx = ca.vertcat(W_sx[2, 1], W_sx[0, 2], W_sx[1, 0])
            vel_chunks.extend([v_lin_sx, w_ang_sx])
        vel_vec_sx = ca.vertcat(*vel_chunks) if vel_chunks else ca.SX.zeros(0, 1)
        self._f_leader_vels = ca.Function("f_leader_vels", [self.q_free_sx, driver_sx, dq_sx], [vel_vec_sx])

    def eval_poses(self, q_free: np.ndarray, driver_value: float | list[float]) -> dict[str, np.ndarray]:
        drv_vec = [float(v) for v in driver_value] if isinstance(driver_value, (list, tuple, np.ndarray)) else [float(driver_value)]
        raw = np.asarray(self._f_poses(q_free.tolist(), drv_vec), dtype=np.float64).reshape(-1)
        eye4 = np.eye(4, dtype=np.float64)
        out: dict[str, np.ndarray] = {}
        for k in self.cluster_members.get(self.ground_cluster, ()):
            out[k] = eye4
        for idx, c_leader in enumerate(self.moving_leaders):
            mat = raw[idx * 16 : (idx + 1) * 16].reshape(4, 4)
            for k in self.cluster_members[c_leader]:
                out[k] = mat
        return out

    def solve(
        self,
        driver_value: float,
        *,
        initial_guess: np.ndarray | None = None,
        ignore_limits: bool = False,
    ) -> dict[str, Any]:
        if self.driver_index is None:
            raise ValueError("未指定单个驱动运动副")
        return self.solve_multi(
            {self.driver_index: float(driver_value)},
            initial_guess=initial_guess,
            ignore_limits=ignore_limits,
        )

    def _homotopy_from_zero(
        self, drv_vec: list[float], lo: np.ndarray, hi: np.ndarray, steps: int = 36
    ) -> np.ndarray | None:
        """Newton homotopy H(x, t) = r(x) - (1 - t) r(x0) starting at the as-built pose x0 = 0."""
        x = np.clip(np.zeros(self.n_free, dtype=np.float64), lo, hi)

        def res(xv: np.ndarray) -> np.ndarray:
            return np.asarray(self._f_res(xv.tolist(), drv_vec)[0], dtype=np.float64).reshape(-1)

        r0 = res(x)
        if not np.all(np.isfinite(r0)):
            return None
        eye = 1e-10 * np.eye(self.n_free)
        for k in range(1, steps + 1):
            target = (1.0 - k / steps) * r0
            for _ in range(12):
                h = res(x) - target
                if float(np.max(np.abs(h))) <= POS_TOL_MM * 0.1:
                    break
                J = np.asarray(self._f_jac_free(x.tolist(), drv_vec), dtype=np.float64)
                try:
                    dx = -np.linalg.solve(J.T @ J + eye, J.T @ h)
                except np.linalg.LinAlgError:
                    return None
                if not np.all(np.isfinite(dx)):
                    return None
                n0 = float(np.dot(h, h))
                alpha = 1.0
                while alpha >= 1e-4:
                    cand = np.clip(x + alpha * dx, lo, hi)
                    hc = res(cand) - target
                    if float(np.dot(hc, hc)) < n0:
                        x = cand
                        break
                    alpha *= 0.5
                else:
                    break
        return x

    def solve_multi(
        self,
        driver_values: dict[int, float],
        *,
        initial_guess: np.ndarray | None = None,
        ignore_limits: bool = False,
    ) -> dict[str, Any]:
        if not self.driver_indices:
            raise ValueError("未指定驱动运动副")
        drv_vec: list[float] = []
        for idx in self.driver_indices:
            if idx not in driver_values:
                raise ValueError(f"缺少运动副 #{idx} 的驱动值")
            val = float(driver_values[idx])
            driver = self.joints[idx]
            if not ignore_limits and driver.get("limits") is not None:
                lo_d, hi_d = driver["limits"]
                if not (float(lo_d) - 1e-9 <= val <= float(hi_d) + 1e-9):
                    raise _LimitExceededError(f"运动副 #{idx} 的驱动值超出定义的行程")
            drv_vec.append(val)

        if self.n_free == 0:
            q_sol = np.zeros(0, dtype=np.float64)
            res_w, res_p, res_r = self._f_res([], drv_vec)
            pos_err = float(np.max(np.abs(np.asarray(res_p, dtype=np.float64)))) if self.n_pos_res else 0.0
            rot_err = float(np.max(np.abs(np.asarray(res_r, dtype=np.float64)))) if self.n_rot_res else 0.0
            if pos_err > POS_TOL_MM or rot_err > ROT_TOL_RAD:
                raise ValueError("该位置未能满足全部已定义的连接与配合，保留上一姿态")
            return {
                "poses": self.eval_poses(q_sol, drv_vec),
                "q_free": q_sol,
                "pos_residual_mm": pos_err,
                "rot_residual_rad": rot_err,
                "min_singular_value": inf,
                "degraded": False,
                "degraded_joints": [],
            }

        x0 = (
            np.asarray(initial_guess, dtype=np.float64).copy()
            if initial_guess is not None and len(initial_guess) == self.n_free
            else np.zeros(self.n_free, dtype=np.float64)
        )
        # Warm-start 2-joint linear/gear/phase/rack/screw couplings from driver values (supports star & daisy-chains)
        if initial_guess is None and self.couplings:
            known_q: dict[int, float] = {idx: float(driver_values[idx]) for idx in self.driver_indices}
            for _ in range(len(self.couplings) + 1):
                progressed = False
                for c in self.couplings:
                    if c.get("terms") or c.get("kind") == "planetary":
                        continue
                    ja, jb = c.get("joint_a"), c.get("joint_b")
                    if ja is None or jb is None:
                        continue
                    ja, jb = int(ja), int(jb)
                    if ja in known_q and jb not in known_q and jb in self.free_var_slices:
                        sl = self.free_var_slices[jb]
                        if sl.stop - sl.start == 1:
                            ck = c.get("kind") or "gear"
                            off = float(c.get("offset") or 0.0)
                            rat = float(c.get("ratio", 1.0))
                            qa_v = known_q[ja]
                            if ck == "rack_pinion":
                                rad = float(c.get("radius_mm") or c.get("pitch_radius") or rat)
                                if self.joints[ja]["kind"] == "revolute" and self.joints[jb]["kind"] == "slider":
                                    qb_v = (qa_v * (pi / 180.0)) * rad - off
                                elif self.joints[jb]["kind"] == "revolute" and self.joints[ja]["kind"] == "slider":
                                    qb_v = (qa_v + off) / max(1e-12, (pi / 180.0) * rad)
                                else:
                                    qb_v = rat * qa_v - off
                            elif ck == "screw":
                                pit = float(c.get("pitch_mm") or c.get("lead_mm") or rat)
                                if self.joints[ja]["kind"] == "revolute" and self.joints[jb]["kind"] == "slider":
                                    qb_v = (qa_v / 360.0) * pit - off
                                elif self.joints[jb]["kind"] == "revolute" and self.joints[ja]["kind"] == "slider":
                                    qb_v = ((qa_v + off) / max(1e-12, pit)) * 360.0
                                else:
                                    qb_v = rat * qa_v - off
                            else:
                                qb_v = rat * qa_v - off
                            x0[sl.start] = qb_v
                            known_q[jb] = qb_v
                            progressed = True
                if not progressed:
                    break

        lo = np.array(self.free_lower, dtype=np.float64)
        hi = np.array(self.free_upper, dtype=np.float64)
        if ignore_limits:
            lo = np.full(self.n_free, -inf)
            hi = np.full(self.n_free, inf)
        else:
            x0 = np.clip(x0, lo, hi)

        def eval_err(x_vec: np.ndarray) -> tuple[np.ndarray, float, float]:
            rw, rp, rr = self._f_res(x_vec.tolist(), drv_vec)
            rw_np = np.asarray(rw, dtype=np.float64).reshape(-1)
            rp_np = np.asarray(rp, dtype=np.float64).reshape(-1)
            rr_np = np.asarray(rr, dtype=np.float64).reshape(-1)
            pe = float(np.max(np.abs(rp_np))) if rp_np.size else 0.0
            re = float(np.max(np.abs(rr_np))) if rr_np.size else 0.0
            return rw_np, pe, re

        rw0, pe0, re0 = eval_err(x0)
        q_sol = x0
        pe, re = pe0, re0

        # Block-diagonal decoupled sub-loop solver when >=2 independent mechanism blocks exist
        if rw0.size > 0 and (pe > POS_TOL_MM or re > ROT_TOL_RAD) and self._blocks:
            x_blk_all = x0.copy()
            for blk in self._blocks:
                c_idxs = blk["cols"]
                f_bres = blk["f_res"]
                f_bjac = blk["f_jac"]
                nb = len(c_idxs)
                xb = x_blk_all[c_idxs].copy()
                lob = lo[c_idxs]
                hib = hi[c_idxs]
                eye_b = 1e-10 * np.eye(nb)
                for _ in range(20):
                    rb = np.asarray(f_bres(xb.tolist(), drv_vec), dtype=np.float64).reshape(-1)
                    if float(np.max(np.abs(rb))) <= POS_TOL_MM * 0.1:
                        break
                    Jb = np.asarray(f_bjac(xb.tolist(), drv_vec), dtype=np.float64).reshape(len(blk["rows"]), nb)
                    try:
                        dxb = -np.linalg.solve(Jb.T @ Jb + eye_b, Jb.T @ rb)
                    except np.linalg.LinAlgError:
                        break
                    if not np.all(np.isfinite(dxb)):
                        break
                    n0 = float(np.dot(rb, rb))
                    alpha = 1.0
                    ok_step = False
                    while alpha >= 1e-4:
                        cand_b = np.clip(xb + alpha * dxb, lob, hib)
                        rb_c = np.asarray(f_bres(cand_b.tolist(), drv_vec), dtype=np.float64).reshape(-1)
                        if float(np.dot(rb_c, rb_c)) < n0:
                            xb = cand_b
                            ok_step = True
                            break
                        alpha *= 0.5
                    if not ok_step:
                        break
                rb_chk = np.asarray(f_bres(xb.tolist(), drv_vec), dtype=np.float64).reshape(-1)
                if float(np.max(np.abs(rb_chk))) > POS_TOL_MM:
                    nr_b = len(blk["rows"])
                    sol_b = least_squares(
                        lambda xv, _f=f_bres: np.asarray(_f(xv.tolist(), drv_vec), dtype=np.float64).reshape(-1),
                        xb,
                        jac=lambda xv, _j=f_bjac, _nr=nr_b, _nb=nb: np.asarray(
                            _j(xv.tolist(), drv_vec), dtype=np.float64
                        ).reshape(_nr, _nb),
                        bounds=(lob, hib),
                        ftol=1e-13,
                        xtol=1e-13,
                        gtol=1e-13,
                        max_nfev=120,
                    )
                    xb = sol_b.x
                x_blk_all[c_idxs] = xb
            _, pe_b, re_b = eval_err(x_blk_all)
            q_sol, pe, re = x_blk_all, pe_b, re_b

        if rw0.size > 0 and (pe > POS_TOL_MM or re > ROT_TOL_RAD):
            # Fast damped Newton-Raphson with analytical CasADi Jacobian first
            x_cur = x0.copy()
            for _ in range(20):
                r_vec, pe_c, re_c = eval_err(x_cur)
                if pe_c <= POS_TOL_MM * 0.1 and re_c <= ROT_TOL_RAD * 0.1:
                    q_sol, pe, re = x_cur, pe_c, re_c
                    break
                J = np.asarray(self._f_jac_free(x_cur.tolist(), drv_vec), dtype=np.float64)
                # Solve min ||J dx + r||^2 + lambda ||dx||^2
                JTJ = J.T @ J + 1e-10 * np.eye(self.n_free)
                try:
                    dx = -np.linalg.solve(JTJ, J.T @ r_vec)
                except np.linalg.LinAlgError:
                    break
                if not np.all(np.isfinite(dx)):
                    break
                # Backtracking line search
                norm0 = float(np.dot(r_vec, r_vec))
                alpha = 1.0
                accepted = False
                while alpha >= 1e-4:
                    cand = np.clip(x_cur + alpha * dx, lo, hi)
                    r_cand, pe_cand, re_cand = eval_err(cand)
                    if float(np.dot(r_cand, r_cand)) < norm0:
                        x_cur = cand
                        pe, re = pe_cand, re_cand
                        q_sol = x_cur
                        accepted = True
                        break
                    alpha *= 0.5
                if not accepted:
                    break

            # Trust-region least_squares with exact analytical Jacobian as robust fallback
            if pe > POS_TOL_MM or re > ROT_TOL_RAD:
                sol = least_squares(
                    lambda xv: np.asarray(self._f_res(xv.tolist(), drv_vec)[0], dtype=np.float64).reshape(-1),
                    q_sol,
                    jac=lambda xv: np.asarray(self._f_jac_free(xv.tolist(), drv_vec), dtype=np.float64),
                    bounds=(lo, hi),
                    ftol=1e-13,
                    xtol=1e-13,
                    gtol=1e-13,
                    max_nfev=150,
                )
                _, pe_s, re_s = eval_err(sol.x)
                if (pe_s <= POS_TOL_MM and re_s <= ROT_TOL_RAD) or (pe_s <= pe and re_s <= re):
                    q_sol, pe, re = sol.x, pe_s, re_s

        if (pe > POS_TOL_MM or re > ROT_TOL_RAD) and initial_guess is None and rw0.size > 0:
            # Cold start from a far pose (e.g. phase offsets between identical stations): follow the
            # residual homotopy r(x) = (1 - t) r(x_zero) from the as-built pose so every loop stays on its branch.
            x_h = self._homotopy_from_zero(drv_vec, lo, hi)
            if x_h is not None:
                _, pe_h, re_h = eval_err(x_h)
                if pe_h <= POS_TOL_MM and re_h <= ROT_TOL_RAD:
                    q_sol, pe, re = x_h, pe_h, re_h

        if pe > POS_TOL_MM or re > ROT_TOL_RAD:
            raise ValueError("该位置未能满足全部已定义的连接与配合，保留上一姿态")

        # Evaluate passive-joint Jacobian singular value for dead-center detection
        min_sv = inf
        if self.n_free > 0 and (self.n_pos_res + self.n_rot_res) > 0:
            J_free = np.asarray(self._f_jac_free(q_sol.tolist(), drv_vec), dtype=np.float64)
            if J_free.size > 0:
                svals = np.linalg.svd(J_free, compute_uv=False)
                if svals.size > 0:
                    min_sv = float(svals[-1])

        return {
            "poses": self.eval_poses(q_sol, drv_vec),
            "q_free": q_sol,
            "pos_residual_mm": pe,
            "rot_residual_rad": re,
            "min_singular_value": min_sv,
            "degraded": False,
            "degraded_joints": [],
        }

    def part_velocity_bounds(
        self,
        q_free: np.ndarray,
        driver_value: float,
        part_radii: dict[str, float],
        *,
        part_centers: dict[str, np.ndarray] | None = None,
        poses: dict[str, np.ndarray] | None = None,
    ) -> dict[str, float]:
        """Compute instantaneous linear speed upper bound (mm per unit driver) for each part.

        Uses exact implicit function theorem dq_free/dq_drv = -J_free^+ J_drv and part pose Jacobians.
        When `part_centers` (zero-pose bounding-sphere centers) and `poses` are supplied, evaluates
        the tight rigid-body bound ||v_origin + omega x (R c_0)|| + ||omega|| * r_local, avoiding
        lever-arm inflation for parts far from the world origin.
        """
        dq_comb = np.zeros(self.n_free + 1, dtype=np.float64)
        dq_comb[-1] = 1.0
        if self.n_free > 0 and (self.n_pos_res + self.n_rot_res) > 0:
            J_free = np.asarray(self._f_jac_free(q_free.tolist(), [driver_value]), dtype=np.float64)
            J_drv = np.asarray(self._f_jac_drv(q_free.tolist(), [driver_value]), dtype=np.float64).reshape(-1)
            if J_free.size > 0:
                dq_free, *_ = np.linalg.lstsq(J_free, -J_drv, rcond=1e-6)
                dq_comb[: self.n_free] = dq_free

        speeds: dict[str, float] = {}
        for k in self.cluster_members.get(self.ground_cluster, ()):
            speeds[k] = 0.0
        if not self.moving_leaders:
            return speeds

        vel_raw = np.asarray(
            self._f_leader_vels(q_free.tolist(), [driver_value], dq_comb.tolist()),
            dtype=np.float64,
        ).reshape(-1)
        for idx, c_leader in enumerate(self.moving_leaders):
            base = idx * 6
            v_lin = vel_raw[base : base + 3]
            w_ang = vel_raw[base + 3 : base + 6]
            w_norm = float(np.linalg.norm(w_ang))
            v_norm = float(np.linalg.norm(v_lin))
            for k in self.cluster_members[c_leader]:
                radius = float(part_radii.get(k, 100.0))
                if part_centers is not None and poses is not None and k in part_centers and k in poses:
                    rc0 = poses[k][:3, :3] @ part_centers[k]
                    v_center = v_lin + np.cross(w_ang, rc0)
                    speed = float(np.linalg.norm(v_center) + w_norm * radius)
                else:
                    speed = float(v_norm + w_norm * radius)
                speeds[k] = speed if isfinite(speed) else 0.0
        return speeds

    def _eval_rank_and_res(self, q_vec: np.ndarray) -> tuple[np.ndarray, np.ndarray | None, int, float, float, float]:
        r_vec = np.asarray(self._f_res_all(q_vec.tolist()), dtype=np.float64).reshape(-1)
        n_c = int(r_vec.size)
        if n_c > 0 and self.n_all > 0:
            J = np.asarray(self._f_jac_all(q_vec.tolist()), dtype=np.float64)
            svals = np.linalg.svd(J, compute_uv=False)
            tol = max(_SVD_TOL, (float(svals[0]) * 1e-7) if svals.size else _SVD_TOL)
            rank = int(np.sum(svals > tol))
            min_sv = float(svals[-1]) if svals.size else inf
            cond = float(svals[0] / svals[-1]) if (svals.size and svals[-1] > 1e-12) else inf
            return r_vec, J, rank, min_sv, cond, tol
        return r_vec, None, 0, inf, 1.0, _SVD_TOL

    def _ranked_probe_drivers(self) -> list[int]:
        """Rank 1-DOF drivers preferring coupling masters and grounded frame joints."""
        ground_set = set(self.cluster_members.get(self.ground_cluster, self.grounds))
        masters: set[int] = set()
        followers: set[int] = set()
        for c in self.couplings:
            if c.get("joint_a") is not None:
                masters.add(int(c["joint_a"]))
            if c.get("joint_b") is not None:
                followers.add(int(c["joint_b"]))
            if c.get("joint_sun") is not None:
                masters.add(int(c["joint_sun"]))
        candidates = [
            i
            for i, j in enumerate(self.joints)
            if j["kind"] in ("revolute", "slider") and j["a"] in self.active_parts and j["b"] in self.active_parts
        ]
        return sorted(
            candidates,
            key=lambda idx: (
                0 if (idx in masters and idx not in followers) else (1 if idx in masters else 2),
                0 if (self.joints[idx]["a"] in ground_set or self.joints[idx]["b"] in ground_set) else 1,
                0 if self.joints[idx].get("limits") is not None else 1,
                idx,
            ),
        )

    def _find_blocking_causes(
        self,
        J_eval: np.ndarray | None,
        tol: float,
        dof: int,
        *,
        zero_res: float = 0.0,
        lockout_probe: tuple[int, float] | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Identify specific joints or constraints locking mobility (dof==0), breaking closure, or causing lockout."""
        blocking_joints: list[dict[str, Any]] = []
        blocking_constraints: list[dict[str, Any]] = []

        # 1. Explicit zero-span travel limits on movable joints
        for idx, j in enumerate(self.joints):
            if j["a"] not in self.active_parts or j["b"] not in self.active_parts:
                continue
            if j["kind"] in ("revolute", "slider") and j.get("limits") is not None:
                lo, hi = float(j["limits"][0]), float(j["limits"][1])
                if abs(hi - lo) < 1e-6:
                    blocking_joints.append(
                        {
                            "joint": idx,
                            "kind": j["kind"],
                            "label": j.get("label") or f"#{idx}",
                            "a": j["a"],
                            "b": j["b"],
                            "restored_dof": dof + 1,
                            "reason": f"行程上下限重合 ({lo:g} == {hi:g})，锁死了该运动副自由度",
                        }
                    )

        has_closure_conflict = zero_res > POS_TOL_MM
        if (dof > 0 and not has_closure_conflict and lockout_probe is None) or self.n_all == 0:
            return blocking_joints, blocking_constraints

        # 2. Structural rigid locks absorbed into tree_edges / loop_joints on movable cycles
        seen_joints: set[int] = {b["joint"] for b in blocking_joints}
        rigid_cands = [
            cand
            for cand in _graceful_drop_candidates(self, {})
            if self.joints[cand]["kind"] == "rigid"
        ]
        orig_joints = list(self.assembly.get("joints") or [])
        orig_couplings = list(self.assembly.get("couplings") or [])
        ranked_drv = self._ranked_probe_drivers()
        for r_idx in rigid_cands[:12]:
            if r_idx in seen_joints:
                continue
            old_to_new: dict[int, int] = {}
            new_joints: list[dict] = []
            for oi, oj in enumerate(orig_joints):
                if oi == r_idx:
                    continue
                old_to_new[oi] = len(new_joints)
                new_joints.append(oj)
            new_couplings = [
                {**c, "joint_a": old_to_new[int(c["joint_a"])], "joint_b": old_to_new[int(c["joint_b"])]}
                if c.get("joint_a") is not None and c.get("joint_b") is not None
                else dict(c)
                for c in orig_couplings
                if all(idx in old_to_new for idx in _coupling_joint_indices(c, len(orig_joints)))
            ]
            sub_asm = {**self.assembly, "joints": new_joints, "couplings": new_couplings}
            try:
                sub = KinematicChainModel(sub_asm)
                _, _, sub_rank, _, _, _ = sub._eval_rank_and_res(np.zeros(sub.n_all, dtype=np.float64))
                new_dof = max(0, sub.n_all - sub_rank)
            except Exception:
                continue
            resolves = new_dof > dof
            reason = f"该刚性固定约束锁死了活动闭环；移除后系统自由度由 {dof} 恢复为 {new_dof}"
            if not resolves and (has_closure_conflict or lockout_probe is not None):
                probe_j, probe_v = (
                    (old_to_new[lockout_probe[0]], lockout_probe[1])
                    if (lockout_probe is not None and lockout_probe[0] in old_to_new)
                    else (old_to_new[ranked_drv[0]], 0.0)
                    if (ranked_drv and ranked_drv[0] in old_to_new)
                    else (None, 0.0)
                )
                if probe_j is not None:
                    try:
                        sub_drv = KinematicChainModel(sub_asm, driver_index=probe_j)
                        sub_drv.solve(probe_v, ignore_limits=True)
                        # Verify it also moves off TDC if probe_v == 0
                        if abs(probe_v) < 1e-6:
                            sub_drv.solve(5.0, ignore_limits=True)
                        resolves = True
                        reason = f"该刚性固定约束锁死了闭环运动（即使死点处一阶雅可比奇异）；移除后机构恢复正常联动 (DOF={new_dof})"
                    except Exception:
                        pass
            if resolves:
                rj = self.joints[r_idx]
                seen_joints.add(r_idx)
                blocking_joints.append(
                    {
                        "joint": r_idx,
                        "kind": rj["kind"],
                        "label": rj.get("label") or f"#{r_idx}",
                        "a": rj["a"],
                        "b": rj["b"],
                        "restored_dof": new_dof,
                        "reason": reason,
                    }
                )

        if dof > 0:
            return blocking_joints, blocking_constraints

        # 3. Fast numpy row-drop SVD on J_eval for mates, couplings, and non-rigid loop joints
        if J_eval is not None and J_eval.size > 0 and len(self._all_row_owners) == J_eval.shape[0]:
            owner_rows: dict[tuple[str, int], list[int]] = {}
            for r_i, own in enumerate(self._all_row_owners):
                owner_rows.setdefault(own, []).append(r_i)
            n_rows = J_eval.shape[0]
            loop_row_blockers: list[dict[str, Any]] = []
            for (okind, oidx), rlist in owner_rows.items():
                if okind == "ss_spin":
                    continue
                keep = [r for r in range(n_rows) if r not in set(rlist)]
                if keep:
                    sv = np.linalg.svd(J_eval[keep, :], compute_uv=False)
                    new_rank = int(np.sum(sv > tol))
                else:
                    new_rank = 0
                new_dof = max(0, self.n_all - new_rank)
                if new_dof <= dof:
                    continue
                if okind == "mate" and 0 <= oidx < len(self.mates):
                    m = self.mates[oidx]
                    blocking_constraints.append(
                        {
                            "source": "mate",
                            "index": oidx,
                            "kind": m.get("kind"),
                            "label": m.get("label") or f"mate#{oidx}",
                            "a": m.get("a"),
                            "b": m.get("b"),
                            "restored_dof": new_dof,
                            "reason": f"配合约束锁死了自由度；放开后自由度恢复为 {new_dof}",
                        }
                    )
                elif okind == "coupling" and 0 <= oidx < len(self.couplings):
                    c = self.couplings[oidx]
                    blocking_constraints.append(
                        {
                            "source": "coupling",
                            "index": oidx,
                            "kind": c.get("kind") or "gear",
                            "label": c.get("label") or f"coupling#{oidx}",
                            "restored_dof": new_dof,
                            "reason": f"耦合约束锁死了自由度；放开后自由度恢复为 {new_dof}",
                        }
                    )
                elif okind == "loop_joint" and 0 <= oidx < len(self.joints) and oidx not in seen_joints:
                    lj = self.joints[oidx]
                    loop_row_blockers.append(
                        {
                            "joint": oidx,
                            "kind": lj["kind"],
                            "label": lj.get("label") or f"#{oidx}",
                            "a": lj["a"],
                            "b": lj["b"],
                            "restored_dof": new_dof,
                            "reason": f"该闭环副所在环路处于过约束锁死状态；放开后自由度恢复为 {new_dof}",
                        }
                    )
            if not blocking_joints and loop_row_blockers:
                blocking_joints.extend(loop_row_blockers)

        return blocking_joints, blocking_constraints

    def diagnose(self) -> dict[str, Any]:
        """Analytical Jacobian SVD mobility, over-constraint, zero-pose closure, and dead-center check."""
        q_eval = np.zeros(self.n_all, dtype=np.float64)
        r0, J_eval, rank, min_sv, cond, tol = self._eval_rank_and_res(q_eval)
        n_constraints = int(r0.size)
        zero_res = float(np.max(np.abs(r0))) if n_constraints else 0.0

        # Distinguish geometric zero-pose mismatch from intentional non-zero coupling phase offsets
        coupling_offset_active = False
        has_nonzero_offset = any(abs(float(c.get("offset") or 0.0)) > 1e-9 for c in self.couplings)
        if has_nonzero_offset and zero_res > POS_TOL_MM and len(self._all_row_owners) == n_constraints:
            geom_vals = [abs(float(r0[i])) for i, (okind, _) in enumerate(self._all_row_owners) if okind != "coupling"]
            geom_res = max(geom_vals) if geom_vals else 0.0
            if geom_res <= POS_TOL_MM:
                # Verify solvability on the actual offset-coupled manifold at q_primary = 0
                ranked_drv = self._ranked_probe_drivers()
                if ranked_drv:
                    try:
                        sub0 = KinematicChainModel(self.assembly, driver_index=ranked_drv[0])
                        sol0 = sub0.solve(0.0, ignore_limits=True)
                        q_manifold = np.zeros(self.n_all, dtype=np.float64)
                        for j_id, sl_free in sub0.free_var_slices.items():
                            if j_id in self.all_var_slices:
                                q_manifold[self.all_var_slices[j_id]] = sol0["q_free"][sl_free]
                        r_m, J_m, rank_m, min_sv_m, cond_m, tol_m = self._eval_rank_and_res(q_manifold)
                        m_res = float(np.max(np.abs(r_m))) if r_m.size else 0.0
                        if m_res <= POS_TOL_MM:
                            r0, J_eval, rank, min_sv, cond, tol = r_m, J_m, rank_m, min_sv_m, cond_m, tol_m
                            zero_res = m_res
                            coupling_offset_active = True
                    except Exception:
                        pass

        dof = max(0, self.n_all - rank)
        over_constrained = max(0, n_constraints - rank)
        is_closed_loop = bool(self.loop_joints or self.mates or self.couplings)

        # Probe active 1-DOF drivers to locate kinematic dead-centers / lockouts
        singularities: list[dict[str, Any]] = []
        driver_indices = self._ranked_probe_drivers()
        probe_limit = max(1, min(dof, 4)) if dof > 0 else 0
        lockout_probe: tuple[int, float] | None = None
        for idx in driver_indices[:probe_limit]:
            j = self.joints[idx]
            lims = j.get("limits")
            if not lims or not is_closed_loop:
                continue
            try:
                sub = KinematicChainModel(self.assembly, driver_index=idx)
            except ValueError:
                continue
            lo, hi = float(lims[0]), float(lims[1])
            samples = np.linspace(lo, hi, 25)
            prev_q: np.ndarray | None = None
            min_sv_seen = inf
            min_sv_val = 0.0
            first_fail: float | None = None
            for val in samples:
                try:
                    res = sub.solve(float(val), initial_guess=prev_q)
                    prev_q = res["q_free"]
                    if res["min_singular_value"] < min_sv_seen:
                        min_sv_seen = res["min_singular_value"]
                        min_sv_val = float(val)
                except ValueError:
                    if first_fail is None:
                        first_fail = float(val)
            unit = "deg" if j["kind"] == "revolute" else "mm"
            if first_fail is not None:
                if lockout_probe is None:
                    lockout_probe = (idx, float(first_fail))
                singularities.append(
                    {
                        "joint": idx,
                        "label": j.get("label") or f"#{idx}",
                        "at_value": round(first_fail, 4),
                        "unit": unit,
                        "kind": "kinematic_lockout",
                        "detail": f"行程在 {first_fail:.2f}{unit} 处出现闭链无解（机构卡死/死点）",
                    }
                )
            elif min_sv_seen < 0.05:
                singularities.append(
                    {
                        "joint": idx,
                        "label": j.get("label") or f"#{idx}",
                        "at_value": round(min_sv_val, 4),
                        "unit": unit,
                        "kind": "dead_center",
                        "min_singular_value": round(min_sv_seen, 6),
                        "detail": f"在 {min_sv_val:.2f}{unit} 附近接近机构奇异死点 (σ_min={min_sv_seen:.4f})",
                    }
                )

        blocking_joints, blocking_constraints = self._find_blocking_causes(
            J_eval,
            tol,
            dof,
            zero_res=zero_res,
            lockout_probe=lockout_probe,
        )
        # If every driver immediately locked out due to a finite rigid lock at a TDC singularity, effective DOF is 0
        if dof > 0 and blocking_joints and (zero_res > POS_TOL_MM or lockout_probe is not None):
            dof = 0

        has_lockout = self.n_all > 0 and dof == 0 and bool(blocking_joints or blocking_constraints)
        status = (
            "conflict"
            if (zero_res > POS_TOL_MM or has_lockout)
            else ("warning" if (over_constrained > 0 or singularities) else "ok")
        )
        return {
            "dof": dof,
            "joint_variables": self.n_all,
            "constraint_equations": n_constraints,
            "jacobian_rank": rank,
            "over_constrained": over_constrained,
            "closed_loop": is_closed_loop,
            "zero_residual": round(zero_res, 9),
            "coupling_offset_active": coupling_offset_active,
            "min_singular_value": round(min_sv, 6) if isfinite(min_sv) else None,
            "condition_number": round(cond, 3) if isfinite(cond) else None,
            "singularities": singularities,
            "blocking_joints": blocking_joints,
            "blocking_constraints": blocking_constraints,
            "status": status,
        }


def _remap_and_solve_without(
    assembly: dict,
    driver_values: dict[int, float],
    drop_indices: set[int],
    *,
    ignore_limits: bool = False,
) -> dict[str, Any]:
    """Rebuild assembly dropping selected over-constrained loop joints and solve truthfully."""
    orig_joints = list(assembly.get("joints") or [])
    old_to_new: dict[int, int] = {}
    new_joints: list[dict] = []
    for old_idx, j in enumerate(orig_joints):
        if old_idx in drop_indices:
            continue
        old_to_new[old_idx] = len(new_joints)
        new_joints.append(j)
    new_couplings = []
    for c in assembly.get("couplings") or []:
        ja, jb = int(c.get("joint_a", -1)), int(c.get("joint_b", -1))
        if ja in old_to_new and jb in old_to_new:
            new_couplings.append({**c, "joint_a": old_to_new[ja], "joint_b": old_to_new[jb]})
    sub_asm = {
        **assembly,
        "joints": new_joints,
        "couplings": new_couplings,
    }
    remapped_drivers = {old_to_new[k]: float(v) for k, v in driver_values.items() if k in old_to_new}
    if len(remapped_drivers) != len(driver_values):
        raise ValueError("无法降级当前主动驱动副")
    model = KinematicChainModel(sub_asm, driver_indices=list(remapped_drivers.keys()))
    res = model.solve_multi(remapped_drivers, ignore_limits=ignore_limits)
    res["poses_flat"] = {k: mat.flatten().tolist() for k, mat in res["poses"].items()}
    res["degraded"] = True
    res["degraded_joints"] = sorted(drop_indices)
    labels = [
        orig_joints[idx].get("label") or f"#{idx}"
        for idx in sorted(drop_indices)
        if 0 <= idx < len(orig_joints)
    ]
    res["warning"] = f"闭链过约束或冲突，已临时放开闭环副（{', '.join(labels)}）以继续求解，请核查装配闭环"
    return res


def _graceful_drop_candidates(model: KinematicChainModel, clean_drivers: dict[int, float]) -> list[int]:
    """Order non-driver cycle edges for graceful over-constraint release.

    Prioritizes rigid over-constraints locking a movable cycle (e.g. a rigid joint absorbed into
    the ground cluster during rigid-cluster condensation, or a rigid lock across <=2 DOF) before
    falling back to loop-closing kinematic joints and remaining cycle edges.
    """
    parent_of: dict[str, tuple[str, int]] = {}
    depth_of: dict[str, int] = {g: 0 for g in model.grounds}
    for edge_idx, parent, child, _ in model.tree_edges:
        parent_of[child] = (parent, edge_idx)
        depth_of[child] = depth_of.get(parent, 0) + 1

    def _path_edges(node: str) -> set[int]:
        edges: set[int] = set()
        cur = node
        while cur in parent_of:
            parent, eidx = parent_of[cur]
            edges.add(eidx)
            cur = parent
        return edges

    driver_set = set(clean_drivers)
    loop_set = set(model.loop_joints)
    priority_rigid: set[int] = set()
    cycle_edges: set[int] = set()

    for lj in model.loop_joints:
        j_loop = model.joints[lj]
        fund_cycle = {lj} | (_path_edges(j_loop["a"]) ^ _path_edges(j_loop["b"]))
        cycle_edges.update(fund_cycle)
        cycle_dof = sum(JOINT_DOF[model.joints[e]["kind"]] for e in fund_cycle)
        if cycle_dof == 0:
            continue
        for e in fund_cycle:
            if e in driver_set:
                continue
            je = model.joints[e]
            if je["kind"] != "rigid":
                continue
            in_ground_cluster = (
                model.cluster_of.get(je["a"]) == model.ground_cluster
                and model.cluster_of.get(je["b"]) == model.ground_cluster
            )
            if e in loop_set or in_ground_cluster or cycle_dof <= 2:
                priority_rigid.add(e)

    def _edge_depth(idx: int) -> int:
        je = model.joints[idx]
        return max(depth_of.get(je["a"], 0), depth_of.get(je["b"], 0))

    ordered: list[int] = []
    seen: set[int] = set()

    for idx in sorted(
        priority_rigid,
        key=lambda e: (0 if e in loop_set else 1, -_edge_depth(e), -e),
    ):
        ordered.append(idx)
        seen.add(idx)

    for lj in model.loop_joints:
        if lj not in driver_set and lj not in seen:
            ordered.append(lj)
            seen.add(lj)

    remaining = [e for e in cycle_edges if e not in driver_set and e not in seen]
    for idx in sorted(remaining, key=lambda e: (-_edge_depth(e), -e)):
        ordered.append(idx)
        seen.add(idx)

    return ordered


def solve_multi_pose(
    assembly: dict,
    driver_values: dict[int, float],
    *,
    initial_guess: np.ndarray | None = None,
    ignore_limits: bool = False,
    graceful: bool = False,
) -> dict[str, Any]:
    """Solve coupled multi-DOF rigid pose using CasADi symbolic kinematics."""
    if not driver_values:
        raise ValueError("请至少提供一个驱动运动副")
    clean_drivers = {int(k): float(v) for k, v in driver_values.items()}
    model = KinematicChainModel(assembly, driver_indices=list(clean_drivers.keys()))
    try:
        res = model.solve_multi(clean_drivers, initial_guess=initial_guess, ignore_limits=ignore_limits)
        res["poses_flat"] = {k: mat.flatten().tolist() for k, mat in res["poses"].items()}
        return res
    except _LimitExceededError:
        raise
    except ValueError:
        if not graceful or not model.loop_joints:
            raise
        # Try dropping single conflicting cycle/loop joints first, then all loop joints
        for cand in _graceful_drop_candidates(model, clean_drivers):
            try:
                return _remap_and_solve_without(assembly, clean_drivers, {cand}, ignore_limits=ignore_limits)
            except ValueError:
                continue
        droppable = {lj for lj in model.loop_joints if lj not in clean_drivers}
        if len(droppable) > 1:
            return _remap_and_solve_without(assembly, clean_drivers, droppable, ignore_limits=ignore_limits)
        raise


def solve_pose(
    assembly: dict,
    index: int,
    value: float,
    *,
    initial_guess: np.ndarray | None = None,
    ignore_limits: bool = False,
    graceful: bool = False,
) -> dict[str, Any]:
    """Solve single rigid pose using CasADi symbolic kinematics."""
    return solve_multi_pose(
        assembly,
        {int(index): float(value)},
        initial_guess=initial_guess,
        ignore_limits=ignore_limits,
        graceful=graceful,
    )


def diagnose_assembly(assembly: dict) -> dict[str, Any]:
    """Run analytical Jacobian SVD diagnosis on the assembly."""
    if not assembly or not (assembly.get("joints") or assembly.get("constraints")):
        return {
            "dof": 0,
            "joint_variables": 0,
            "constraint_equations": 0,
            "jacobian_rank": 0,
            "over_constrained": 0,
            "closed_loop": False,
            "zero_residual": 0.0,
            "singularities": [],
            "status": "empty",
        }
    if assembly.get("issues"):
        return {
            "dof": 0,
            "joint_variables": 0,
            "constraint_equations": 0,
            "jacobian_rank": 0,
            "over_constrained": 0,
            "closed_loop": False,
            "zero_residual": 0.0,
            "singularities": [],
            "status": "conflict",
            "issues": list(assembly["issues"]),
        }
    try:
        model = KinematicChainModel(assembly)
        return model.diagnose()
    except ValueError as exc:
        return {
            "dof": 0,
            "joint_variables": 0,
            "constraint_equations": 0,
            "jacobian_rank": 0,
            "over_constrained": 0,
            "closed_loop": False,
            "zero_residual": 0.0,
            "singularities": [],
            "status": "conflict",
            "issues": [str(exc)],
        }
