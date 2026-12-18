"""Design for Assembly (DFA) collision-free extraction path verification.

Uses Coal concave OBBRSS BVH broadphase + exact OCCT BRepAlgoAPI_Common overlap verification to test
whether each part can be extracted along its joint axes or principal axes without penetrating any
neighboring solids (sliding surface contact with zero overlap volume is permitted).
"""

from __future__ import annotations

from typing import Any

import numpy as np
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.gp import gp_Trsf, gp_Vec

from studio.checks.swept_dmu import (
    MESH_SAFETY_MARGIN,
    VOLUME_EPS,
    _exact_boolean_overlap,
    build_coal_bvh,
    coal_pair_distance,
)


def _unit(v: np.ndarray) -> np.ndarray | None:
    n = float(np.linalg.norm(v))
    if n < 1e-10:
        return None
    return v / n


def _shape_box(raw_shape) -> tuple[np.ndarray, np.ndarray]:
    box = Bnd_Box()
    BRepBndLib.Add_s(raw_shape, box, False)
    if box.IsVoid():
        return np.zeros(3), np.zeros(3)
    mn, mx = box.CornerMin(), box.CornerMax()
    return np.array([mn.X(), mn.Y(), mn.Z()], dtype=np.float64), np.array([mx.X(), mx.Y(), mx.Z()], dtype=np.float64)


def _translate_raw(raw_shape, vec: np.ndarray):
    trsf = gp_Trsf()
    trsf.SetTranslation(gp_Vec(float(vec[0]), float(vec[1]), float(vec[2])))
    return BRepBuilderAPI_Transform(raw_shape, trsf, True).Shape()


def _dedup_directions(dirs: list[np.ndarray]) -> list[np.ndarray]:
    out: list[np.ndarray] = []
    for d in dirs:
        u = _unit(d)
        if u is None:
            continue
        if all(float(np.dot(u, existing)) < 0.998 for existing in out):
            out.append(u)
    return out


def _candidate_directions(part_key: str, assembly: dict[str, Any] | None) -> list[np.ndarray]:
    raw_dirs: list[np.ndarray] = []
    if assembly:
        for j in assembly.get("joints") or []:
            if part_key in (j.get("a"), j.get("b")) and j.get("axis"):
                ax = np.asarray(j["axis"], dtype=np.float64)
                raw_dirs.append(ax)
                raw_dirs.append(-ax)
    # Always include all 6 principal axes (+Z first as typical top-down assembly direction)
    raw_dirs.extend(
        [
            np.array([0.0, 0.0, 1.0]),
            np.array([0.0, 0.0, -1.0]),
            np.array([1.0, 0.0, 0.0]),
            np.array([-1.0, 0.0, 0.0]),
            np.array([0.0, 1.0, 0.0]),
            np.array([0.0, -1.0, 0.0]),
        ]
    )
    return _dedup_directions(raw_dirs)


def _escape_distance(
    part_min: np.ndarray,
    part_max: np.ndarray,
    other_min: np.ndarray,
    other_max: np.ndarray,
    direction: np.ndarray,
) -> float:
    """Distance along `direction` until the part AABB completely clears all other parts' AABB."""
    corners_p = np.array(
        [[x, y, z] for x in (part_min[0], part_max[0]) for y in (part_min[1], part_max[1]) for z in (part_min[2], part_max[2])]
    )
    corners_o = np.array(
        [[x, y, z] for x in (other_min[0], other_max[0]) for y in (other_min[1], other_max[1]) for z in (other_min[2], other_max[2])]
    )
    p_min_proj = float(np.min(corners_p @ direction))
    o_max_proj = float(np.max(corners_o @ direction))
    return max(2.0, (o_max_proj - p_min_proj) + 5.0)


def check_disassembly(
    shapes: dict[str, Any],
    assembly: dict[str, Any] | None = None,
    *,
    part_keys: list[str] | None = None,
) -> dict[str, Any]:
    """Check collision-free axial/principal extraction paths (DFA) for assembly parts."""
    keys = sorted(shapes.keys())
    if len(keys) <= 1:
        return {
            "parts": [
                {
                    "key": k,
                    "extractable": True,
                    "best_direction": [0.0, 0.0, 1.0],
                    "clearance_travel_mm": 0.0,
                    "blocked_by": [],
                }
                for k in keys
            ],
            "all_extractable": True,
            "trapped_parts": [],
        }

    targets = [k for k in (part_keys or keys) if k in shapes]
    raw_shapes = {k: (shapes[k].wrapped if hasattr(shapes[k], "wrapped") else shapes[k]) for k in keys}
    coal_metas = {k: build_coal_bvh(raw_shapes[k]) for k in keys}
    boxes = {k: _shape_box(raw_shapes[k]) for k in keys}
    eye4 = np.eye(4)

    grounded = set((assembly or {}).get("grounded") or [])
    results: list[dict[str, Any]] = []
    trapped: list[str] = []

    for key in targets:
        others = [k for k in keys if k != key]
        o_min = np.min([boxes[k][0] for k in others], axis=0)
        o_max = np.max([boxes[k][1] for k in others], axis=0)
        p_min, p_max = boxes[key]
        origin = 0.5 * (p_min + p_max)
        dirs = _candidate_directions(key, assembly)

        best_dir: list[float] | None = None
        best_travel: float | None = None
        blocked_details: list[dict[str, Any]] = []

        for u in dirs:
            escape = _escape_distance(p_min, p_max, o_min, o_max, u)
            # Adaptive step march along u using Coal broadphase + OCCT boolean truth
            s = 0.25  # Start just beyond zero to distinguish sliding contact from blocking wall
            min_step = 0.4
            max_step = max(1.5, escape / 24.0)
            blocked_by_key: str | None = None
            blocked_at_mm: float | None = None
            max_iters = 260
            it = 0

            while s <= escape and it < max_iters:
                it += 1
                pose_p = np.eye(4)
                pose_p[:3, 3] = u * s
                # Compute minimum Coal distance across all other parts
                min_coal_d = float("inf")
                near_others: list[str] = []
                for ok in others:
                    cd = coal_pair_distance(coal_metas[key], pose_p, coal_metas[ok], eye4)
                    if cd < min_coal_d:
                        min_coal_d = cd
                    if cd <= MESH_SAFETY_MARGIN + 0.05:
                        near_others.append(ok)

                if near_others:
                    moved_shape = _translate_raw(raw_shapes[key], u * s)
                    for ok in near_others:
                        vol, _ = _exact_boolean_overlap(moved_shape, raw_shapes[ok])
                        if vol > VOLUME_EPS:
                            blocked_by_key = ok
                            blocked_at_mm = round(float(s), 3)
                            break
                    if blocked_by_key is not None:
                        break

                if s >= escape:
                    break
                # Safe step: never jump across a thin wall when Coal distance is small
                safe_step = max(min_step, min(max_step, 0.5 * max(0.0, min_coal_d - 0.05)))
                next_s = min(escape, s + safe_step)
                if next_s <= s + 1e-9:
                    break
                s = next_s

            if blocked_by_key is None:
                travel = round(float(escape), 2)
                if best_travel is None or travel < best_travel:
                    best_travel = travel
                    best_dir = [round(float(x), 6) for x in u]
            else:
                blocked_details.append(
                    {
                        "direction": [round(float(x), 4) for x in u],
                        "blocker": blocked_by_key,
                        "blocked_at_mm": blocked_at_mm,
                    }
                )

        extractable = best_dir is not None
        if not extractable:
            trapped.append(key)

        results.append(
            {
                "key": key,
                "grounded": key in grounded,
                "extractable": extractable,
                "best_direction": best_dir,
                "clearance_travel_mm": best_travel,
                "origin": [round(float(x), 4) for x in origin],
                "blocked_by": [] if extractable else blocked_details[:6],
            }
        )

    return {
        "parts": results,
        "all_extractable": len(trapped) == 0,
        "trapped_parts": trapped,
    }
