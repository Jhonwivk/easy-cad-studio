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
    coal_metas: dict[str, dict[str, Any]] | None = None,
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
    if coal_metas is None:
        coal_metas = {k: build_coal_bvh(raw_shapes[k]) for k in keys}
    else:
        coal_metas = {k: (coal_metas[k] if k in coal_metas else build_coal_bvh(raw_shapes[k])) for k in keys}
    boxes = {k: _shape_box(raw_shapes[k]) for k in keys}
    eye4 = np.eye(4)

    grounded = set((assembly or {}).get("grounded") or [])

    def _test_part_against(key: str, active_others: list[str]) -> tuple[list[float] | None, float | None, list[dict[str, Any]]]:
        p_min, p_max = boxes[key]
        if not active_others:
            return [0.0, 0.0, 1.0], 0.0, []
        o_min = np.min([boxes[k][0] for k in active_others], axis=0)
        o_max = np.max([boxes[k][1] for k in active_others], axis=0)
        dirs = _candidate_directions(key, assembly)
        best_dir: list[float] | None = None
        best_travel: float | None = None
        blocked_details: list[dict[str, Any]] = []

        for u in dirs:
            escape = _escape_distance(p_min, p_max, o_min, o_max, u)
            # Swept AABB pre-filter: only other parts whose AABB overlaps the swept extraction prism can block
            delta = u * escape
            swept_min = np.minimum(p_min, p_min + delta) - (MESH_SAFETY_MARGIN + 0.2)
            swept_max = np.maximum(p_max, p_max + delta) + (MESH_SAFETY_MARGIN + 0.2)
            cand_others = [
                ok
                for ok in active_others
                if bool(np.all(boxes[ok][1] >= swept_min) and np.all(boxes[ok][0] <= swept_max))
            ]
            if not cand_others:
                travel = round(float(escape), 2)
                if best_travel is None or travel < best_travel:
                    best_travel = travel
                    best_dir = [round(float(x), 6) for x in u]
                continue

            s = 0.25
            min_step = max(0.5, min(2.0, escape / 32.0))
            max_step = max(2.0, escape / 16.0)
            blocked_by_key: str | None = None
            blocked_at_mm: float | None = None
            max_iters = 80
            it = 0
            c_key = coal_metas[key]["center"]
            r_key = coal_metas[key]["radius"]

            while s <= escape and it < max_iters:
                it += 1
                shift = u * s
                pose_p = np.eye(4)
                pose_p[:3, 3] = shift
                c_moved = c_key + shift
                min_coal_d = float("inf")
                near_others: list[str] = []
                for ok in cand_others:
                    sd = float(np.linalg.norm(c_moved - coal_metas[ok]["center"])) - r_key - coal_metas[ok]["radius"]
                    if sd > MESH_SAFETY_MARGIN + 0.05 and sd >= min_coal_d:
                        continue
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
                # Stop searching remaining directions once a clean extraction axis is proven
                break
            else:
                blocked_details.append(
                    {
                        "direction": [round(float(x), 4) for x in u],
                        "blocker": blocked_by_key,
                        "blocked_at_mm": blocked_at_mm,
                    }
                )
        return best_dir, best_travel, blocked_details

    # Onion-peel iterative disassembly sequencing: peel directly extractable parts wave by wave
    remaining = set(keys)
    extracted_info: dict[str, dict[str, Any]] = {}
    initial_blockers: dict[str, set[str]] = {}
    disassembly_sequence: list[dict[str, Any]] = []
    removed_so_far: list[str] = []
    step_no = 0

    while True:
        step_no += 1
        # Peel non-grounded parts first so grounded base stays as fixture; peel grounded last if requested
        pool = [k for k in sorted(remaining) if k not in grounded]
        if not pool:
            pool = sorted(remaining)
        if not pool:
            break
        wave_keys: list[str] = []
        wave_data: dict[str, tuple[list[float] | None, float | None, list[dict[str, Any]]]] = {}
        for k in pool:
            others = [ok for ok in sorted(remaining) if ok != k]
            bdir, btravel, bdetails = _test_part_against(k, others)
            if step_no == 1:
                initial_blockers[k] = {d["blocker"] for d in bdetails}
            wave_data[k] = (bdir, btravel, bdetails)
            if bdir is not None:
                wave_keys.append(k)
        if not wave_keys:
            # Record final trapped state for remaining parts
            for k in sorted(remaining):
                if k not in wave_data:
                    others = [ok for ok in sorted(remaining) if ok != k]
                    wave_data[k] = _test_part_against(k, others)
                _, _, bdetails = wave_data[k]
                p_min, p_max = boxes[k]
                origin = 0.5 * (p_min + p_max)
                extracted_info[k] = {
                    "key": k,
                    "grounded": k in grounded,
                    "extractable": False,
                    "sequence_step": None,
                    "prerequisite_parts": [],
                    "best_direction": None,
                    "clearance_travel_mm": None,
                    "origin": [round(float(x), 4) for x in origin],
                    "blocked_by": bdetails[:6],
                }
            break
        disassembly_sequence.append({"step": step_no, "keys": wave_keys})
        for k in wave_keys:
            bdir, btravel, _ = wave_data[k]
            p_min, p_max = boxes[k]
            origin = 0.5 * (p_min + p_max)
            prereqs = [r for r in removed_so_far if r in initial_blockers.get(k, set())]
            extracted_info[k] = {
                "key": k,
                "grounded": k in grounded,
                "extractable": True,
                "sequence_step": step_no,
                "prerequisite_parts": prereqs,
                "best_direction": bdir,
                "clearance_travel_mm": btravel,
                "origin": [round(float(x), 4) for x in origin],
                "blocked_by": [],
            }
            remaining.discard(k)
        removed_so_far.extend(wave_keys)
        if not remaining:
            break

    results = [extracted_info[k] for k in targets if k in extracted_info]
    trapped = [r["key"] for r in results if not r["extractable"]]

    return {
        "parts": results,
        "all_extractable": len(trapped) == 0,
        "trapped_parts": trapped,
        "disassembly_sequence": disassembly_sequence,
    }
