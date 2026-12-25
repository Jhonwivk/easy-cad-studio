"""Core DMU Study execution engine: 3-tier precision continuous clash detection, 2D/3D parameter grids,
4-class static clash matrix, compact binary frame caching, sensors, rules, L1-L3 envelopes & gated dynamics.
"""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable
from itertools import combinations, product
from math import ceil, inf, isfinite
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np

from studio.assembly.disassembly import check_disassembly
from studio.assembly.dynamics import DEFAULT_GRAVITY_MM_S2, run_dynamics
from studio.assembly.solver import KinematicChainModel, diagnose_assembly
from studio.checks.interference import _prepare_clash_meta, inspect_pair
from studio.checks.review import compute_interface_drifts
from studio.checks.swept_dmu import (
    MESH_SAFETY_MARGIN,
    VOLUME_EPS,
    _exact_boolean_overlap,
    _exact_brep_distance,
    _pose_raw_shape,
    build_coal_bvhs,
    coal_pair_distance,
    run_swept_dmu,
)
from studio.dmu.envelope import generate_motion_envelope
from studio.dmu.frames import reconstruct_full_poses_from_cache, write_case_frame_cache
from studio.dmu.models import DmuEvent, DmuLoadCase, DmuStudy
from studio.dmu.reports import export_all_report_artifacts
from studio.dmu.rules import evaluate_engineering_rules, resolve_effective_pair_clearance_rule
from studio.dmu.sensors import evaluate_sensors_for_case
from studio.dmu.studies import build_run_snapshot

METRIC_DEFINITIONS = {
    "overlap_mm3": "精确 OCCT B-Rep 布尔交集实体体积 (mm³，噪声阈值 1e-6 mm³)",
    "overlap_bbox_span_mm": "布尔交集实体在全局坐标系 X/Y/Z 三轴上的重叠跨度 [dx, dy, dz] (mm)",
    "min_separation_vector_mm": "基于交集包围盒与两零件相对方位估算的最小轴向分离平移向量 [sx, sy, sz] (mm)",
    "directional_retreat_mm": "沿主退让轴向消除重叠所需的标量退让距离 (mm)",
}


def compute_static_clash_matrix(
    shapes: dict[str, Any],
    report: dict[str, Any],
    study: DmuStudy,
    *,
    flexible_parts: list[str] | None = None,
    exempt_overlaps: list[dict[str, Any]] | None = None,
    mesh_out_dir: Path | None = None,
    coal_metas: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Classify all static part pairs into 4 engineering classes: hard_clash, expected_press_fit, touch, tight_clearance."""
    keys = sorted(shapes.keys())
    parts_meta = report.get("parts") or []
    pmap = {p["key"]: p for p in parts_meta if isinstance(p, dict) and p.get("key")}
    flex_set = {str(k) for k in (flexible_parts or []) if k}
    for p in parts_meta:
        if isinstance(p, dict) and p.get("role") == "flexible":
            flex_set.add(p["key"])
    allow_map: dict[tuple[str, str], str] = {}
    for p in parts_meta:
        if isinstance(p, dict):
            for other in p.get("allow_interference_with") or []:
                allow_map[tuple(sorted((str(p["key"]), str(other))))] = "建模声明过盈/螺纹配合"
    for ex in exempt_overlaps or []:
        if isinstance(ex, dict) and ex.get("a") and ex.get("b"):
            allow_map[tuple(sorted((str(ex["a"]), str(ex["b"]))))] = str(ex.get("reason") or ex.get("kind") or "工程师确认豁免")

    clash_meta = {k: _prepare_clash_meta(shapes[k]) for k in keys}
    raw_shapes = {k: (shapes[k].wrapped if hasattr(shapes[k], "wrapped") else shapes[k]) for k in keys}
    eye4 = np.eye(4, dtype=np.float64)
    hard_clashes: list[dict[str, Any]] = []
    press_fits: list[dict[str, Any]] = []
    touches: list[dict[str, Any]] = []
    tight_clearances: list[dict[str, Any]] = []
    matrix_cells: list[dict[str, Any]] = []

    for a, b in combinations(keys, 2):
        pk = tuple(sorted((a, b)))
        eff_rule = resolve_effective_pair_clearance_rule(study.rules, a, b, parts_by_key=pmap)
        req_gap = float(eff_rule.min_val or 0.0) if (eff_rule and not eff_rule.exempt) else 0.0

        ba, bb = clash_meta[a]["box"], clash_meta[b]["box"]
        if req_gap <= 0.0 and ba.IsOut(bb):
            continue
        if req_gap > 0.0:
            # Quick AABB gap lower-bound check
            amin = ba.CornerMin()
            amax = ba.CornerMax()
            bmin = bb.CornerMin()
            bmax = bb.CornerMax()
            dx = max(0.0, amin.X() - bmax.X(), bmin.X() - amax.X())
            dy = max(0.0, amin.Y() - bmax.Y(), bmin.Y() - amax.Y())
            dz = max(0.0, amin.Z() - bmax.Z(), bmin.Z() - amax.Z())
            if (dx * dx + dy * dy + dz * dz) ** 0.5 > req_gap + 0.05:
                continue

        # Fast Coal BVH triangle-mesh broadphase (eliminates O(N^2) OCCT BRepExtrema hangs on 200+ part assemblies)
        cd: float | None = None
        if coal_metas is not None and a in coal_metas and b in coal_metas:
            cd = float(coal_pair_distance(coal_metas[a], eye4, coal_metas[b], eye4))
            if cd > max(MESH_SAFETY_MARGIN, req_gap + MESH_SAFETY_MARGIN):
                continue
            if req_gap <= 0.0:
                vol_exact, _ = _exact_boolean_overlap(raw_shapes[a], raw_shapes[b])
                if vol_exact <= VOLUME_EPS:
                    if cd <= 0.05:
                        touches.append({"a": a, "b": b, "category": "touch", "distance_mm": round(max(0.0, cd), 6)})
                        matrix_cells.append({"a": a, "b": b, "kind": "touch", "value": 0.0, "unit": "mm"})
                    continue

        need_dist = req_gap > 0.0
        pair_res = inspect_pair(
            shapes,
            a,
            b,
            len(hard_clashes),
            measure=need_dist,
            write_mesh=(mesh_out_dir is not None),
            clash_meta=clash_meta,
        )
        st = pair_res.get("state")
        if st == "overlap":
            vol = round(float(pair_res.get("overlap") or 0.0), 6)
            b_ov = pair_res.get("bounds")
            span = (
                [round(float(b_ov[1][i] - b_ov[0][i]), 5) for i in range(3)]
                if (isinstance(b_ov, list) and len(b_ov) == 2)
                else pair_res.get("penetration_mm")
            )
            sep = pair_res.get("separation_mm")
            retreat = round(max((abs(float(x)) for x in sep), default=0.0), 5) if sep else None
            mesh_file = None
            if mesh_out_dir is not None and pair_res.get("mesh"):
                src_m = Path(pair_res["mesh"])
                if not src_m.is_file():
                    src_m = Path("geometry") / pair_res["mesh"]
                if src_m.is_file():
                    mesh_file = f"static-{pair_res['mesh']}"
                    if (mesh_out_dir / mesh_file).resolve() != src_m.resolve():
                        shutil.copy2(src_m, mesh_out_dir / mesh_file)

            is_exempt = (a in flex_set) or (b in flex_set) or (pk in allow_map) or bool(eff_rule and eff_rule.exempt)
            reason = (
                "柔性件接触"
                if (a in flex_set or b in flex_set)
                else (allow_map.get(pk) or (eff_rule.exempt_reason if eff_rule and eff_rule.exempt else ""))
            )
            entry = {
                "a": a,
                "b": b,
                "category": "expected_press_fit" if is_exempt else "hard_clash",
                "overlap_mm3": vol,
                "overlap_bbox_span_mm": span,
                "min_separation_vector_mm": sep,
                "directional_retreat_mm": retreat,
                "mesh": mesh_file,
                "reason": reason,
            }
            if is_exempt:
                press_fits.append(entry)
            else:
                hard_clashes.append(entry)
            matrix_cells.append({"a": a, "b": b, "kind": entry["category"], "value": -vol, "unit": "mm3"})
        elif st == "touch" or (pair_res.get("distance") is not None and float(pair_res["distance"]) <= 0.02):
            touches.append({"a": a, "b": b, "category": "touch", "distance_mm": round(float(pair_res.get("distance") or 0.0), 6)})
            matrix_cells.append({"a": a, "b": b, "kind": "touch", "value": 0.0, "unit": "mm"})
        elif pair_res.get("distance") is not None:
            dist = float(pair_res["distance"])
            if req_gap > 0.0 and dist < req_gap - 1e-5:
                tc_entry = {
                    "a": a,
                    "b": b,
                    "category": "tight_clearance",
                    "distance_mm": round(dist, 6),
                    "required_mm": round(req_gap, 6),
                    "deficit_mm": round(req_gap - dist, 6),
                    "rule_code": eff_rule.code if eff_rule else "",
                    "points_mm": pair_res.get("points"),
                }
                tight_clearances.append(tc_entry)
                matrix_cells.append({"a": a, "b": b, "kind": "tight_clearance", "value": round(dist, 5), "unit": "mm"})

    return {
        "total_pairs": len(keys) * (len(keys) - 1) // 2,
        "hard_clashes": hard_clashes,
        "expected_press_fits": press_fits,
        "touches": touches,
        "tight_clearances": tight_clearances,
        "matrix_cells": matrix_cells,
    }


def _run_single_sweep_case(
    case: DmuLoadCase,
    study: DmuStudy,
    shapes: dict[str, Any],
    assembly: dict[str, Any],
    run_dir: Path,
    coal_metas: dict[str, dict[str, Any]],
    max_pair_rule_gap: float,
    progress_cb: Callable[[dict[str, Any]], None] | None,
) -> tuple[dict[str, Any], list[tuple[dict[str, Any], dict[str, np.ndarray]]]]:
    joints = assembly.get("joints") or []
    drv_idx = int(case.drivers[0]) if case.drivers else 0
    j_meta = joints[drv_idx]
    unit = "deg" if j_meta.get("kind") == "revolute" else "mm"
    lim_override = None
    if case.ranges and str(drv_idx) in case.ranges:
        r_pair = case.ranges[str(drv_idx)]
        lim_override = (float(r_pair[0]), float(r_pair[1]))
    else:
        drv_spec = next((d for d in study.drivers if d.joint == drv_idx), None)
        if drv_spec and drv_spec.range:
            lim_override = (float(drv_spec.range[0]), float(drv_spec.range[1]))

    # Map precision tier -> (min_step, max_step) so `fast` preview stays fast even on tight-tolerance running fits,
    # `standard` balances adaptive refinement, and `exact` keeps full zero-FN Lipschitz resolution.
    span = abs((lim_override[1] - lim_override[0]) if lim_override else 180.0)
    if study.precision == "fast":
        max_step = max(1.0, span / 18.0)
        min_step: float | None = max_step
    elif study.precision == "exact":
        max_step = 1.0 if unit == "deg" else 0.4
        min_step = None
    else:
        max_step = min(6.0 if unit == "deg" else 2.0, max(0.5, span / 36.0))
        min_step = max(0.5 if unit == "deg" else 0.1, min(1.5 if unit == "deg" else 0.3, span / 120.0))

    drv_spec = next((d for d in study.drivers if d.joint == drv_idx), None)
    if drv_spec and drv_spec.max_step:
        max_step = min(max_step, float(drv_spec.max_step))
        if min_step is not None:
            min_step = min(min_step, max_step)

    sw = run_swept_dmu(
        shapes,
        assembly,
        drv_idx,
        limits_override=lim_override,
        min_gap_mm=max_pair_rule_gap,
        min_step=min_step,
        max_step=max_step,
        find_stop=True,
        envelope=False,
        out_dir=run_dir,
        progress_cb=progress_cb,
        coal_metas=coal_metas,
    )

    # Re-solve exact cluster poses across the sampled spectrum for binary frame cache & sensors
    km = KinematicChainModel(assembly, driver_index=drv_idx)
    raw_spec = list(sw.get("spectrum") or [])

    # In `hard_stop` mode, stop playback frames at physical hard-stop boundaries!
    hard_stops = sw.get("hard_stops") or []
    pos_stop = min((h["value"] for h in hard_stops if h.get("direction") == "positive"), default=inf)
    neg_stop = max((h["value"] for h in hard_stops if h.get("direction") == "negative"), default=-inf)
    if study.analysis_mode == "hard_stop" and hard_stops:
        raw_spec = [
            s for s in raw_spec if (neg_stop - 1e-4) <= float(s["value"]) <= (pos_stop + 1e-4)
        ]

    cache_frames: list[dict[str, Any]] = []
    posed_frames: list[tuple[dict[str, Any], dict[str, np.ndarray]]] = []
    guess = None
    unsolved_cnt = 0
    for s_item in raw_spec:
        q_v = float(s_item["value"])
        try:
            sol = km.solve(q_v, initial_guess=guess, ignore_limits=True)
            guess = sol["q_free"]
            poses = sol["poses"]
            solved_ok = True
        except ValueError:
            poses = {}
            solved_ok = False
            unsolved_cnt += 1
        ov_sum = sum(float(o.get("overlap_mm3") or 0.0) for o in (s_item.get("overlaps") or []))
        f_doc = {
            "solved": solved_ok,
            "poses": poses,
            "drivers": {str(drv_idx): q_v},
            "primary": q_v,
            "min_distance_mm": s_item.get("min_distance_mm"),
            "min_pair": s_item.get("min_pair"),
            "nearest_points_mm": s_item.get("nearest_points_mm"),
            "has_collision": bool(s_item.get("has_collision")),
            "overlap_mm3": round(ov_sum, 6),
            "overlaps": s_item.get("overlaps") or [],
        }
        cache_frames.append(f_doc)
        posed_frames.append((f_doc, poses))

    # Audit unreached tails of the requested driver range (e.g. closed-loop kinematic lockout before limits!)
    # Unless intentionally halted by `hard_stop`, any unreachable driver target MUST be recorded as `solved=False`
    # so unsolved ranges are never silently truncated into a false pass.
    if study.analysis_mode != "hard_stop":
        req_lims = sw.get("limits") or (list(lim_override) if lim_override else None)
        if req_lims and len(req_lims) == 2:
            req_lo, req_hi = float(min(req_lims[0], req_lims[1])), float(max(req_lims[0], req_lims[1]))
            reached_vals = [float(f["primary"]) for f in cache_frames if f.get("solved")]
            min_reached = min(reached_vals) if reached_vals else inf
            max_reached = max(reached_vals) if reached_vals else -inf
            target_n = max(19, int(drv_spec.steps) if drv_spec else 37)
            check_grid = np.linspace(req_lo, req_hi, target_n).tolist()
            tail_frames: list[tuple[float, dict[str, Any], dict[str, np.ndarray]]] = []
            for q_chk in check_grid:
                if min_reached - 1e-3 <= q_chk <= max_reached + 1e-3:
                    continue
                if any(abs(float(f["primary"]) - q_chk) <= 1e-3 for f in cache_frames):
                    continue
                try:
                    tsol = km.solve(float(q_chk), initial_guess=guess, ignore_limits=True)
                    guess = tsol["q_free"]
                    tf_doc = {
                        "solved": True,
                        "poses": tsol["poses"],
                        "drivers": {str(drv_idx): round(float(q_chk), 5)},
                        "primary": round(float(q_chk), 5),
                        "min_distance_mm": None,
                        "min_pair": None,
                        "nearest_points_mm": None,
                        "has_collision": False,
                        "overlap_mm3": 0.0,
                        "overlaps": [],
                    }
                    tail_frames.append((float(q_chk), tf_doc, tsol["poses"]))
                except ValueError:
                    unsolved_cnt += 1
                    uf_doc = {
                        "solved": False,
                        "poses": {},
                        "drivers": {str(drv_idx): round(float(q_chk), 5)},
                        "primary": round(float(q_chk), 5),
                        "min_distance_mm": None,
                        "min_pair": None,
                        "nearest_points_mm": None,
                        "has_collision": False,
                        "overlap_mm3": 0.0,
                        "overlaps": [],
                    }
                    tail_frames.append((float(q_chk), uf_doc, {}))
            if tail_frames:
                combined = [(float(f["primary"]), f, p) for f, p in zip(cache_frames, (pf[1] for pf in posed_frames), strict=False)]
                combined.extend(tail_frames)
                combined.sort(key=lambda it: it[0])
                cache_frames = [it[1] for it in combined]
                posed_frames = [(it[1], it[2]) for it in combined]

    # Also ensure peak overlap refined value from extrema search is inserted if missing from raw_spec
    wo = sw.get("worst_overlap")
    if wo and study.analysis_mode in ("full_path", "extrema_search"):
        wq = float(wo["value"])
        if all(abs(float(f["primary"]) - wq) > 1e-3 for f in cache_frames):
            try:
                wsol = km.solve(wq, ignore_limits=True)
                wf_doc = {
                    "solved": True,
                    "poses": wsol["poses"],
                    "drivers": {str(drv_idx): wq},
                    "primary": wq,
                    "min_distance_mm": 0.0,
                    "min_pair": [wo.get("a"), wo.get("b")],
                    "nearest_points_mm": None,
                    "has_collision": True,
                    "overlap_mm3": float(wo.get("overlap_mm3") or 0.0),
                    "overlaps": wo.get("pairs") or [],
                }
                ins_pos = next((i for i, f in enumerate(cache_frames) if float(f["primary"]) > wq), len(cache_frames))
                cache_frames.insert(ins_pos, wf_doc)
                posed_frames.insert(ins_pos, (wf_doc, wsol["poses"]))
            except ValueError:
                pass

    frame_cache_info = write_case_frame_cache(
        run_dir,
        case.id,
        list(km.moving_leaders),
        km.cluster_members,
        list(km.cluster_members.get(km.ground_cluster, [])),
        cache_frames,
    )

    # Audit step continuity for `unverified_intervals` disclosure
    unverified_intervals: list[dict[str, Any]] = []
    max_observed_step = 0.0
    for i in range(1, len(cache_frames)):
        dq = abs(float(cache_frames[i]["primary"]) - float(cache_frames[i - 1]["primary"]))
        max_observed_step = max(max_observed_step, dq)
        if study.precision == "fast" and dq > (4.0 if unit == "deg" else 1.5):
            unverified_intervals.append({"from": cache_frames[i - 1]["primary"], "to": cache_frames[i]["primary"], "reason": "快速预览粗采样区间"})

    # Extract structured engineering Events
    events: list[dict[str, Any]] = []
    for hs in hard_stops:
        nearest_idx = min(range(len(cache_frames)), key=lambda i: abs(float(cache_frames[i]["primary"]) - float(hs["value"])), default=0)
        events.append(
            DmuEvent(
                id=f"ev_stop_{case.id}_{len(events) + 1}",
                case_id=case.id,
                frame_index=nearest_idx,
                kind="hard_stop",
                severity="critical",
                driver_values={str(drv_idx): float(hs["value"])},
                primary_value=float(hs["value"]),
                unit=unit,
                parts=list(hs.get("pair") or []),
                metric_value=hs.get("clearance_mm"),
                metric_unit="mm",
                title=f"首次物理撞停 @ {hs['value']}{ '°' if unit == 'deg' else ' mm' }",
                detail=f"{' ↔ '.join(hs.get('pair') or [])} 接触边界 (二分精度 ≤ 0.005{unit})",
            ).model_dump(mode="json")
        )
    if wo:
        nearest_idx = min(range(len(cache_frames)), key=lambda i: abs(float(cache_frames[i]["primary"]) - float(wo["value"])), default=0)
        ov_meshes = sw.get("overlap_meshes") or []
        events.append(
            DmuEvent(
                id=f"ev_peak_{case.id}",
                case_id=case.id,
                frame_index=nearest_idx,
                kind="peak_overlap",
                severity="critical",
                driver_values={str(drv_idx): float(wo["value"])},
                primary_value=float(wo["value"]),
                unit=unit,
                parts=[p for p in (wo.get("a"), wo.get("b")) if p],
                metric_value=float(wo["overlap_mm3"]),
                metric_unit="mm3",
                overlap_mm3=float(wo["overlap_mm3"]),
                bbox_span_mm=wo.get("bbox_span_mm"),
                mesh=ov_meshes[0]["mesh"] if ov_meshes else None,
                title=f"最大动态干涉 {wo['overlap_mm3']:.3f} mm³ @ {wo['value']}{'°' if unit == 'deg' else ' mm'}",
                detail=f"{wo.get('a')} ↔ {wo.get('b')} · 三轴重叠跨度 {wo.get('bbox_span_mm')} mm",
            ).model_dump(mode="json")
        )
    if sw.get("min_clearance_mm") is not None and sw.get("min_clearance_at") is not None and sw.get("min_clearance_mm") > 0:
        mc_at = float(sw["min_clearance_at"])
        nearest_idx = min(range(len(cache_frames)), key=lambda i: abs(float(cache_frames[i]["primary"]) - mc_at), default=0)
        events.append(
            DmuEvent(
                id=f"ev_mingap_{case.id}",
                case_id=case.id,
                frame_index=nearest_idx,
                kind="min_clearance",
                severity="info" if float(sw["min_clearance_mm"]) >= max(0.5, max_pair_rule_gap) else "warning",
                driver_values={str(drv_idx): mc_at},
                primary_value=mc_at,
                unit=unit,
                parts=list(sw.get("min_clearance_pair") or []),
                metric_value=float(sw["min_clearance_mm"]),
                metric_unit="mm",
                nearest_points_mm=cache_frames[nearest_idx].get("nearest_points_mm") if cache_frames else None,
                title=f"全局最小动态间隙 {sw['min_clearance_mm']:.3f} mm @ {mc_at}{'°' if unit == 'deg' else ' mm'}",
                detail=" ↔ ".join(sw.get("min_clearance_pair") or []),
            ).model_dump(mode="json")
        )
    if unsolved_cnt > 0:
        first_unsolved_idx = next((i for i, f in enumerate(cache_frames) if not f.get("solved")), 0)
        uq = float(cache_frames[first_unsolved_idx]["primary"])
        events.append(
            DmuEvent(
                id=f"ev_unsolved_{case.id}",
                case_id=case.id,
                frame_index=first_unsolved_idx,
                kind="unsolved_pose",
                severity="critical",
                driver_values={str(drv_idx): uq},
                primary_value=uq,
                unit=unit,
                parts=[],
                title=f"机构闭环锁死 / 不可达边界 @ {uq}{'°' if unit == 'deg' else ' mm'}",
                detail=f"共有 {unsolved_cnt} 个采样姿态无法满足装配几何闭合，未求解姿态不计为通过",
            ).model_dump(mode="json")
        )

    tight_with_pose = [
        {**tc, "at_pose": {str(drv_idx): tc.get("at_value")}}
        for tc in (sw.get("tight_clearances") or [])
    ]

    case_out = {
        "case_id": case.id,
        "name": case.name,
        "kind": "single_sweep",
        "drivers": [drv_idx],
        "driver_labels": [j_meta.get("label") or f"#{drv_idx}"],
        "units": [unit],
        "limits": [list(sw.get("limits") or [0.0, 0.0])],
        "prescribed_kinematic_path": study.analysis_mode != "hard_stop",
        "samples_count": len(cache_frames),
        "solved_count": len(cache_frames) - unsolved_cnt,
        "unsolved_count": unsolved_cnt,
        "max_observed_step": round(max_observed_step, 5),
        "unverified_intervals": unverified_intervals,
        "has_collision": any(f["has_collision"] for f in cache_frames),
        "min_clearance_mm": sw.get("min_clearance_mm"),
        "min_clearance_at": {str(drv_idx): sw.get("min_clearance_at")} if sw.get("min_clearance_at") is not None else None,
        "min_clearance_pair": sw.get("min_clearance_pair"),
        "peak_overlap_mm3": float(wo["overlap_mm3"]) if wo else 0.0,
        "worst_overlap": wo,
        "hard_stops": hard_stops,
        "tight_clearances": tight_with_pose,
        "part_motion_extrema": sw.get("part_motion_extrema") or [],
        "joint_trajectories": sw.get("joint_trajectories") or [],
        "events": events,
        "frame_cache": frame_cache_info,
        "spectrum": [
            {k: v for k, v in f.items() if k != "poses"}
            for f in cache_frames
        ],
        "status": "partial" if unsolved_cnt > 0 else "completed",
    }
    return case_out, posed_frames


def _run_multi_grid_or_discrete_case(
    case: DmuLoadCase,
    study: DmuStudy,
    shapes: dict[str, Any],
    assembly: dict[str, Any],
    run_dir: Path,
    coal_metas: dict[str, dict[str, Any]],
    max_pair_rule_gap: float,
    progress_cb: Callable[[dict[str, Any]], None] | None,
) -> tuple[dict[str, Any], list[tuple[dict[str, Any], dict[str, np.ndarray]]]]:
    """Evaluate 2D/3D multi-DOF parameter grid (supports 10,000+ combinations) or discrete pose load case."""
    joints = assembly.get("joints") or []
    if case.kind == "discrete_pose":
        vals_map = {int(k): float(v) for k, v in (case.values or {}).items()}
        drivers = sorted(vals_map.keys()) or [int(i) for i in case.drivers]
    else:
        drivers = list(dict.fromkeys(int(i) for i in case.drivers))
    if not drivers:
        raise ValueError(f"工况 {case.name} 未指定驱动运动副")

    km = KinematicChainModel(assembly, driver_indices=drivers)
    axes: list[list[float]] = []
    limits: list[list[float]] = []
    units: list[str] = []
    labels: list[str] = []

    steps = max(2, int(case.grid_steps))
    for d_idx in drivers:
        j = joints[d_idx]
        u = "deg" if j.get("kind") == "revolute" else "mm"
        units.append(u)
        labels.append(j.get("label") or f"#{d_idx}")
        if case.kind == "discrete_pose":
            v_single = float((case.values or {}).get(str(d_idx), 0.0))
            axes.append([v_single])
            limits.append([v_single, v_single])
        else:
            rng = (case.ranges or {}).get(str(d_idx)) or j.get("limits") or ((-45.0, 45.0) if u == "deg" else (-20.0, 20.0))
            lo, hi = float(rng[0]), float(rng[1])
            pts = set(np.round(np.linspace(lo, hi, steps), 5).tolist())
            if lo <= 0.0 <= hi:
                pts.add(0.0)
            axes.append(sorted(pts))
            limits.append([lo, hi])

    keys = sorted(shapes.keys())
    raw_shapes = {k: (shapes[k].wrapped if hasattr(shapes[k], "wrapped") else shapes[k]) for k in keys}
    part_centers = {k: coal_metas[k]["center"] for k in keys}
    part_radii = {k: coal_metas[k]["radius"] for k in keys}
    eye4 = np.eye(4, dtype=np.float64)

    # Identify moving pairs & zero-pose touches
    zero_drv = {d: (0.0 if limits[i][0] <= 0.0 <= limits[i][1] else limits[i][0]) for i, d in enumerate(drivers)}
    try:
        z_poses = km.solve_multi(zero_drv, ignore_limits=True)["poses"]
    except ValueError:
        z_poses = {k: eye4 for k in keys}

    pair_set: set[tuple[str, str]] = set()
    for n, d in enumerate(drivers):
        prb = dict(zero_drv)
        prb[d] = limits[n][1] if abs(limits[n][1] - zero_drv[d]) > 1e-6 else limits[n][0]
        try:
            p_prb = km.solve_multi(prb, ignore_limits=True)["poses"]
        except ValueError:
            continue
        for a, b in combinations(keys, 2):
            if (a, b) in pair_set:
                continue
            r0 = np.linalg.inv(z_poses.get(a, eye4)) @ z_poses.get(b, eye4)
            r1 = np.linalg.inv(p_prb.get(a, eye4)) @ p_prb.get(b, eye4)
            if float(np.max(np.abs(r1 - r0))) > 1e-5:
                pair_set.add((a, b))
    pairs = sorted(pair_set)

    zero_touch: set[tuple[str, str]] = set()
    for a, b in pairs:
        if coal_pair_distance(coal_metas[a], z_poses.get(a, eye4), coal_metas[b], z_poses.get(b, eye4)) <= MESH_SAFETY_MARGIN:
            d0, _ = _exact_brep_distance(_pose_raw_shape(raw_shapes[a], z_poses.get(a, eye4)), _pose_raw_shape(raw_shapes[b], z_poses.get(b, eye4)))
            if d0 <= 0.02:
                zero_touch.add((a, b))

    combos = list(product(*axes))
    total = len(combos)
    large_batch = total > 1200  # Fast sphere+Coal broadphase mode for 10,000+ grids

    cache_frames: list[dict[str, Any]] = []
    posed_frames: list[tuple[dict[str, Any], dict[str, np.ndarray]]] = []
    heatmap_cells: list[dict[str, Any]] = []
    tight_best: dict[tuple[str, str], dict[str, Any]] = {}
    events: list[dict[str, Any]] = []

    global_min = inf
    global_min_pose: dict[str, float] | None = None
    global_min_pair: list[str] | None = None
    global_min_frame = 0
    peak_ov = 0.0
    peak_ov_pose: dict[str, float] | None = None
    peak_ov_pair: list[str] | None = None
    peak_ov_frame = 0
    unsolved_cnt = 0
    guess = None

    exact_thresh = MESH_SAFETY_MARGIN + max(0.35, max_pair_rule_gap)

    for idx_c, combo in enumerate(combos):
        drv_vals = {d: float(v) for d, v in zip(drivers, combo, strict=True)}
        drv_str = {str(d): round(float(v), 5) for d, v in drv_vals.items()}
        try:
            sol = km.solve_multi(drv_vals, initial_guess=guess, ignore_limits=True)
            guess = sol["q_free"]
            poses = sol["poses"]
        except ValueError:
            unsolved_cnt += 1
            f_unsolved = {
                "solved": False,
                "poses": {},
                "drivers": drv_str,
                "primary": float(combo[0]),
                "min_distance_mm": None,
                "min_pair": None,
                "nearest_points_mm": None,
                "has_collision": False,
                "overlap_mm3": 0.0,
                "overlaps": [],
            }
            cache_frames.append(f_unsolved)
            posed_frames.append((f_unsolved, {}))
            heatmap_cells.append(
                {
                    "frame_index": idx_c,
                    "values": [round(float(v), 5) for v in combo],
                    "solved": False,
                    "has_collision": False,
                    "min_distance_mm": None,
                    "overlap_mm3": 0.0,
                }
            )
            continue

        w_centers = {k: poses.get(k, eye4)[:3, :3] @ part_centers[k] + poses.get(k, eye4)[:3, 3] for k in keys}
        pose_min = inf
        pose_pair: tuple[str, str] | None = None
        pose_pts = None
        pose_hits: list[dict[str, Any]] = []
        pose_ov_vol = 0.0

        for a, b in pairs:
            is_zt = (a, b) in zero_touch
            sd = float(np.linalg.norm(w_centers[a] - w_centers[b])) - part_radii[a] - part_radii[b]
            if sd > exact_thresh and (is_zt or sd > pose_min + MESH_SAFETY_MARGIN):
                continue
            pa, pb = poses.get(a, eye4), poses.get(b, eye4)
            cd = coal_pair_distance(coal_metas[a], pa, coal_metas[b], pb)
            if cd > exact_thresh:
                if not is_zt and cd < pose_min:
                    pose_min, pose_pair = float(cd), (a, b)
                continue
            if large_batch and study.precision == "fast":
                if cd <= 0.0 and not is_zt:
                    pose_hits.append({"a": a, "b": b, "overlap_mm3": 0.01})
                    pose_min, pose_pair = 0.0, (a, b)
                elif not is_zt and cd < pose_min:
                    pose_min, pose_pair = max(0.0, float(cd)), (a, b)
                continue

            ra, rb = _pose_raw_shape(raw_shapes[a], pa), _pose_raw_shape(raw_shapes[b], pb)
            if cd <= MESH_SAFETY_MARGIN:
                vol, _ = _exact_boolean_overlap(ra, rb)
                if vol > VOLUME_EPS:
                    pose_hits.append({"a": a, "b": b, "overlap_mm3": round(vol, 6)})
                    pose_ov_vol += vol
                    pose_min, pose_pair = 0.0, (a, b)
                    if vol > peak_ov:
                        peak_ov, peak_ov_pose, peak_ov_pair, peak_ov_frame = vol, drv_str, [a, b], idx_c
                    continue
            if not is_zt:
                d_ex, pts_ex = _exact_brep_distance(ra, rb)
                if d_ex < pose_min:
                    pose_min, pose_pair, pose_pts = d_ex, (a, b), pts_ex
                if max_pair_rule_gap > 0.0 and d_ex < max_pair_rule_gap - 1e-5:
                    pk = tuple(sorted((a, b)))
                    prev = tight_best.get(pk)
                    if prev is None or d_ex < prev["distance_mm"]:
                        tight_best[pk] = {
                            "a": a,
                            "b": b,
                            "distance_mm": round(d_ex, 6),
                            "required_mm": round(max_pair_rule_gap, 6),
                            "deficit_mm": round(max_pair_rule_gap - d_ex, 6),
                            "at_pose": drv_str,
                        }

        d_clean = 0.0 if pose_hits else (round(pose_min, 6) if isfinite(pose_min) else None)
        if d_clean is not None and not pose_hits and d_clean < global_min:
            global_min, global_min_pose, global_min_pair, global_min_frame = d_clean, drv_str, list(pose_pair) if pose_pair else None, idx_c

        f_doc = {
            "solved": True,
            "poses": poses,
            "drivers": drv_str,
            "primary": float(combo[0]),
            "min_distance_mm": d_clean,
            "min_pair": list(pose_pair) if pose_pair else None,
            "nearest_points_mm": pose_pts,
            "has_collision": bool(pose_hits),
            "overlap_mm3": round(pose_ov_vol, 6),
            "overlaps": pose_hits,
        }
        cache_frames.append(f_doc)
        posed_frames.append((f_doc, poses))
        heatmap_cells.append(
            {
                "frame_index": idx_c,
                "values": [round(float(v), 5) for v in combo],
                "solved": True,
                "has_collision": bool(pose_hits),
                "min_distance_mm": d_clean,
                "min_pair": list(pose_pair) if pose_pair else None,
                "overlap_mm3": round(pose_ov_vol, 6),
            }
        )

        if progress_cb and (idx_c % max(1, total // 25) == 0 or idx_c + 1 == total):
            progress_cb(
                {
                    "phase": "dmu",
                    "stage": "grid",
                    "fraction": round((idx_c + 1) / max(1, total), 3),
                    "detail": f"组合工况「{case.name}」({idx_c + 1}/{total})",
                }
            )

    frame_cache_info = write_case_frame_cache(
        run_dir,
        case.id,
        list(km.moving_leaders),
        km.cluster_members,
        list(km.cluster_members.get(km.ground_cluster, [])),
        cache_frames,
    )

    if peak_ov > VOLUME_EPS and peak_ov_pose is not None:
        events.append(
            DmuEvent(
                id=f"ev_grid_peak_{case.id}",
                case_id=case.id,
                frame_index=peak_ov_frame,
                kind="peak_overlap",
                severity="critical",
                driver_values=peak_ov_pose,
                parts=peak_ov_pair or [],
                metric_value=round(peak_ov, 5),
                metric_unit="mm3",
                overlap_mm3=round(peak_ov, 5),
                title=f"组合工况最大碰撞 {peak_ov:.3f} mm³",
                detail=f"{' ↔ '.join(peak_ov_pair or [])} @ {peak_ov_pose}",
            ).model_dump(mode="json")
        )
    if isfinite(global_min) and global_min_pose is not None:
        events.append(
            DmuEvent(
                id=f"ev_grid_gap_{case.id}",
                case_id=case.id,
                frame_index=global_min_frame,
                kind="min_clearance",
                severity="warning" if global_min < max(0.5, max_pair_rule_gap) else "info",
                driver_values=global_min_pose,
                parts=global_min_pair or [],
                metric_value=round(global_min, 5),
                metric_unit="mm",
                title=f"组合工况最小间隙 {global_min:.3f} mm",
                detail=f"{' ↔ '.join(global_min_pair or [])} @ {global_min_pose}",
            ).model_dump(mode="json")
        )
    if unsolved_cnt > 0:
        events.append(
            DmuEvent(
                id=f"ev_grid_unsolved_{case.id}",
                case_id=case.id,
                frame_index=next((i for i, c in enumerate(heatmap_cells) if not c["solved"]), 0),
                kind="unsolved_pose",
                severity="warning",
                title=f"{unsolved_cnt} 个组合姿态超出机构可达闭环范围",
                detail="已在参数地图标为不可达斜纹区，不计为安全通过",
            ).model_dump(mode="json")
        )

    # Cap inline JSON spectrum on 10,000+ grids while keeping binary frame cache 100% intact!
    inline_cells = heatmap_cells if len(heatmap_cells) <= 2500 else heatmap_cells[:: max(1, ceil(len(heatmap_cells) / 2500))]

    case_out = {
        "case_id": case.id,
        "name": case.name,
        "kind": case.kind,
        "drivers": drivers,
        "driver_labels": labels,
        "units": units,
        "limits": limits,
        "axes": axes,
        "samples_count": total,
        "solved_count": total - unsolved_cnt,
        "unsolved_count": unsolved_cnt,
        "has_collision": any(c["has_collision"] for c in heatmap_cells),
        "min_clearance_mm": round(global_min, 6) if isfinite(global_min) else (0.0 if peak_ov > 0 else None),
        "min_clearance_at": global_min_pose,
        "min_clearance_pair": global_min_pair,
        "peak_overlap_mm3": round(peak_ov, 6),
        "tight_clearances": sorted(tight_best.values(), key=lambda r: r["distance_mm"]),
        "events": events,
        "heatmap": {
            "drivers": drivers,
            "labels": labels,
            "units": units,
            "axes": axes,
            "total_cells": total,
            "cells": inline_cells,
        },
        "frame_cache": frame_cache_info,
        "spectrum": [
            {k: v for k, v in f.items() if k != "poses"}
            for f in (cache_frames if len(cache_frames) <= 1000 else cache_frames[:1000])
        ],
        "status": "partial" if unsolved_cnt > 0 else "completed",
    }
    return case_out, posed_frames


def execute_study_run(
    *,
    run_id: str,
    seq_label: str,
    project_id: str,
    project_name: str,
    version_id: str,
    report: dict[str, Any],
    shapes: dict[str, Any],
    study: DmuStudy,
    run_dir: Path,
    baseline_report: dict[str, Any] | None = None,
    locked_fingerprints: dict[str, Any] | None = None,
    flexible_parts: list[str] | None = None,
    exempt_overlaps: list[dict[str, Any]] | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Execute a full DMU Study and persist an immutable Run record + binary pose frames + reports."""
    t_start = time.monotonic()
    run_dir.mkdir(parents=True, exist_ok=True)
    assembly = report.get("assembly") or {}
    parts_meta = report.get("parts") or []
    snapshot = build_run_snapshot(
        project_id,
        version_id,
        report,
        study,
        locked_fingerprints=locked_fingerprints,
    )

    diagnosis = diagnose_assembly(assembly) if assembly.get("joints") else None
    raw_shapes = {k: (shapes[k].wrapped if hasattr(shapes[k], "wrapped") else shapes[k]) for k in sorted(shapes)}
    coal_metas = build_coal_bvhs(raw_shapes, parts_meta=parts_meta)

    if progress_cb:
        progress_cb({"phase": "dmu", "stage": "static", "fraction": 0.08, "detail": "正在执行静态四类空间干涉与间隙矩阵分析…"})

    static_clash = (
        compute_static_clash_matrix(
            shapes,
            report,
            study,
            flexible_parts=flexible_parts,
            exempt_overlaps=exempt_overlaps,
            mesh_out_dir=run_dir,
            coal_metas=coal_metas,
        )
        if study.include_static_clash
        else None
    )

    max_pair_rule_gap = max(
        (float(r.min_val or 0.0) for r in study.rules if r.enabled and not r.exempt and r.kind == "min_clearance"),
        default=0.0,
    )

    active_cases = [c for c in study.cases if c.enabled]
    case_results: list[dict[str, Any]] = []
    sensors_by_case: dict[str, list[dict[str, Any]]] = {}
    envelopes_out: list[dict[str, Any]] = []
    envelope_warnings: list[str] = []
    exec_status = "completed"

    for c_pos, case in enumerate(active_cases):
        if not assembly.get("joints"):
            break
        if progress_cb:
            progress_cb(
                {
                    "phase": "dmu",
                    "stage": "case",
                    "fraction": round(0.15 + 0.65 * (c_pos / max(1, len(active_cases))), 3),
                    "detail": f"正在求解工况 ({c_pos + 1}/{len(active_cases)})：{case.name}…",
                }
            )
        try:
            if case.kind == "single_sweep":
                c_res, posed_frames = _run_single_sweep_case(
                    case, study, shapes, assembly, run_dir, coal_metas, max_pair_rule_gap, progress_cb
                )
            else:
                c_res, posed_frames = _run_multi_grid_or_discrete_case(
                    case, study, shapes, assembly, run_dir, coal_metas, max_pair_rule_gap, progress_cb
                )
        except Exception as exc:
            c_res = {
                "case_id": case.id,
                "name": case.name,
                "kind": case.kind,
                "drivers": case.drivers,
                "samples_count": 0,
                "solved_count": 0,
                "unsolved_count": 1,
                "has_collision": False,
                "events": [],
                "status": "failed",
                "error": str(exc)[:240],
            }
            posed_frames = []
            exec_status = "partial"

        if c_res.get("status") == "partial":
            exec_status = "partial"
        case_results.append(c_res)

        if posed_frames and study.sensors:
            sensors_by_case[case.id] = evaluate_sensors_for_case(
                study.sensors,
                posed_frames,
                parts_meta,
                raw_shapes=raw_shapes,
                coal_metas=coal_metas,
            )

        if study.include_envelope and posed_frames and c_pos == 0:
            grounded_set = set(assembly.get("grounded") or [])
            env_parts = [k for k in study.envelope_parts if k in shapes] or [
                k for k in sorted(shapes) if k not in grounded_set
            ][:8]
            if env_parts:
                try:
                    env_meta, env_clearances = generate_motion_envelope(
                        run_id=run_id,
                        study_id=study.id,
                        case_id=case.id,
                        level=study.envelope_level,
                        source_parts=env_parts,
                        posed_frames=posed_frames,
                        shapes=shapes,
                        out_dir=run_dir,
                        safety_margin_mm=study.envelope_safety_mm,
                        precision=study.precision,
                        source_version_id=version_id,
                        source_geometry_hash=snapshot.geometry_hash,
                        parts_meta=parts_meta,
                    )
                    envelopes_out.append({**env_meta.model_dump(mode="json"), "neighbor_clearances": env_clearances})
                except Exception as exc:
                    envelope_warnings.append(f"运动包络生成异常：{str(exc)[:180]}")

    disassembly_out = None
    if study.include_disassembly:
        if progress_cb:
            progress_cb({"phase": "dmu", "stage": "disassembly", "fraction": 0.85, "detail": "正在核查拆装顺序与无碰撞抽离通道…"})
        disassembly_out = check_disassembly(shapes, assembly or None, coal_metas=coal_metas)

    # Strictly gate dynamics: ONLY compute quasi-static torques when explicitly requested (never default misleading numbers!)
    dynamics_out: list[dict[str, Any]] = []
    if study.dynamics_level == "quasi_static" and assembly.get("joints") and study.drivers:
        if progress_cb:
            progress_cb({"phase": "dmu", "stage": "dynamics", "fraction": 0.92, "detail": "正在按准静态载荷条件估算驱动力矩与支反力…"})
        grav = tuple(float(x) for x in (study.gravity_mm_s2 or DEFAULT_GRAVITY_MM_S2))
        shared_mp: dict[str, dict[str, Any]] = {}
        for d_spec in study.drivers[:4]:
            try:
                dyn = run_dynamics(
                    shapes,
                    assembly,
                    d_spec.joint,
                    parts_meta=parts_meta,
                    gravity_mm_s2=(grav[0], grav[1], grav[2]),
                    rpm=float(study.rpm),
                    external_torque_nmm=float(study.external_torque_nmm),
                    samples=17,
                    mass_props_cache=shared_mp,
                )
                dyn["confidence_level"] = "quasi_static_L1"
                dynamics_out.append(dyn)
            except Exception as exc:
                dynamics_out.append({"joint": d_spec.joint, "error": str(exc)[:220], "confidence_level": "failed"})

    hp_drifts = compute_interface_drifts(baseline_report, report) if baseline_report else []
    rule_verdicts, issues_models, eng_status = evaluate_engineering_rules(
        study.rules,
        static_clash=static_clash,
        case_results=case_results,
        sensor_results_by_case=sensors_by_case,
        parts_meta=parts_meta,
        hardpoint_drifts=hp_drifts,
    )
    issues_json = [iss.model_dump(mode="json") for iss in issues_models]

    disclosures: list[str] = [
        f"检测精度档位：{study.precision} · 运动分析模式：{study.analysis_mode}",
        *envelope_warnings,
    ]
    if study.analysis_mode != "hard_stop" and any(c.get("has_collision") for c in case_results):
        disclosures.append("全行程模式下的穿透后姿态属于规定运动学几何路径分析，不代表真实刚体可穿入运动。")
    if study.dynamics_level == "kinematic":
        disclosures.append("当前算例为 L0 纯运动学与空间几何分析，未启用质量/外载假设下的驱动扭矩估算。")
    elif study.dynamics_level == "quasi_static":
        disclosures.append("力学结果为 L1 准静态估算（忽略摩擦与接触阻尼，未指定材质件按默认铝合金密度计）。")
    for c in case_results:
        if c.get("unverified_intervals"):
            disclosures.append(f"工况「{c['name']}」为快速预览粗采样，含 {len(c['unverified_intervals'])} 段未连续证明区间。")
        if int(c.get("unsolved_count") or 0) > 0:
            disclosures.append(f"工况「{c['name']}」含 {c['unsolved_count']} 个无法装配闭合的姿态，已单列为未验证/不可达。")

    solved_total = sum(int(c.get("solved_count") or 0) for c in case_results)
    unsolved_total = sum(int(c.get("unsolved_count") or 0) for c in case_results)
    dyn_clashes = sum(1 for c in case_results if c.get("has_collision"))
    static_hard_cnt = len((static_clash or {}).get("hard_clashes") or [])

    run_doc: dict[str, Any] = {
        "id": run_id,
        "seq_label": seq_label,
        "project_id": project_id,
        "study_id": study.id,
        "study_name": study.name,
        "created_ts": round(time.time(), 3),
        "duration_ms": max(1, int((time.monotonic() - t_start) * 1000)),
        "execution_status": exec_status,
        "validity_status": "valid",
        "engineering_status": eng_status,
        "stale_reasons": [],
        "snapshot": snapshot.model_dump(mode="json"),
        "metric_definitions": METRIC_DEFINITIONS,
        "disclosures": disclosures,
        "diagnosis": diagnosis,
        "static_clash": static_clash,
        "cases": case_results,
        "sensors_by_case": sensors_by_case,
        "rule_verdicts": rule_verdicts,
        "issues": issues_json,
        "envelopes": envelopes_out,
        "disassembly": disassembly_out,
        "dynamics": dynamics_out,
        "dynamics_level": study.dynamics_level,
        "counts": {
            "cases": len(case_results),
            "solved_frames": solved_total,
            "unsolved_frames": unsolved_total,
            "static_clashes": static_hard_cnt,
            "dynamic_clashes": dyn_clashes,
            "issues": len(issues_json),
            "rules_total": len(rule_verdicts),
            "rules_passed": sum(1 for v in rule_verdicts if v.get("status") in ("pass", "exempt")),
        },
    }
    part_labels = {
        str(p["key"]): str(p.get("label") or p["key"])
        for p in parts_meta
        if isinstance(p, dict) and p.get("key")
    }
    joint_labels = {
        str(idx): (str(j.get("label") or f"J{idx}"), "deg" if j.get("kind") == "revolute" else "mm")
        for idx, j in enumerate(assembly.get("joints") or [])
    }
    report_files = export_all_report_artifacts(
        run_doc,
        run_dir,
        project_name=project_name,
        part_labels=part_labels,
        joint_labels=joint_labels,
    )
    run_doc["report_files"] = report_files
    return run_doc


def reevaluate_run_rules_and_sensors(
    *,
    new_run_id: str,
    seq_label: str,
    source_run_doc: dict[str, Any],
    source_run_dir: Path,
    new_run_dir: Path,
    study: DmuStudy,
    version_id: str,
    report: dict[str, Any],
    shapes: dict[str, Any] | None = None,
    project_name: str = "EasyCAD 工程",
) -> dict[str, Any]:
    """Fast incremental Run when geometry & kinematics match (`partially_stale`): reuses cached binary frames!"""
    t0 = time.monotonic()
    new_run_dir.mkdir(parents=True, exist_ok=True)
    # Copy cached binary frame files & meshes so the new Run is self-contained and immutable
    for child in source_run_dir.iterdir():
        if child.is_file() and (child.name.startswith("frames_") or child.name.endswith(".json") or child.name.endswith(".step")):
            if child.name != "run.json":
                shutil.copy2(child, new_run_dir / child.name)

    parts_meta = report.get("parts") or []
    raw_shapes = {k: (s.wrapped if hasattr(s, "wrapped") else s) for k, s in (shapes or {}).items()} if shapes else None
    coal_metas = build_coal_bvhs(raw_shapes, parts_meta=parts_meta) if raw_shapes else None

    sensors_by_case: dict[str, list[dict[str, Any]]] = {}
    for c in source_run_doc.get("cases") or []:
        cid = c["case_id"]
        posed_frames = reconstruct_full_poses_from_cache(new_run_dir, cid)
        if posed_frames and study.sensors:
            sensors_by_case[cid] = evaluate_sensors_for_case(
                study.sensors,
                posed_frames,
                parts_meta,
                raw_shapes=raw_shapes,
                coal_metas=coal_metas,
            )

    static_clash = (
        compute_static_clash_matrix(shapes, report, study, mesh_out_dir=new_run_dir, coal_metas=coal_metas)
        if (shapes and study.include_static_clash)
        else source_run_doc.get("static_clash")
    )

    rule_verdicts, issues_models, eng_status = evaluate_engineering_rules(
        study.rules,
        static_clash=static_clash,
        case_results=source_run_doc.get("cases") or [],
        sensor_results_by_case=sensors_by_case,
        parts_meta=parts_meta,
    )
    issues_json = [iss.model_dump(mode="json") for iss in issues_models]
    snapshot = build_run_snapshot(
        study.project_id,
        version_id,
        report,
        study,
        locked_fingerprints=(source_run_doc.get("snapshot") or {}).get("locked_fingerprints"),
    )

    new_doc = {
        **source_run_doc,
        "id": new_run_id,
        "seq_label": seq_label,
        "reused_frames_from": source_run_doc.get("id"),
        "created_ts": round(time.time(), 3),
        "duration_ms": max(1, int((time.monotonic() - t0) * 1000)),
        "validity_status": "valid",
        "engineering_status": eng_status,
        "stale_reasons": [],
        "snapshot": snapshot.model_dump(mode="json"),
        "static_clash": static_clash,
        "sensors_by_case": sensors_by_case,
        "rule_verdicts": rule_verdicts,
        "issues": issues_json,
        "counts": {
            **(source_run_doc.get("counts") or {}),
            "static_clashes": len((static_clash or {}).get("hard_clashes") or []),
            "issues": len(issues_json),
            "rules_total": len(rule_verdicts),
            "rules_passed": sum(1 for v in rule_verdicts if v.get("status") in ("pass", "exempt")),
        },
    }
    part_labels = {
        str(p["key"]): str(p.get("label") or p["key"])
        for p in parts_meta
        if isinstance(p, dict) and p.get("key")
    }
    joint_labels = {
        str(idx): (str(j.get("label") or f"J{idx}"), "deg" if j.get("kind") == "revolute" else "mm")
        for idx, j in enumerate(((report.get("assembly") or {}).get("joints") or []))
    }
    new_doc["report_files"] = export_all_report_artifacts(
        new_doc,
        new_run_dir,
        project_name=project_name,
        part_labels=part_labels,
        joint_labels=joint_labels,
    )
    return new_doc


__all__ = ["METRIC_DEFINITIONS", "compute_static_clash_matrix", "execute_study_run", "reevaluate_run_rules_and_sensors", "uuid4"]
