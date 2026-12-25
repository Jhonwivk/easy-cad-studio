"""Persistent DMU dynamic measurement sensors (11 geometric sensor types + safe AST algebraic expressions) & CSV export."""

from __future__ import annotations

import ast
import csv
import io
import math
from typing import Any

import numpy as np

from studio.checks.swept_dmu import (
    MESH_SAFETY_MARGIN,
    _exact_brep_distance,
    _pose_raw_shape,
    coal_pair_distance,
)
from studio.dmu.models import DmuSensor


def _unit(v: Any, fallback: tuple[float, float, float] = (0.0, 0.0, 1.0)) -> np.ndarray:
    arr = np.asarray(v if v is not None else fallback, dtype=np.float64).reshape(3)
    n = float(np.linalg.norm(arr))
    if n < 1e-12:
        return np.asarray(fallback, dtype=np.float64)
    return arr / n


def _part_center(part_meta: dict[str, Any] | None) -> np.ndarray:
    if not part_meta:
        return np.zeros(3, dtype=np.float64)
    fp = part_meta.get("fingerprint") or {}
    if fp.get("center"):
        return np.asarray(fp["center"], dtype=np.float64).reshape(3)
    lo = np.asarray(part_meta.get("lo") or [0, 0, 0], dtype=np.float64)
    hi = np.asarray(part_meta.get("hi") or [0, 0, 0], dtype=np.float64)
    return 0.5 * (lo + hi)


def _rotation_angle_deg(R: np.ndarray) -> float:
    tr = float(np.clip((R[0, 0] + R[1, 1] + R[2, 2] - 1.0) * 0.5, -1.0, 1.0))
    return math.degrees(math.acos(tr))


def _euler_xyz_deg(R: np.ndarray) -> tuple[float, float, float]:
    """Extract roll (X / camber-like), pitch (Y / caster-like), yaw (Z / toe-like) in degrees."""
    sy = float(np.clip(-R[2, 0], -1.0, 1.0))
    pitch = math.asin(sy)
    if abs(math.cos(pitch)) > 1e-6:
        roll = math.atan2(float(R[2, 1]), float(R[2, 2]))
        yaw = math.atan2(float(R[1, 0]), float(R[0, 0]))
    else:
        roll = math.atan2(-float(R[1, 2]), float(R[1, 1]))
        yaw = 0.0
    return (math.degrees(roll), math.degrees(pitch), math.degrees(yaw))


_SAFE_FUNCS: dict[str, Any] = {
    "abs": abs,
    "min": min,
    "max": max,
    "sqrt": lambda x: math.sqrt(max(0.0, float(x))),
    "sin": lambda d: math.sin(math.radians(float(d))),
    "cos": lambda d: math.cos(math.radians(float(d))),
    "tan": lambda d: math.tan(math.radians(float(d))),
    "asin": lambda x: math.degrees(math.asin(max(-1.0, min(1.0, float(x))))),
    "acos": lambda x: math.degrees(math.acos(max(-1.0, min(1.0, float(x))))),
    "atan2": lambda y, x: math.degrees(math.atan2(float(y), float(x))),
}


def _eval_safe_expr(node: ast.AST, env: dict[str, float]) -> float:
    if isinstance(node, ast.Expression):
        return _eval_safe_expr(node.body, env)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id in env:
            return float(env[node.id])
        raise ValueError(f"表达式引用了未知传感器或变量: {node.id}")
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        v = _eval_safe_expr(node.operand, env)
        return v if isinstance(node.op, ast.UAdd) else -v
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
        left = _eval_safe_expr(node.left, env)
        right = _eval_safe_expr(node.right, env)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right if abs(right) > 1e-12 else 0.0
        return float(left ** max(-6.0, min(6.0, right)))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _SAFE_FUNCS:
        args = [_eval_safe_expr(a, env) for a in node.args]
        return float(_SAFE_FUNCS[node.func.id](*args))
    raise ValueError("表达式仅支持四则运算与安全数学函数 (abs/min/max/sqrt/sin/cos/tan/atan2)")


def evaluate_sensors_for_case(
    sensors: list[DmuSensor],
    posed_frames: list[tuple[dict[str, Any], dict[str, np.ndarray]]],
    parts_meta: list[dict[str, Any]],
    *,
    raw_shapes: dict[str, Any] | None = None,
    coal_metas: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Evaluate all enabled sensors across every frame of a LoadCase."""
    active = [s for s in sensors if s.enabled]
    if not active or not posed_frames:
        return []

    by_key = {p["key"]: p for p in (parts_meta or []) if isinstance(p, dict) and p.get("key")}
    eye4 = np.eye(4, dtype=np.float64)

    results_by_id: dict[str, dict[str, Any]] = {}
    expr_sensors: list[DmuSensor] = []

    for s in active:
        if s.kind == "expression":
            expr_sensors.append(s)
            continue

        p0_a = np.asarray(s.point_a, dtype=np.float64) if s.point_a is not None else _part_center(by_key.get(s.part_a or ""))
        p0_b = np.asarray(s.point_b, dtype=np.float64) if s.point_b is not None else _part_center(by_key.get(s.part_b or ""))
        pl_orig = np.asarray(s.plane_origin, dtype=np.float64) if s.plane_origin is not None else p0_b
        pl_norm = _unit(s.plane_normal, (0.0, 0.0, 1.0))
        ax0_a = _unit(s.axis_a, (0.0, 0.0, 1.0))
        ax0_b = _unit(s.axis_b, (0.0, 0.0, 1.0))
        dir_vec = _unit(s.direction, (0.0, 0.0, 1.0))

        values: list[float | None] = []
        x_vals: list[float | None] = []
        traj_pts: list[list[float] | None] = []
        pose_rpy: list[list[float] | None] = []

        for hdr, poses in posed_frames:
            x_vals.append(hdr.get("primary"))
            if not hdr.get("solved", True):
                values.append(None)
                if s.kind == "point_trajectory":
                    traj_pts.append(None)
                if s.kind == "body_pose":
                    pose_rpy.append(None)
                continue

            Ta = poses.get(s.part_a or "", eye4) if s.part_a else eye4
            Tb = poses.get(s.part_b or "", eye4) if s.part_b else eye4
            wa = Ta[:3, :3] @ p0_a + Ta[:3, 3]
            wb = Tb[:3, :3] @ p0_b + Tb[:3, 3]

            val: float | None = None
            if s.kind == "point_distance":
                val = float(np.linalg.norm(wb - wa))
            elif s.kind in ("point_plane_distance", "plane_distance"):
                w_pl_o = Tb[:3, :3] @ pl_orig + Tb[:3, 3]
                w_pl_n = _unit(Tb[:3, :3] @ pl_norm)
                if s.kind == "plane_distance" and s.part_a and s.part_b and raw_shapes and s.part_a in raw_shapes and s.part_b in raw_shapes:
                    if coal_metas and s.part_a in coal_metas and s.part_b in coal_metas:
                        cd = coal_pair_distance(coal_metas[s.part_a], Ta, coal_metas[s.part_b], Tb)
                        if cd > MESH_SAFETY_MARGIN + 0.5:
                            val = float(cd)
                        else:
                            d_ex, _ = _exact_brep_distance(_pose_raw_shape(raw_shapes[s.part_a], Ta), _pose_raw_shape(raw_shapes[s.part_b], Tb))
                            val = float(d_ex)
                    else:
                        d_ex, _ = _exact_brep_distance(_pose_raw_shape(raw_shapes[s.part_a], Ta), _pose_raw_shape(raw_shapes[s.part_b], Tb))
                        val = float(d_ex)
                else:
                    val = float(np.dot(wa - w_pl_o, w_pl_n))
            elif s.kind == "axis_angle":
                wa_ax = _unit(Ta[:3, :3] @ ax0_a)
                wb_ax = _unit(Tb[:3, :3] @ ax0_b)
                val = math.degrees(math.acos(float(np.clip(np.dot(wa_ax, wb_ax), -1.0, 1.0))))
            elif s.kind == "relative_rotation":
                R_rel = Tb[:3, :3].T @ Ta[:3, :3]
                val = _rotation_angle_deg(R_rel)
            elif s.kind == "relative_translation":
                d0 = p0_a - p0_b
                d_cur = wa - wb
                val = float(np.linalg.norm(d_cur) - np.linalg.norm(d0)) if np.linalg.norm(d0) > 1e-6 else float(np.linalg.norm(d_cur - d0))
            elif s.kind == "directional_displacement":
                val = float(np.dot(wa - p0_a, dir_vec))
            elif s.kind == "point_trajectory":
                traj_pts.append([round(float(wa[0]), 4), round(float(wa[1]), 4), round(float(wa[2]), 4)])
                val = float(np.linalg.norm(wa - p0_a))
            elif s.kind == "body_pose":
                r_deg, p_deg, y_deg = _euler_xyz_deg(Ta[:3, :3])
                pose_rpy.append([round(r_deg, 4), round(p_deg, 4), round(y_deg, 4)])
                val = r_deg
            elif s.kind == "min_dynamic_gap":
                if s.part_a and s.part_b and raw_shapes and s.part_a in raw_shapes and s.part_b in raw_shapes:
                    cd = (
                        coal_pair_distance(coal_metas[s.part_a], Ta, coal_metas[s.part_b], Tb)
                        if (coal_metas and s.part_a in coal_metas and s.part_b in coal_metas)
                        else 0.0
                    )
                    if cd > MESH_SAFETY_MARGIN + 0.5:
                        val = float(cd)
                    else:
                        d_ex, _ = _exact_brep_distance(_pose_raw_shape(raw_shapes[s.part_a], Ta), _pose_raw_shape(raw_shapes[s.part_b], Tb))
                        val = float(d_ex)
                else:
                    val = hdr.get("min_distance_mm")

            values.append(round(float(val), 6) if val is not None and math.isfinite(val) else None)

        results_by_id[s.id] = _finalize_sensor_series(s, x_vals, values, posed_frames, traj_pts=traj_pts, pose_rpy=pose_rpy)

    # Second pass: evaluate algebraic expression sensors over previously computed sensor series
    for s in expr_sensors:
        x_vals = [hdr.get("primary") for hdr, _ in posed_frames]
        values: list[float | None] = []
        expr_text = (s.expression or "0").strip()
        try:
            parsed = ast.parse(expr_text, mode="eval")
        except SyntaxError as exc:
            results_by_id[s.id] = {
                "id": s.id,
                "name": s.name,
                "kind": s.kind,
                "unit": s.unit,
                "error": f"表达式语法错误: {exc}",
                "values": [],
            }
            continue

        err_msg = None
        for f_i, (hdr, _) in enumerate(posed_frames):
            if not hdr.get("solved", True):
                values.append(None)
                continue
            env: dict[str, float] = {"frame": float(f_i)}
            if hdr.get("primary") is not None:
                env["driver"] = float(hdr["primary"])
            if hdr.get("min_distance_mm") is not None:
                env["min_gap"] = float(hdr["min_distance_mm"])
            for dep_id, dep_res in results_by_id.items():
                dep_vals = dep_res.get("values") or []
                if f_i < len(dep_vals) and dep_vals[f_i] is not None:
                    env[dep_id] = float(dep_vals[f_i])
            try:
                v = _eval_safe_expr(parsed, env)
                values.append(round(v, 6) if math.isfinite(v) else None)
            except Exception as exc:
                err_msg = str(exc)
                values.append(None)
        rec = _finalize_sensor_series(s, x_vals, values, posed_frames)
        if err_msg:
            rec["error"] = err_msg
        results_by_id[s.id] = rec

    return [results_by_id[s.id] for s in active if s.id in results_by_id]


def _finalize_sensor_series(
    s: DmuSensor,
    x_vals: list[float | None],
    values: list[float | None],
    posed_frames: list[tuple[dict[str, Any], dict[str, np.ndarray]]],
    *,
    traj_pts: list[list[float] | None] | None = None,
    pose_rpy: list[list[float] | None] | None = None,
) -> dict[str, Any]:
    valid_pairs = [(i, v) for i, v in enumerate(values) if v is not None and math.isfinite(v)]
    min_val = max_val = min_at = max_at = None
    min_frame = max_frame = None
    if valid_pairs:
        min_frame, min_val = min(valid_pairs, key=lambda it: it[1])
        max_frame, max_val = max(valid_pairs, key=lambda it: it[1])
        min_at = posed_frames[min_frame][0].get("drivers") or {"primary": x_vals[min_frame]}
        max_at = posed_frames[max_frame][0].get("drivers") or {"primary": x_vals[max_frame]}

    out: dict[str, Any] = {
        "id": s.id,
        "name": s.name,
        "kind": s.kind,
        "part_a": s.part_a,
        "part_b": s.part_b,
        "unit": s.unit,
        "x_values": x_vals,
        "values": values,
        "min": round(min_val, 6) if min_val is not None else None,
        "max": round(max_val, 6) if max_val is not None else None,
        "span": round(max_val - min_val, 6) if (min_val is not None and max_val is not None) else None,
        "min_frame": min_frame,
        "max_frame": max_frame,
        "min_at": min_at,
        "max_at": max_at,
    }
    if traj_pts:
        clean_pts = [pt for pt in traj_pts if pt is not None]
        arc_len = 0.0
        for i in range(1, len(clean_pts)):
            arc_len += float(np.linalg.norm(np.asarray(clean_pts[i]) - np.asarray(clean_pts[i - 1])))
        out["trajectory_mm"] = traj_pts
        out["arc_length_mm"] = round(arc_len, 4)
    if pose_rpy:
        out["euler_rpy_deg"] = pose_rpy
    return out


def export_sensors_csv(case_name: str, frame_headers: list[dict[str, Any]], sensor_results: list[dict[str, Any]]) -> str:
    """Serialize frame driver values, global minimum clearance, and all sensor curves into standard CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    drv_keys = sorted({k for h in frame_headers for k in (h.get("drivers") or {}).keys()})
    header_row = [
        "case",
        "frame",
        "solved",
        *[f"driver_{k}" for k in drv_keys],
        "global_min_gap_mm",
        "has_collision",
        *[f"{sr['id']}:{sr['name']} ({sr.get('unit') or ''})" for sr in sensor_results],
    ]
    writer.writerow(header_row)
    for f_i, hdr in enumerate(frame_headers):
        drvs = hdr.get("drivers") or {}
        s_cols = []
        for sr in sensor_results:
            vals = sr.get("values") or []
            s_cols.append(vals[f_i] if f_i < len(vals) and vals[f_i] is not None else "")
        writer.writerow(
            [
                case_name,
                f_i,
                1 if hdr.get("solved", True) else 0,
                *[drvs.get(k, "") for k in drv_keys],
                hdr.get("min_distance_mm", ""),
                1 if hdr.get("has_collision") else 0,
                *s_cols,
            ]
        )
    return buf.getvalue()
