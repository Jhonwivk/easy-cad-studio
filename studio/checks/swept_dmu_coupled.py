"""Multi-driver combined-pose DMU: evaluate a grid of simultaneous joint values (e.g. jounce x steer)."""

from __future__ import annotations

from collections.abc import Callable
from itertools import combinations, product
from math import inf, isfinite
from pathlib import Path
from typing import Any

import numpy as np

from studio.assembly.solver import KinematicChainModel
from studio.checks.swept_dmu import (
    MESH_SAFETY_MARGIN,
    VOLUME_EPS,
    _exact_boolean_overlap,
    _exact_brep_distance,
    _pose_raw_shape,
    _write_envelope_json,
    build_coal_bvh,
    coal_pair_distance,
)


def run_coupled_dmu(
    shapes: dict[str, Any],
    assembly: dict[str, Any],
    driver_indices: list[int],
    *,
    grid_steps: int = 9,
    min_gap_mm: float = 0.0,
    envelope: bool = False,
    out_dir: Path | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    coal_metas: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Check every combination of several drivers on a grid that always includes zero and all corners."""
    joints = assembly.get("joints") or []
    drivers = list(dict.fromkeys(int(i) for i in driver_indices))
    if len(drivers) < 2:
        raise ValueError("组合工况检查至少需要 2 个运动副")
    for i in drivers:
        if not 0 <= i < len(joints) or joints[i].get("kind") not in ("revolute", "slider"):
            raise ValueError(f"运动副 #{i} 不是可驱动的转动副或移动副")
    model = KinematicChainModel(assembly, driver_indices=drivers)
    steps = max(3, min(int(grid_steps), 41))
    axes: list[list[float]] = []
    limits: list[list[float]] = []
    units: list[str] = []
    for i in drivers:
        j = joints[i]
        unit = "deg" if j["kind"] == "revolute" else "mm"
        lo, hi = (j.get("limits") or ((-90.0, 90.0) if unit == "deg" else (-25.0, 25.0)))
        lo, hi = float(lo), float(hi)
        vals = set(np.round(np.linspace(lo, hi, steps), 6).tolist())
        if lo <= 0.0 <= hi:
            vals.add(0.0)
        axes.append(sorted(vals))
        limits.append([lo, hi])
        units.append(unit)

    keys = sorted(shapes)
    raw = {k: (shapes[k].wrapped if hasattr(shapes[k], "wrapped") else shapes[k]) for k in keys}
    metas = {k: (coal_metas or {}).get(k) or build_coal_bvh(raw[k]) for k in keys}
    eye4 = np.eye(4)

    # Pairs that move relative to each other under any single driver
    zero_poses = model.solve_multi({i: 0.0 if limits[n][0] <= 0 <= limits[n][1] else limits[n][0] for n, i in enumerate(drivers)}, ignore_limits=True)["poses"]
    pair_set: set[tuple[str, str]] = set()
    for n, i in enumerate(drivers):
        probe = {d: (0.0 if limits[m][0] <= 0 <= limits[m][1] else limits[m][0]) for m, d in enumerate(drivers)}
        probe[i] = limits[n][1] if abs(limits[n][1]) > 1e-6 else limits[n][0]
        try:
            p = model.solve_multi(probe, ignore_limits=True)["poses"]
        except ValueError:
            continue
        for a, b in combinations(keys, 2):
            if (a, b) in pair_set:
                continue
            r0 = np.linalg.inv(zero_poses.get(a, eye4)) @ zero_poses.get(b, eye4)
            r1 = np.linalg.inv(p.get(a, eye4)) @ p.get(b, eye4)
            if float(np.max(np.abs(r1 - r0))) > 1e-6:
                pair_set.add((a, b))
    pairs = sorted(pair_set)

    # Initial-pose touches (pins in bores) stay checked for volume overlap, but not counted as tight clearances
    zero_touch: set[tuple[str, str]] = set()
    for a, b in pairs:
        cd = coal_pair_distance(metas[a], zero_poses.get(a, eye4), metas[b], zero_poses.get(b, eye4))
        if cd <= MESH_SAFETY_MARGIN:
            d0, _ = _exact_brep_distance(_pose_raw_shape(raw[a], zero_poses.get(a, eye4)), _pose_raw_shape(raw[b], zero_poses.get(b, eye4)))
            if d0 <= 0.02:
                zero_touch.add((a, b))

    combos = list(product(*axes))
    total = len(combos)
    samples: list[dict[str, Any]] = []
    collisions: list[dict[str, Any]] = []
    tight: dict[tuple[str, str], dict[str, Any]] = {}
    pose_snaps: list[dict[str, np.ndarray]] = []
    global_min = inf
    worst_pose: list[float] | None = None
    worst_pair: list[str] | None = None
    unsolved = 0
    guess = None
    for n_c, combo in enumerate(combos, start=1):
        values = {d: float(v) for d, v in zip(drivers, combo, strict=True)}
        try:
            sol = model.solve_multi(values, initial_guess=guess, ignore_limits=True)
        except ValueError:
            unsolved += 1
            samples.append({"values": list(combo), "solved": False})
            continue
        guess = sol["q_free"]
        poses = sol["poses"]
        pose_snaps.append(poses)
        pose_min = inf
        pose_pair: tuple[str, str] | None = None
        pose_hits: list[dict[str, Any]] = []
        for a, b in pairs:
            pa, pb = poses.get(a, eye4), poses.get(b, eye4)
            cd = coal_pair_distance(metas[a], pa, metas[b], pb)
            if cd > max(MESH_SAFETY_MARGIN, min_gap_mm + MESH_SAFETY_MARGIN):
                if cd < pose_min:
                    pose_min, pose_pair = cd, (a, b)
                continue
            ra, rb = _pose_raw_shape(raw[a], pa), _pose_raw_shape(raw[b], pb)
            vol, _ = _exact_boolean_overlap(ra, rb) if cd <= MESH_SAFETY_MARGIN else (0.0, None)
            if vol > VOLUME_EPS:
                pose_hits.append({"a": a, "b": b, "overlap_mm3": round(vol, 6)})
                pose_min, pose_pair = 0.0, (a, b)
                continue
            d, _ = _exact_brep_distance(ra, rb)
            if d < pose_min:
                pose_min, pose_pair = d, (a, b)
            if min_gap_mm > 0 and (a, b) not in zero_touch and d < min_gap_mm - 1e-6:
                prev = tight.get((a, b))
                if prev is None or d < prev["distance_mm"]:
                    tight[(a, b)] = {
                        "a": a,
                        "b": b,
                        "distance_mm": round(d, 6),
                        "required_mm": round(min_gap_mm, 6),
                        "deficit_mm": round(min_gap_mm - d, 6),
                        "at_values": [round(v, 5) for v in combo],
                    }
        if pose_hits:
            collisions.append({"values": [round(v, 5) for v in combo], "overlaps": pose_hits})
        if pose_min < global_min:
            global_min, worst_pose, worst_pair = pose_min, [round(v, 5) for v in combo], list(pose_pair) if pose_pair else None
        samples.append(
            {
                "values": [round(v, 5) for v in combo],
                "solved": True,
                "min_distance_mm": round(pose_min, 6) if isfinite(pose_min) else None,
                "has_collision": bool(pose_hits),
            }
        )
        if progress_cb is not None and (n_c % 4 == 0 or n_c == total):
            progress_cb(
                {
                    "phase": "dmu",
                    "stage": "coupled",
                    "fraction": round(n_c / total, 3),
                    "detail": f"组合工况检查 {n_c}/{total}",
                }
            )

    envelope_mesh = None
    if envelope and out_dir is not None and pose_snaps:
        moving = sorted({k for p in pose_snaps for k in keys if float(np.max(np.abs(p.get(k, eye4) - zero_poses.get(k, eye4)))) > 1e-6})
        if moving and _write_envelope_json(moving, metas, pose_snaps, out_dir / "env-coupled.json"):
            envelope_mesh = "env-coupled.json"

    return {
        "drivers": drivers,
        "labels": [joints[i].get("label") or f"#{i}" for i in drivers],
        "units": units,
        "limits": limits,
        "grid_steps": steps,
        "samples_count": total,
        "unsolved_count": unsolved,
        "has_collision": bool(collisions),
        "min_clearance_mm": round(global_min, 6) if isfinite(global_min) else None,
        "worst_pose": worst_pose,
        "min_clearance_pair": worst_pair,
        "collisions": collisions[:50],
        "tight_clearances": sorted(tight.values(), key=lambda r: r["distance_mm"]),
        "envelope_mesh": envelope_mesh,
        "samples": samples,
    }
