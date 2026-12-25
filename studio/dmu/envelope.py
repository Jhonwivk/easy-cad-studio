"""Three-tier Motion Envelope generator (L1 Display Mesh, L2 Conservative Engineering Mesh, L3 Valid CAD B-Rep Solid + STEP).

Every envelope tracks full upstream provenance (study_id, run_id, source_parts, safety_margin_mm, source_geometry_hash)
so upstream geometry edits automatically mark derived keep-out zones stale.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
from build123d import Box, Compound, Location, export_step
from OCP.Bnd import Bnd_Box
from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.GeomAbs import GeomAbs_Arc
from OCP.gp import gp_Pnt
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_SHELL, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

from studio.checks.swept_dmu import (
    _exact_brep_distance,
    _pose_raw_shape,
    _write_envelope_json,
    _write_mesh_json,
    build_coal_bvhs,
)
from studio.dmu.models import DmuEnvelopeMeta


def _shape_bounds_and_volume(raw_shape) -> tuple[list[list[float]], float, bool, bool]:
    box = Bnd_Box()
    BRepBndLib.Add_s(raw_shape, box, False)
    if box.IsVoid():
        return [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]], 0.0, False, False
    mn, mx = box.CornerMin(), box.CornerMax()
    bounds = [
        [round(float(mn.X()), 4), round(float(mn.Y()), 4), round(float(mn.Z()), 4)],
        [round(float(mx.X()), 4), round(float(mx.Y()), 4), round(float(mx.Z()), 4)],
    ]
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(raw_shape, props)
    vol = max(0.0, abs(float(props.Mass())))
    valid = bool(BRepCheck_Analyzer(raw_shape, False).IsValid()) and vol > 1e-6
    has_closed_shell = False
    exp_sol = TopExp_Explorer(raw_shape, TopAbs_SOLID)
    if exp_sol.More():
        exp_sh = TopExp_Explorer(raw_shape, TopAbs_SHELL)
        has_closed_shell = True
        while exp_sh.More():
            sh_cur = TopoDS.Shell(exp_sh.Current()) if hasattr(TopoDS, "Shell") else exp_sh.Current()
            if not sh_cur.Closed():
                has_closed_shell = False
                break
            exp_sh.Next()
    return bounds, round(vol, 4), valid, has_closed_shell


def _select_distinct_pose_indices(
    posed_frames: list[tuple[dict[str, Any], dict[str, np.ndarray]]],
    source_parts: list[str],
    max_poses: int,
) -> list[int]:
    """Select key & distinct poses (always including endpoints and collision/min-gap frames) for solid fusion."""
    solved_idxs = [i for i, (hdr, _) in enumerate(posed_frames) if hdr.get("solved", True)]
    if len(solved_idxs) <= max_poses:
        return solved_idxs
    must_keep = {solved_idxs[0], solved_idxs[-1]}
    # Always include frame with minimum distance or peak overlap
    min_d_idx = min(
        solved_idxs,
        key=lambda i: float(posed_frames[i][0].get("min_distance_mm") if posed_frames[i][0].get("min_distance_mm") is not None else 1e9),
    )
    must_keep.add(min_d_idx)

    # Greedy farthest-point sampling in SE(3) translation+rotation space across source_parts
    eye4 = np.eye(4, dtype=np.float64)
    sigs = []
    for idx in solved_idxs:
        poses = posed_frames[idx][1]
        vec = []
        for pk in source_parts:
            m = poses.get(pk, eye4)
            vec.extend((m[0, 3], m[1, 3], m[2, 3], m[0, 0] * 25.0, m[1, 1] * 25.0, m[2, 2] * 25.0))
        sigs.append(np.asarray(vec, dtype=np.float64))

    chosen = sorted(must_keep)
    chosen_pos = [solved_idxs.index(c) for c in chosen]
    while len(chosen_pos) < max_poses:
        best_p = -1
        best_min_dist = -1.0
        for p_i in range(len(solved_idxs)):
            if p_i in chosen_pos:
                continue
            d_near = min(float(np.linalg.norm(sigs[p_i] - sigs[cp])) for cp in chosen_pos)
            if d_near > best_min_dist:
                best_min_dist = d_near
                best_p = p_i
        if best_p < 0 or best_min_dist < 0.25:
            break
        chosen_pos.append(best_p)
    return sorted(solved_idxs[p] for p in chosen_pos)


def _dilate_solid_shape(raw_shape, margin_mm: float):
    """Apply outward safety offset `margin_mm` to a B-Rep solid, falling back to conservative AABB-padded solid if needed."""
    if margin_mm <= 1e-6:
        return raw_shape, True
    try:
        offsetter = BRepOffsetAPI_MakeOffsetShape()
        offsetter.PerformByJoin(raw_shape, float(margin_mm), 1e-3, join=GeomAbs_Arc)
        if offsetter.IsDone():
            cand = offsetter.Shape()
            if not cand.IsNull() and BRepCheck_Analyzer(cand, False).IsValid():
                return cand, False
    except Exception:
        pass
    # Conservative guaranteed-valid fallback: union of original solid with padded bounding box of each solid
    box = Bnd_Box()
    BRepBndLib.Add_s(raw_shape, box, False)
    mn, mx = box.CornerMin(), box.CornerMax()
    p1 = gp_Pnt(mn.X() - margin_mm, mn.Y() - margin_mm, mn.Z() - margin_mm)
    p2 = gp_Pnt(mx.X() + margin_mm, mx.Y() + margin_mm, mx.Z() + margin_mm)
    return BRepPrimAPI_MakeBox(p1, p2).Shape(), True


def generate_motion_envelope(
    *,
    run_id: str,
    study_id: str,
    case_id: str | None,
    level: str,
    source_parts: list[str],
    posed_frames: list[tuple[dict[str, Any], dict[str, np.ndarray]]],
    shapes: dict[str, Any],
    out_dir: Path,
    safety_margin_mm: float = 0.0,
    precision: str = "standard",
    driver_ranges: dict[str, list[float]] | None = None,
    source_version_id: str = "",
    source_geometry_hash: str = "",
    parts_meta: list[dict[str, Any]] | None = None,
) -> tuple[DmuEnvelopeMeta, list[dict[str, Any]]]:
    """Generate L1, L2, or L3 motion envelope, export meshes/STEP, and measure static neighbor clearances."""
    lvl = level.upper() if level.upper() in ("L1", "L2", "L3") else "L1"
    valid_parts = [k for k in source_parts if k in shapes]
    if not valid_parts:
        raise ValueError("未找到可生成包络的有效运动零件")
    out_dir.mkdir(parents=True, exist_ok=True)
    env_id = f"env_{lvl.lower()}_{uuid4().hex[:8]}"
    raw_shapes = {k: (shapes[k].wrapped if hasattr(shapes[k], "wrapped") else shapes[k]) for k in shapes}
    eye4 = np.eye(4, dtype=np.float64)
    pose_snaps = [poses for hdr, poses in posed_frames if hdr.get("solved", True)]
    if not pose_snaps:
        raise ValueError("当前工况没有成功闭合的姿态，无法生成运动包络")

    mesh_name = f"{env_id}.json"
    step_name: str | None = None
    bounds_mm: list[list[float]] | None = None
    vol_mm3: float | None = None
    is_closed = False
    valid_solid = False
    conservative = safety_margin_mm > 0.0 or lvl in ("L2", "L3")
    neighbor_clearances: list[dict[str, Any]] = []

    if lvl == "L1":
        coal_metas = build_coal_bvhs({k: raw_shapes[k] for k in valid_parts}, parts_meta=parts_meta)
        _write_envelope_json(valid_parts, coal_metas, pose_snaps, out_dir / mesh_name)
        doc = json.loads((out_dir / mesh_name).read_bytes())
        verts = np.asarray(doc.get("vertices") or [], dtype=np.float64).reshape((-1, 3))
        if verts.size:
            lo = (np.min(verts, axis=0) - safety_margin_mm).tolist()
            hi = (np.max(verts, axis=0) + safety_margin_mm).tolist()
            bounds_mm = [[round(x, 4) for x in lo], [round(x, 4) for x in hi]]
    elif lvl == "L2":
        # Conservative voxelized occupancy solid across all sampled poses + safety margin
        coal_metas = build_coal_bvhs({k: raw_shapes[k] for k in valid_parts}, parts_meta=parts_meta)
        all_pts_list = []
        for poses in pose_snaps:
            for pk in valid_parts:
                v = coal_metas[pk]["verts"]
                if v.size == 0:
                    continue
                m = poses.get(pk, eye4)
                all_pts_list.append((v @ m[:3, :3].T) + m[:3, 3])
        pts_cat = np.vstack(all_pts_list)
        pad = max(0.0, float(safety_margin_mm)) + 0.5
        lo_v = np.min(pts_cat, axis=0) - pad
        hi_v = np.max(pts_cat, axis=0) + pad
        span_v = np.maximum(1.0, hi_v - lo_v)
        # Voxel grid (24..36 divisions along longest axis) for fast closed conservative envelope volume & mesh
        max_span = float(np.max(span_v))
        pitch = max(2.0, max_span / 28.0)
        ijk = np.floor((pts_cat - lo_v) / pitch).astype(np.int32)
        occ = {tuple(row) for row in ijk.tolist()}
        # Dilate by safety_margin_mm in voxel steps if needed
        extra_cells = int(np.ceil(float(safety_margin_mm) / pitch)) if safety_margin_mm > 0 else 0
        if extra_cells > 0 and extra_cells <= 2:
            expanded = set(occ)
            for ix, iy, iz in occ:
                for dx in range(-extra_cells, extra_cells + 1):
                    for dy in range(-extra_cells, extra_cells + 1):
                        for dz in range(-extra_cells, extra_cells + 1):
                            expanded.add((ix + dx, iy + dy, iz + dz))
            occ = expanded
        vol_mm3 = round(len(occ) * (pitch**3), 3)
        bounds_mm = [[round(float(x), 4) for x in lo_v], [round(float(x), 4) for x in hi_v]]
        is_closed = True
        # Emit display mesh (either dilated voxel surface or multi-pose mesh)
        if len(occ) <= 450:
            boxes = [
                Box(pitch, pitch, pitch).moved(
                    Location((float(lo_v[0] + (ix + 0.5) * pitch), float(lo_v[1] + (iy + 0.5) * pitch), float(lo_v[2] + (iz + 0.5) * pitch)))
                )
                for ix, iy, iz in sorted(occ)
            ]
            cmp = Compound(children=boxes)
            _write_mesh_json(cmp.wrapped, out_dir / mesh_name, deflection=max(0.2, pitch * 0.1))
        else:
            _write_envelope_json(valid_parts, coal_metas, pose_snaps, out_dir / mesh_name)
    else:
        # L3 Valid CAD B-Rep Solid Envelope: fuse key posed B-Rep solids + safety offset + export STEP!
        max_fuse = 12 if precision == "exact" else (9 if precision == "standard" else 5)
        chosen_idxs = _select_distinct_pose_indices(posed_frames, valid_parts, max_poses=max_fuse)
        posed_solids = []
        for f_i in chosen_idxs:
            poses = posed_frames[f_i][1]
            for pk in valid_parts:
                posed_s = _pose_raw_shape(raw_shapes[pk], poses.get(pk, eye4))
                if safety_margin_mm > 1e-6:
                    posed_s, _ = _dilate_solid_shape(posed_s, float(safety_margin_mm))
                posed_solids.append(posed_s)

        fused = posed_solids[0]
        for nxt in posed_solids[1:]:
            try:
                op = BRepAlgoAPI_Fuse(fused, nxt)
                op.SetFuzzyValue(1e-3)
                op.Build()
                if op.IsDone() and not op.Shape().IsNull():
                    fused = op.Shape()
            except Exception:
                continue

        bounds_mm, vol_mm3, valid_solid, is_closed = _shape_bounds_and_volume(fused)
        _write_mesh_json(fused, out_dir / mesh_name, deflection=0.18)
        step_name = f"{env_id}.step"
        b123_cmp = Compound.cast(fused)
        b123_cmp.label = f"SafetyEnvelope_{'_'.join(valid_parts[:2])}"
        export_step(b123_cmp, str(out_dir / step_name))

        # Exact B-Rep clearance check between L3 solid envelope and non-source static parts
        non_src = [k for k in sorted(raw_shapes) if k not in set(valid_parts)]
        for nk in non_src[:40]:
            try:
                d_env, _ = _exact_brep_distance(fused, raw_shapes[nk])
                neighbor_clearances.append({"part": nk, "clearance_to_envelope_mm": round(float(d_env), 5)})
            except Exception:
                continue
        neighbor_clearances.sort(key=lambda item: item["clearance_to_envelope_mm"])

    meta = DmuEnvelopeMeta(
        id=env_id,
        run_id=run_id,
        study_id=study_id,
        case_id=case_id,
        level=lvl,  # type: ignore[arg-type]
        source_parts=valid_parts,
        driver_ranges=driver_ranges or {},
        precision=precision,  # type: ignore[arg-type]
        safety_margin_mm=float(safety_margin_mm),
        conservative=conservative,
        is_closed=is_closed,
        valid_solid=valid_solid,
        volume_mm3=vol_mm3,
        bounds_mm=bounds_mm,
        mesh_file=mesh_name,
        step_file=step_name,
        source_version_id=source_version_id,
        source_geometry_hash=source_geometry_hash,
        created_at=round(time.time(), 3),
    )
    return meta, neighbor_clearances
