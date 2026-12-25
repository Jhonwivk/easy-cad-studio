"""Static review of the final revision inside the CAD worker.
Inputs: indexed world-space B-reps and optional dimensional targets in mm.
Outputs: coverage, positive volumes, failed pairs and targeted measurements.
Non-goals: decide whether a press fit was intended or validate moving assemblies.
"""

import json
import time
from itertools import combinations
from math import isfinite
from pathlib import Path

import numpy as np
from build123d import Compound
from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape, BRepExtrema_ShapeProximity
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.collections import List_TopoDS_Shape
from OCP.GeomAbs import GeomAbs_Cylinder
from OCP.gp import gp_Pnt
from OCP.TopAbs import TopAbs_IN
from OCP.TopoDS import TopoDS_Compound

from studio.assembly.relations import drive as solve_drive
from studio.geometry.measure import axis_distance_vectors, minimum_distance_shapes, resolve, transform_shape
from studio.geometry.mesh import classify_change, mesh, part_fingerprint, save

VOLUME_EPS = 1e-6  # mm³ numerical noise only
_PROX_DEFL = 0.02  # mm tight tessellation chordal tolerance for BVH broadphase
_PROX_TOL = 0.05  # mm (> 2 * _PROX_DEFL) guarantees zero false negatives on curved surfaces


def _aabb_tuple(shape_wrapped) -> tuple[Bnd_Box, tuple[float, float, float, float, float, float]]:
    box = Bnd_Box()
    BRepBndLib.Add_s(shape_wrapped, box, False)
    cmin, cmax = box.CornerMin(), box.CornerMax()
    return box, (cmin.X(), cmin.Y(), cmin.Z(), cmax.X(), cmax.Y(), cmax.Z())


def _aabb_inside(inner: tuple[float, ...], outer: tuple[float, ...], eps: float = 1e-3) -> bool:
    return (
        inner[0] >= outer[0] - eps
        and inner[3] <= outer[3] + eps
        and inner[1] >= outer[1] - eps
        and inner[4] <= outer[4] + eps
        and inner[2] >= outer[2] - eps
        and inner[5] <= outer[5] + eps
    )


def _prepare_clash_meta(shape: Compound) -> dict:
    """Triangulate once and extract per-solid AABBs + sample points for fast exact clash pruning."""
    BRepMesh_IncrementalMesh(shape.wrapped, _PROX_DEFL, False, 0.25, True)
    box, _ = _aabb_tuple(shape.wrapped)
    solids_meta = []
    for solid in shape.solids():
        _, sbounds = _aabb_tuple(solid.wrapped)
        vert = next(iter(solid.vertices()), None)
        pt = gp_Pnt(*tuple(vert.center())) if vert is not None else gp_Pnt(*tuple(solid.center()))
        solids_meta.append((solid.wrapped, sbounds, pt))
    return {"box": box, "solids": solids_meta}


def _solids_contained(meta_a: dict, meta_b: dict) -> bool:
    """Check strict solid-in-solid containment; pruned in O(1) via per-solid AABB inclusion."""
    for _, bounds_a, pt_a in meta_a["solids"]:
        for solid_b, bounds_b, _ in meta_b["solids"]:
            if _aabb_inside(bounds_a, bounds_b):
                if BRepClass3d_SolidClassifier(solid_b, pt_a, 1e-4).State() == TopAbs_IN:
                    return True
    for _, bounds_b, pt_b in meta_b["solids"]:
        for solid_a, bounds_a, _ in meta_a["solids"]:
            if _aabb_inside(bounds_b, bounds_a):
                if BRepClass3d_SolidClassifier(solid_a, pt_b, 1e-4).State() == TopAbs_IN:
                    return True
    return False


def _subcompound_from_proximity(prox: BRepExtrema_ShapeProximity, which: int) -> TopoDS_Compound:
    builder = BRep_Builder()
    comp = TopoDS_Compound()
    builder.MakeCompound(comp)
    omap = prox.OverlapSubShapes1() if which == 1 else prox.OverlapSubShapes2()
    total = prox.ElementSet1().Size() if which == 1 else prox.ElementSet2().Size()
    for idx in range(total):
        if omap.IsBound(idx):
            builder.Add(comp, prox.GetSubShape1(idx) if which == 1 else prox.GetSubShape2(idx))
    return comp


def _proven_clear(shape_a: Compound, shape_b: Compound, meta_a: dict, meta_b: dict) -> bool:
    """Exact conservative broadphase: returns True ONLY when mathematically proven non-overlapping."""
    try:
        prox = BRepExtrema_ShapeProximity(_PROX_TOL)
        if not (prox.LoadShape1(shape_a.wrapped) and prox.LoadShape2(shape_b.wrapped)):
            return False
        if prox.ElementSet1().Size() == 0 or prox.ElementSet2().Size() == 0:
            # Re-tessellate if an earlier OCCT boolean cleared cached face triangulations
            BRepMesh_IncrementalMesh(shape_a.wrapped, _PROX_DEFL, False, 0.25, True)
            BRepMesh_IncrementalMesh(shape_b.wrapped, _PROX_DEFL, False, 0.25, True)
            prox = BRepExtrema_ShapeProximity(_PROX_TOL)
            if not (prox.LoadShape1(shape_a.wrapped) and prox.LoadShape2(shape_b.wrapped)):
                return False
            if prox.ElementSet1().Size() == 0 or prox.ElementSet2().Size() == 0:
                return False
        prox.Perform()
        n1 = prox.OverlapSubShapes1().Size()
        n2 = prox.OverlapSubShapes2().Size()
        if n1 == 0 or n2 == 0:
            return not _solids_contained(meta_a, meta_b)
        # If zero-tolerance triangles already touch/cross, skip sub-face distance and go straight to boolean.
        prox0 = BRepExtrema_ShapeProximity(0.0)
        if prox0.LoadShape1(shape_a.wrapped) and prox0.LoadShape2(shape_b.wrapped):
            prox0.Perform()
            if prox0.OverlapSubShapes1().Size() > 0 and prox0.OverlapSubShapes2().Size() > 0:
                return False
        if n1 * n2 <= 400:
            c1 = _subcompound_from_proximity(prox, 1)
            c2 = _subcompound_from_proximity(prox, 2)
            ex = BRepExtrema_DistShapeShape(c1, c2)
            if ex.IsDone() and ex.NbSolution() >= 1 and ex.Value() > 1e-4:
                return not _solids_contained(meta_a, meta_b)
    except Exception:
        return False
    return False


def inspect_pair(shapes, a, b, index, measure=False, *, write_mesh=True, clash_meta=None):
    one, two = shapes[a], shapes[b]
    result = dict(a=a, b=b)
    if clash_meta is not None and a in clash_meta and b in clash_meta:
        if _proven_clear(one, two, clash_meta[a], clash_meta[b]):
            result.update(overlap=0.0, state="clear")
            if measure:
                try:
                    res = minimum_distance_shapes(one.wrapped, two.wrapped)
                    distance = res["distance"]
                    if not isfinite(distance):
                        raise ValueError("无法取得距离")
                    result.update(distance=distance, points=res["points"])
                    if distance <= 1e-5:
                        result["state"] = "touch"
                except Exception as exc:
                    result["distance_error"] = str(exc)[:160]
            return result
    try:
        op = BRepAlgoAPI_Common()
        op.SetNonDestructive(True)
        op.SetRunParallel(True)
        # Keep the native intersection result available for viewport highlighting.
        args, tools = List_TopoDS_Shape(), List_TopoDS_Shape()
        args.Append(one.wrapped)
        tools.Append(two.wrapped)
        op.SetArguments(args)
        op.SetTools(tools)
        op.Build()
        if clash_meta is not None:
            # BRepAlgoAPI_Common can clear cached face triangulations even in non-destructive mode
            BRepMesh_IncrementalMesh(one.wrapped, _PROX_DEFL, False, 0.25, True)
            BRepMesh_IncrementalMesh(two.wrapped, _PROX_DEFL, False, 0.25, True)
        if not op.IsDone() or op.Shape().IsNull():
            raise ValueError("实体求交未完成")
        common = Compound.cast(op.Shape())
        solids = common.solids()
        if any(not s.is_valid for s in solids):
            raise ValueError("交集几何无效")
        volume = sum(abs(s.volume) for s in solids)
        if not isfinite(volume):
            raise ValueError("交集体积不可用")
        result.update(overlap=volume, state="clear")
    except Exception as exc:
        return dict(result, state="unknown", error=str(exc)[:160])
    if volume > VOLUME_EPS:
        box = common.bounding_box()
        pen = [
            round(float(box.max.X - box.min.X), 4),
            round(float(box.max.Y - box.min.Y), 4),
            round(float(box.max.Z - box.min.Z), 4),
        ]
        # Minimum-penetration separation vector (moving b by +separation_mm clears overlap)
        ba = one.bounding_box()
        bb = two.bounding_box()
        ca = [0.5 * (ba.min.X + ba.max.X), 0.5 * (ba.min.Y + ba.max.Y), 0.5 * (ba.min.Z + ba.max.Z)]
        cb = [0.5 * (bb.min.X + bb.max.X), 0.5 * (bb.min.Y + bb.max.Y), 0.5 * (bb.min.Z + bb.max.Z)]
        min_axis = int(np.argmin(pen))
        sign = 1.0 if cb[min_axis] >= ca[min_axis] else -1.0
        sep = [0.0, 0.0, 0.0]
        sep[min_axis] = round(sign * pen[min_axis], 4)
        result.update(
            state="overlap",
            distance=0,
            bounds=[list(box.min), list(box.max)],
            penetration_mm=pen,
            separation_mm=sep,
        )
        if write_mesh:
            try:
                filename = f"x-{index}.json"
                mesh(common, filename)
                result["mesh"] = filename
            except Exception:
                result["display_error"] = "重叠区域网格不可用"
    elif measure:
        try:
            res = minimum_distance_shapes(one.wrapped, two.wrapped)
            distance = res["distance"]
            if not isfinite(distance):
                raise ValueError("无法取得距离")
            result.update(distance=distance, points=res["points"])
            if distance <= 1e-5:
                result["state"] = "touch"
        except Exception as exc:
            result["distance_error"] = str(exc)[:160]
    return result


def _cylinders(shape) -> list[dict]:
    found = []
    for face in shape.faces():
        adaptor = BRepAdaptor_Surface(face.wrapped)
        if adaptor.GetType() != GeomAbs_Cylinder:
            continue
        cyl = adaptor.Cylinder()
        axis = np.asarray(cyl.Axis().Direction().Coord(), dtype=np.float64)
        norm = float(np.linalg.norm(axis))
        if norm < 1e-12:
            continue
        axis = axis / norm
        origin = np.asarray(cyl.Location().Coord(), dtype=np.float64)
        center = np.asarray(tuple(face.center()), dtype=np.float64)
        found.append({"diameter": 2.0 * cyl.Radius(), "origin": origin, "axis": axis, "center": center})
    return found


def _pick_cylinder(cyls: list[dict], *, near=None, axis=None, target_mm: float | None = None) -> dict | None:
    pool = cyls
    if axis is not None:
        ref = np.asarray(axis, dtype=np.float64)
        n = float(np.linalg.norm(ref))
        if n > 1e-12:
            ref = ref / n
            pool = [c for c in pool if abs(float(np.dot(c["axis"], ref))) > 0.985]
    if not pool:
        return None
    if near is not None:
        pt = np.asarray(near, dtype=np.float64)
        return min(pool, key=lambda c: float(np.linalg.norm(c["center"] - pt)))
    if target_mm is not None:
        return min(pool, key=lambda c: abs(c["diameter"] - target_mm))
    return pool[0]


def evaluate_targets(
    shapes: dict,
    target_rows: list[dict],
    *,
    measured: dict | None = None,
    baseline_fingerprints: dict[str, dict] | None = None,
) -> list[dict]:
    """Evaluate declarative engineering CHECKS targets against actual OCCT shapes."""
    measured = measured or {}
    baseline_fingerprints = baseline_fingerprints or {}
    cyl_cache: dict[str, list[dict]] = {}
    out = []
    for raw in target_rows:
        row = dict(raw)
        kind = row.get("kind") or ("span" if "axis" in row else "min_gap")
        members = row["keys"]
        if kind == "min_gap":
            value = measured.get(tuple(sorted(members)), {}).get("distance")
            if value is not None:
                row["actual"] = value
                row["met"] = value >= row["mm"] - 1e-6
        elif kind == "span":
            if members[0] in shapes:
                value = list(shapes[members[0]].bounding_box().size)["XYZ".index(row["axis"])]
                row["actual"] = value
                row["met"] = abs(value - row["mm"]) <= row.get("tolerance", 0) + 1e-6
        elif kind == "bore":
            key = members[0]
            if key in shapes:
                if key not in cyl_cache:
                    cyl_cache[key] = _cylinders(shapes[key])
                cyl = _pick_cylinder(
                    cyl_cache[key],
                    near=row.get("near"),
                    axis=row.get("axis"),
                    target_mm=row["mm"],
                )
                if cyl is not None:
                    row["actual"] = round(cyl["diameter"], 6)
                    row["met"] = abs(cyl["diameter"] - row["mm"]) <= row.get("tolerance", 0) + 1e-6
        elif kind == "axis_distance":
            k1, k2 = members
            if k1 in shapes and k2 in shapes:
                for k in (k1, k2):
                    if k not in cyl_cache:
                        cyl_cache[k] = _cylinders(shapes[k])
                c1 = _pick_cylinder(cyl_cache[k1], near=row.get("near_a"))
                c2 = _pick_cylinder(cyl_cache[k2], near=row.get("near_b"))
                if c1 is not None and c2 is not None:
                    dist, angle, _ = axis_distance_vectors(c1["origin"], c1["axis"], c2["origin"], c2["axis"])
                    row["actual"] = round(dist, 6)
                    row["angle_deg"] = round(angle, 4)
                    row["met"] = abs(dist - row["mm"]) <= row.get("tolerance", 0) + 1e-6 and angle <= 0.5
        elif kind == "frozen":
            key = members[0]
            base_fp = baseline_fingerprints.get(key)
            if key not in shapes:
                row["actual"] = "missing"
                row["met"] = False
            elif base_fp is not None:
                state = classify_change(base_fp, part_fingerprint(shapes[key]))
                row["actual"] = state
                row["met"] = state == "unchanged"
        # hardpoints_frozen rows arrive pre-evaluated from host-side report comparison
        out.append(row)
    return out


def _transform_shape(shape, flat_matrix: list[float]):
    moved, did_move = transform_shape(shape.wrapped, flat_matrix)
    if not did_move:
        return shape, False
    return Compound.cast(moved), True


def _allow_pair_set(raw_allow: list | None) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for pair in raw_allow or []:
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            a, b = str(pair[0]), str(pair[1])
            if a and b and a != b:
                out.add(tuple(sorted((a, b))))
    return out


def _expected_overlap_reason(
    a: str,
    b: str,
    part_roles: dict[str, str],
    allow_pairs: set[tuple[str, str]],
) -> str | None:
    if part_roles.get(a) == "flexible" or part_roles.get(b) == "flexible":
        return "flexible"
    if tuple(sorted((a, b))) in allow_pairs:
        return "allowed"
    return None


def _box_gap_lower_bound(ba: tuple[float, ...], bb: tuple[float, ...]) -> float:
    dx = max(0.0, ba[0] - bb[3], bb[0] - ba[3])
    dy = max(0.0, ba[1] - bb[4], bb[1] - ba[4])
    dz = max(0.0, ba[2] - bb[5], bb[2] - ba[5])
    return float(np.sqrt(dx * dx + dy * dy + dz * dz))


def _static_tight_clearances(
    shapes: dict[str, Compound],
    aabb_bounds: dict[str, tuple[float, ...]],
    min_gap_mm: float,
    contact_edges: set[tuple[str, str]],
) -> list[dict]:
    """Pairs that do not touch but sit closer than the requested minimum safe gap."""
    if min_gap_mm <= 0:
        return []
    rows: list[dict] = []
    for a, b in combinations(sorted(shapes), 2):
        if tuple(sorted((a, b))) in contact_edges:
            continue
        if _box_gap_lower_bound(aabb_bounds[a], aabb_bounds[b]) >= min_gap_mm:
            continue
        try:
            res = minimum_distance_shapes(shapes[a].wrapped, shapes[b].wrapped)
            d = float(res["distance"])
        except Exception:
            continue
        if isfinite(d) and 1e-4 < d < min_gap_mm - 1e-6:
            rows.append(
                {
                    "a": a,
                    "b": b,
                    "distance_mm": round(d, 6),
                    "required_mm": round(min_gap_mm, 6),
                    "deficit_mm": round(min_gap_mm - d, 6),
                    "points_mm": [[round(float(x), 6) for x in pt] for pt in res.get("points") or []],
                }
            )
    rows.sort(key=lambda r: r["distance_mm"])
    return rows


def _check_floating_parts(
    shapes: dict[str, Compound],
    aabb_bounds: dict[str, tuple[float, ...]],
    assembly: dict | None,
    contact_edges: set[tuple[str, str]],
    *,
    contact_tol_mm: float = 0.5,
) -> list[dict]:
    """L2 spatial connectivity audit: detect isolated or ungrounded floating parts."""
    keys = sorted(shapes)
    if len(keys) <= 1:
        return []
    adj: dict[str, set[str]] = {k: set() for k in keys}
    for a, b in contact_edges:
        if a in adj and b in adj:
            adj[a].add(b)
            adj[b].add(a)
    if isinstance(assembly, dict):
        for j in assembly.get("joints") or []:
            a, b = j.get("a"), j.get("b")
            if a in adj and b in adj:
                adj[a].add(b)
                adj[b].add(a)
        for c in assembly.get("constraints") or []:
            a, b = c.get("a"), c.get("b")
            if a in adj and b in adj:
                adj[a].add(b)
                adj[b].add(a)
    # Also check near-touching pairs (AABB gap <= contact_tol_mm) not yet linked
    for a, b in combinations(keys, 2):
        if b in adj[a]:
            continue
        if _box_gap_lower_bound(aabb_bounds[a], aabb_bounds[b]) > contact_tol_mm + 0.05:
            continue
        try:
            d = float(minimum_distance_shapes(shapes[a].wrapped, shapes[b].wrapped)["distance"])
            if isfinite(d) and d <= contact_tol_mm:
                adj[a].add(b)
                adj[b].add(a)
        except Exception:
            continue

    grounded = [
        k for k in ((assembly or {}).get("grounded") or []) if isinstance(k, str) and k in adj
    ]
    flagged: list[tuple[str, str]] = []
    if grounded:
        visited = set(grounded)
        queue = list(grounded)
        while queue:
            cur = queue.pop(0)
            for nb in adj[cur]:
                if nb not in visited:
                    visited.add(nb)
                    queue.append(nb)
        for k in keys:
            if k not in visited:
                reason = "isolated" if not adj[k] else "ungrounded_component"
                flagged.append((k, reason))
    else:
        for k in keys:
            if not adj[k]:
                flagged.append((k, "isolated"))

    results: list[dict] = []
    for k, reason in flagged:
        # Find nearest other part by AABB lower bound first, then exact OCCT distance
        others = sorted(
            (o for o in keys if o != k),
            key=lambda o: _box_gap_lower_bound(aabb_bounds[k], aabb_bounds[o]),
        )
        nearest_key = None
        nearest_dist = float("inf")
        for o in others[:8]:
            lb = _box_gap_lower_bound(aabb_bounds[k], aabb_bounds[o])
            if lb >= nearest_dist:
                break
            try:
                d = float(minimum_distance_shapes(shapes[k].wrapped, shapes[o].wrapped)["distance"])
                if isfinite(d) and d < nearest_dist:
                    nearest_dist = d
                    nearest_key = o
            except Exception:
                continue
        results.append(
            {
                "key": k,
                "reason": reason,
                "nearest_part": nearest_key,
                "nearest_distance_mm": round(nearest_dist, 4) if isfinite(nearest_dist) else None,
            }
        )
    return results


def _json_safe(val):
    """Convert Shape / numpy / non-finite / arbitrary Python objects into safe JSON-serializable data."""
    if val is None or isinstance(val, (bool, int, str)):
        return val
    if isinstance(val, float):
        return val if isfinite(val) else None
    if isinstance(val, np.generic):
        py = val.item()
        return py if (not isinstance(py, float) or isfinite(py)) else None
    if isinstance(val, np.ndarray):
        return _json_safe(val.tolist())
    if isinstance(val, dict):
        return {str(k): _json_safe(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [_json_safe(v) for v in val]
    if hasattr(val, "wrapped") and hasattr(val, "bounding_box"):
        try:
            bb = val.bounding_box()
            solids = val.solids() if hasattr(val, "solids") else []
            faces = val.faces() if hasattr(val, "faces") else []
            return {
                "type": type(val).__name__,
                "is_valid": bool(val.is_valid) if hasattr(val, "is_valid") else None,
                "solids": len(solids),
                "faces": len(faces),
                "volume_mm3": round(sum(abs(float(s.volume)) for s in solids), 5) if solids else 0.0,
                "bounds_mm": [
                    [round(float(bb.min.X), 5), round(float(bb.min.Y), 5), round(float(bb.min.Z), 5)],
                    [round(float(bb.max.X), 5), round(float(bb.max.Y), 5), round(float(bb.max.Z), 5)],
                ],
            }
        except Exception:
            return repr(val)[:300]
    return repr(val)[:300]


def _check_mate_closure(
    shapes: dict[str, Compound],
    assembly: dict | None,
    mate_specs: list[dict] | None,
    *,
    gap_tol_mm: float = 0.5,
) -> list[dict]:
    """L3 mate closure audit: verify declared mates & joints actually touch/align in B-Rep."""
    records: list[dict] = []
    seen_links: set[tuple[str, str, str, str]] = set()

    def _eval_link(
        a: str,
        b: str,
        kind: str,
        label: str,
        pos_err: float = 0.0,
        ang_err: float = 0.0,
        offset_mm: float = 0.0,
    ) -> dict:
        brep_gap: float | None = None
        if a in shapes and b in shapes:
            try:
                d = float(minimum_distance_shapes(shapes[a].wrapped, shapes[b].wrapped)["distance"])
                brep_gap = round(d, 4) if isfinite(d) else None
            except Exception:
                brep_gap = None
        issues: list[str] = []
        if pos_err > 0.05:
            issues.append(f"基准点错位 {pos_err:.3f} mm")
        if ang_err > 0.2:
            issues.append(f"轴向偏角 {ang_err:.2f}°")
        if brep_gap is None:
            issues.append("缺少有效实体无法核验贴合")
        elif brep_gap > abs(offset_mm) + gap_tol_mm:
            issues.append(f"声称配合的两零件实际相距 {brep_gap:.2f} mm")
        return {
            "a": a,
            "b": b,
            "kind": kind,
            "label": label,
            "pos_error_mm": round(pos_err, 5),
            "angle_error_deg": round(ang_err, 4),
            "offset_mm": round(offset_mm, 4),
            "brep_gap_mm": brep_gap,
            "closed": len(issues) == 0,
            "issue": "；".join(issues) if issues else None,
        }

    for ms in mate_specs or []:
        a, b = str(ms.get("a") or ""), str(ms.get("b") or "")
        if not a or not b:
            continue
        kind = str(ms.get("kind") or "rigid")
        label = str(ms.get("label") or f"{a}-{b}")
        pair_k = tuple(sorted((a, b)))
        seen_links.add((pair_k[0], pair_k[1], kind, label))
        records.append(
            _eval_link(
                a,
                b,
                kind,
                label,
                pos_err=float(ms.get("pos_error_mm") or 0.0),
                ang_err=float(ms.get("angle_error_deg") or 0.0),
                offset_mm=float(ms.get("offset_mm") or 0.0),
            )
        )

    for j in (assembly or {}).get("joints") or []:
        a, b = str(j.get("a") or ""), str(j.get("b") or "")
        kind = str(j.get("kind") or "rigid")
        label = str(j.get("label") or f"{a}-{b}")
        pair_k = tuple(sorted((a, b)))
        sig = (pair_k[0], pair_k[1], kind, label)
        if not a or not b or sig in seen_links:
            continue
        seen_links.add(sig)
        records.append(_eval_link(a, b, kind, label))
    return records


def sweep_interference(
    shapes: dict,
    assembly: dict,
    joint_index: int,
    *,
    steps: int = 5,
    clearance_pairs: list[tuple[str, str]] | None = None,
    part_roles: dict[str, str] | None = None,
    allow_interference: list | None = None,
) -> dict:
    """Sample rigid poses along a 1-DOF joint's limits and detect swept collisions and optional clearances."""
    if not assembly or assembly.get("issues"):
        raise ValueError("缺少有效装配关系或存在冲突，无法执行行程干涉抽检")
    joints = assembly.get("joints") or []
    if not 0 <= joint_index < len(joints):
        raise ValueError("运动副序号不存在")
    joint = joints[joint_index]
    limits = joint.get("limits")
    if not limits or len(limits) != 2:
        raise ValueError("该运动副未声明 limits 行程范围，无法自动采样")
    lo, hi = float(limits[0]), float(limits[1])
    count = max(2, min(int(steps), 721))
    values = sorted({round(v, 5) for v in np.linspace(lo, hi, count).tolist()} | ({0.0} if lo <= 0 <= hi else set()))

    tracked_pairs: list[tuple[str, str]] = []
    if clearance_pairs:
        for pair in clearance_pairs:
            a, b = str(pair[0]), str(pair[1])
            if a == b:
                raise ValueError(f"间隙测量不能选择同一零件: {a}")
            tracked_pairs.append((a, b))

    keys = sorted(shapes)
    roles_map = part_roles or {}
    allow_pairs = _allow_pair_set(allow_interference)
    unit = "deg" if joint.get("kind") == "revolute" else "mm"
    samples = []
    any_collision = False
    total_unknown = 0
    min_by_pair: dict[tuple[str, str], dict] = {}
    base_meta = {k: _prepare_clash_meta(shapes[k]) for k in keys}
    for val in values:
        poses = solve_drive(assembly, joint_index, val)
        posed_shapes = {}
        posed_meta = {}
        moved_keys = set()
        for k in keys:
            if k in poses:
                shp, did_move = _transform_shape(shapes[k], poses[k])
                if did_move:
                    moved_keys.add(k)
                    posed_shapes[k] = shp
                    posed_meta[k] = _prepare_clash_meta(shp)
                else:
                    posed_shapes[k] = shapes[k]
                    posed_meta[k] = base_meta[k]
            else:
                posed_shapes[k] = shapes[k]
                posed_meta[k] = base_meta[k]

        overlaps = []
        unknown_pairs = []
        overlap_set: set[tuple[str, str]] = set()
        for a, b in combinations(keys, 2):
            if val != 0.0 and a not in moved_keys and b not in moved_keys:
                continue
            if posed_meta[a]["box"].IsOut(posed_meta[b]["box"]):
                continue
            pair = inspect_pair(
                posed_shapes, a, b, len(overlaps), measure=False, write_mesh=False, clash_meta=posed_meta
            )
            if pair.get("state") == "overlap":
                if _expected_overlap_reason(a, b, roles_map, allow_pairs) is not None:
                    continue
                overlap_set.add(tuple(sorted((a, b))))
                overlaps.append(
                    {
                        "a": a,
                        "b": b,
                        "overlap_mm3": round(pair["overlap"], 6),
                        "bounds_mm": pair.get("bounds"),
                        "penetration_mm": pair.get("penetration_mm"),
                        "separation_mm": pair.get("separation_mm"),
                    }
                )
            elif pair.get("state") == "unknown":
                unknown_pairs.append({"a": a, "b": b, "error": pair.get("error", "未核实")})
        if overlaps:
            any_collision = True
        total_unknown += len(unknown_pairs)

        sample: dict = {
            "value": val,
            "overlap_count": len(overlaps),
            "overlaps": overlaps,
            "unknown_count": len(unknown_pairs),
            "unknown_pairs": unknown_pairs,
        }
        if tracked_pairs:
            clearances = []
            for a, b in tracked_pairs:
                if a not in posed_shapes or b not in posed_shapes:
                    clearances.append({"a": a, "b": b, "state": "unknown", "error": "缺少有效实体"})
                    continue
                norm_key = tuple(sorted((a, b)))
                if norm_key in overlap_set:
                    entry = {"a": a, "b": b, "state": "overlap", "distance_mm": 0.0}
                else:
                    try:
                        res = minimum_distance_shapes(posed_shapes[a].wrapped, posed_shapes[b].wrapped)
                        dist = float(res["distance"])
                        if not isfinite(dist):
                            raise ValueError("无法取得距离")
                        entry = {
                            "a": a,
                            "b": b,
                            "state": "touch" if dist <= 1e-5 else "clear",
                            "distance_mm": round(dist, 6),
                            "points_mm": [[round(float(x), 6) for x in pt] for pt in res["points"]],
                        }
                    except Exception as exc:
                        entry = {"a": a, "b": b, "state": "unknown", "error": str(exc)[:160]}
                clearances.append(entry)
                if entry.get("state") == "unknown":
                    total_unknown += 1
                if "distance_mm" in entry:
                    prev = min_by_pair.get((a, b))
                    if prev is None or entry["distance_mm"] < prev["min_distance_mm"]:
                        min_by_pair[(a, b)] = {
                            "a": a,
                            "b": b,
                            "min_distance_mm": entry["distance_mm"],
                            "at_value": val,
                            "unit": unit,
                            "state": entry["state"],
                        }
            sample["clearances"] = clearances
        samples.append(sample)

    out: dict = {
        "joint": joint_index,
        "kind": joint.get("kind"),
        "label": joint.get("label"),
        "limits": [lo, hi],
        "unit": unit,
        "status": "partial" if total_unknown else "done",
        "unknown": total_unknown,
        "samples": samples,
        "has_collision": any_collision,
    }
    if tracked_pairs:
        out["clearance_summary"] = [
            min_by_pair.get(pair, {"a": pair[0], "b": pair[1], "state": "unknown"}) for pair in tracked_pairs
        ]
    return out


def _select_default_dmu_drivers(assembly: dict) -> list[int]:
    """Select independent 1-DOF driver joints per coupled kinematic component when no explicit joint is given.

    Avoids running N redundant full sweeps across every follower joint of a 1-DOF closed-loop or coupled chain.
    """
    from studio.assembly.solver import KinematicChainModel, _coupling_joint_indices

    joints = list(assembly.get("joints") or [])
    couplings = list(assembly.get("couplings") or [])
    movable = [i for i, j in enumerate(joints) if j.get("kind") in ("revolute", "slider")]
    if len(movable) <= 1:
        return movable

    grounded = set(assembly.get("grounded") or [])
    # Propagate rigid links from grounded bodies to identify the full grounded frame cluster
    ground_cluster = set(grounded)
    changed = True
    while changed:
        changed = False
        for j in joints:
            if j.get("kind") == "rigid":
                a, b = j.get("a"), j.get("b")
                if a in ground_cluster and b not in ground_cluster:
                    ground_cluster.add(b)
                    changed = True
                elif b in ground_cluster and a not in ground_cluster:
                    ground_cluster.add(a)
                    changed = True

    # Partition movable joints into coupled mechanism components (connecting through non-ground parts & couplings)
    uf: dict[int, int] = {i: i for i in movable}

    def _find(x: int) -> int:
        while uf[x] != x:
            uf[x] = uf[uf[x]]
            x = uf[x]
        return x

    def _union(x: int, y: int) -> None:
        rx, ry = _find(x), _find(y)
        if rx != ry:
            uf[ry] = rx

    part_to_joints: dict[str, list[int]] = {}
    for i in movable:
        for pt in (joints[i].get("a"), joints[i].get("b")):
            if pt and pt not in ground_cluster:
                part_to_joints.setdefault(pt, []).append(i)
    # Also bridge moving parts joined by rigid/ball/cylindrical/planar joints
    moving_uf: dict[str, str] = {}

    def _mfind(p: str) -> str:
        moving_uf.setdefault(p, p)
        while moving_uf[p] != p:
            moving_uf[p] = moving_uf[moving_uf[p]]
            p = moving_uf[p]
        return p

    for j in joints:
        a, b = j.get("a"), j.get("b")
        if a and b and a not in ground_cluster and b not in ground_cluster:
            ra, rb = _mfind(a), _mfind(b)
            if ra != rb:
                moving_uf[rb] = ra

    comp_part_joints: dict[str, list[int]] = {}
    for pt, j_list in part_to_joints.items():
        comp_part_joints.setdefault(_mfind(pt), []).extend(j_list)
    for j_list in comp_part_joints.values():
        for other in j_list[1:]:
            _union(j_list[0], other)

    coupling_masters: set[int] = set()
    coupling_followers: set[int] = set()
    for c in couplings:
        c_idxs = [idx for idx in _coupling_joint_indices(c, len(joints)) if idx in uf]
        for other in c_idxs[1:]:
            _union(c_idxs[0], other)
        if c.get("joint_a") is not None:
            coupling_masters.add(int(c["joint_a"]))
        if c.get("joint_b") is not None:
            coupling_followers.add(int(c["joint_b"]))
        if c.get("joint_sun") is not None:
            coupling_masters.add(int(c["joint_sun"]))

    groups: dict[int, list[int]] = {}
    for i in movable:
        groups.setdefault(_find(i), []).append(i)

    selected: list[int] = []
    for comp_joints in groups.values():
        comp_joints = sorted(comp_joints)
        if len(comp_joints) == 1:
            selected.append(comp_joints[0])
            continue
        # Rank candidates: coupling master first, then grounded joints, then joints with limits
        ranked = sorted(
            comp_joints,
            key=lambda idx: (
                0 if (idx in coupling_masters and idx not in coupling_followers) else (1 if idx in coupling_masters else 2),
                0 if (joints[idx].get("a") in ground_cluster or joints[idx].get("b") in ground_cluster) else 1,
                0 if joints[idx].get("limits") is not None else 1,
                idx,
            ),
        )
        # Estimate component mobility using the first candidate's connected kinematic model
        try:
            sub_model = KinematicChainModel(assembly, driver_index=ranked[0])
            comp_dof = max(1, int(sub_model.diagnose().get("dof", 1)))
        except Exception:
            comp_dof = 1
        if comp_dof >= len(ranked):
            selected.extend(comp_joints)
        else:
            selected.extend(ranked[:comp_dof])
    return sorted(dict.fromkeys(selected))


def run_inspection():
    spec = json.loads(Path("../inspect.json").read_bytes())
    keys = spec["keys"]
    shapes, boxes, invalid = {}, {}, []
    for i, key in enumerate(keys):
        try:
            (raw,) = resolve([(Path(f"../{i}.brep"), "part", 0)])
            shape = Compound.cast(raw)
            if not shape.solids() or not shape.is_valid:
                raise ValueError("无有效实体")
            box = Bnd_Box()
            BRepBndLib.Add_s(raw, box, False)
            shapes[key], boxes[key] = shape, box
        except Exception:
            invalid.append(key)
    if probe_spec := spec.get("probe"):
        import contextlib
        import io

        import build123d
        import scipy

        from studio.assembly.connectors import AssemblyBuilder, Connector, PartDef, define_part

        ns: dict = {
            "__name__": "__easycad_probe__",
            "build123d": build123d,
            "np": np,
            "scipy": scipy,
            "Connector": Connector,
            "PartDef": PartDef,
            "AssemblyBuilder": AssemblyBuilder,
            "define_part": define_part,
        }
        buf = io.StringIO()
        if skel_src := probe_spec.get("skeleton"):
            exec(compile(str(skel_src), "skeleton.py", "exec"), ns)
        code_obj = compile(str(probe_spec.get("source") or ""), str(probe_spec.get("name") or "probe.py"), "exec")
        with contextlib.redirect_stdout(buf):
            exec(code_obj, ns)
        res_val = _json_safe(ns.get("RESULT", ns.get("result")))
        save(
            "report.json",
            {
                "stdout": buf.getvalue()[-8000:],
                "result": res_val,
            },
        )
        return
    if sim_spec := spec.get("sim"):
        import contextlib
        import io
        import re as _re
        import shutil as _shutil

        import casadi
        import coal
        import exudyn
        import exudyn.utilities
        import scipy

        from studio.checks.swept_dmu import _write_mesh_json

        out_dir = Path(".").resolve()
        mesh_re = _re.compile(r"^(x-dmu|env)-[A-Za-z0-9_-]{1,48}\.json$")
        published_dmu: dict | None = None
        saved_meshes: list[str] = []

        def publish_dmu(dmu_report: dict) -> None:
            nonlocal published_dmu
            if not isinstance(dmu_report, dict):
                raise ValueError("publish_dmu 需要字典对象")
            published_dmu = dict(dmu_report)

        def save_dmu_mesh(shape_obj, name: str, deflection: float = 0.15) -> str:
            if not mesh_re.fullmatch(name):
                raise ValueError("DMU 网格名必须匹配 (x-dmu|env)-*.json")
            raw_obj = shape_obj.wrapped if hasattr(shape_obj, "wrapped") else shape_obj
            if not _write_mesh_json(raw_obj, out_dir / name, deflection=deflection):
                raise ValueError(f"无法导出网格 {name}")
            if name not in saved_meshes:
                saved_meshes.append(name)
            return name

        ns: dict = {
            "__name__": "__easycad_sim__",
            "SHAPES": shapes,
            "ASSEMBLY": sim_spec.get("assembly") or {},
            "REPORT": sim_spec.get("report") or {},
            "OUT_DIR": out_dir,
            "publish_dmu": publish_dmu,
            "save_dmu_mesh": save_dmu_mesh,
            "np": np,
            "scipy": scipy,
            "casadi": casadi,
            "coal": coal,
            "exudyn": exudyn,
        }
        buf = io.StringIO()
        try:
            code_obj = compile(str(sim_spec.get("source") or ""), "sim.py", "exec")
            with contextlib.redirect_stdout(buf):
                exec(code_obj, ns)
        finally:
            # Prevent Exudyn default solution/ subdir from tripping SandboxRunner regular-file guard
            _shutil.rmtree(out_dir / "solution", ignore_errors=True)
        res_val = _json_safe(ns.get("RESULT", ns.get("result")))
        save(
            "report.json",
            {
                "stdout": buf.getvalue()[-8000:],
                "result": res_val,
                "dmu_report": published_dmu,
                "meshes": saved_meshes,
                "invalid": invalid,
            },
        )
        return
    if dmu_spec := spec.get("dmu"):
        mode = str(dmu_spec.get("mode") or "run")
        out_dir = Path(".").resolve()
        if mode == "infer":
            from studio.assembly.contact_graph import infer_assembly_relations

            result = infer_assembly_relations(shapes)
            if dmu_spec.get("probe"):
                from studio.dmu.recognition import probe_candidates_bidirectional

                result = probe_candidates_bidirectional(shapes, result, parts_meta=dmu_spec.get("parts_meta"))
            result["invalid"] = invalid
            save("report.json", result)
            return

        if mode == "study_run":
            import shutil as _shutil

            from studio.dmu.engine import execute_study_run
            from studio.dmu.models import DmuStudy

            study_obj = DmuStudy.model_validate(dmu_spec["study"])
            try:
                run_doc = execute_study_run(
                    run_id=str(dmu_spec["run_id"]),
                    seq_label=str(dmu_spec.get("seq_label") or dmu_spec["run_id"]),
                    project_id=str(dmu_spec["project_id"]),
                    project_name=str(dmu_spec.get("project_name") or "EasyCAD 工程"),
                    version_id=str(dmu_spec["version_id"]),
                    report=dmu_spec["report"],
                    shapes=shapes,
                    study=study_obj,
                    run_dir=out_dir,
                    baseline_report=dmu_spec.get("baseline_report"),
                    locked_fingerprints=dmu_spec.get("locked_fingerprints"),
                    flexible_parts=dmu_spec.get("flexible_parts"),
                    exempt_overlaps=dmu_spec.get("exempt_overlaps"),
                    progress_cb=lambda p: save("state.json", p),
                )
            finally:
                _shutil.rmtree(out_dir / "solution", ignore_errors=True)
            run_doc["invalid"] = invalid
            save("report.json", run_doc)
            return

        if mode == "envelope_gen":
            from studio.dmu.envelope import generate_motion_envelope

            posed_frames = [
                (
                    f["header"],
                    {k: np.asarray(m, dtype=np.float64).reshape(4, 4) for k, m in (f.get("poses") or {}).items()},
                )
                for f in (dmu_spec.get("posed_frames") or [])
            ]
            env_meta, neighbor_clr = generate_motion_envelope(
                run_id=str(dmu_spec["run_id"]),
                study_id=str(dmu_spec["study_id"]),
                case_id=dmu_spec.get("case_id"),
                level=str(dmu_spec.get("level") or "L1"),
                source_parts=list(dmu_spec.get("source_parts") or []),
                posed_frames=posed_frames,
                shapes=shapes,
                out_dir=out_dir,
                safety_margin_mm=float(dmu_spec.get("safety_margin_mm") or 0.0),
                precision=str(dmu_spec.get("precision") or "standard"),
                source_version_id=str(dmu_spec.get("source_version_id") or ""),
                source_geometry_hash=str(dmu_spec.get("source_geometry_hash") or ""),
                parts_meta=dmu_spec.get("parts_meta"),
            )
            save("report.json", {"envelope": env_meta.model_dump(mode="json"), "neighbor_clearances": neighbor_clr, "invalid": invalid})
            return

        if mode == "tool_access":
            from studio.dmu.reachability import check_tool_access

            access_res = check_tool_access(
                shapes,
                target_part=str(dmu_spec["target_part"]),
                origin=dmu_spec["origin"],
                axis=dmu_spec["axis"],
                tool_kind=str(dmu_spec.get("tool_kind") or "wrench_sector"),
                head_radius_mm=float(dmu_spec.get("head_radius_mm") or 14.0),
                tool_length_mm=float(dmu_spec.get("tool_length_mm") or 95.0),
                tool_thickness_mm=float(dmu_spec.get("tool_thickness_mm") or 10.0),
                sweep_deg=float(dmu_spec.get("sweep_deg") or 60.0),
            )
            access_res["invalid"] = invalid
            save("report.json", access_res)
            return

        from studio.assembly.solver import diagnose_assembly

        assembly = dmu_spec.get("assembly") or {}
        dmu_out: dict = {
            "status": "done",
            "invalid": invalid,
            "diagnosis": diagnose_assembly(assembly) if assembly else None,
            "sweeps": [],
            "disassembly": None,
            "dynamics": [],
        }
        joints = assembly.get("joints") or []
        req_joint = dmu_spec.get("joint")
        if req_joint is not None:
            joint_indices = [int(req_joint)]
        else:
            joint_indices = _select_default_dmu_drivers(assembly)

        parts_meta = dmu_spec.get("parts_meta") or []
        shared_coal_metas: dict | None = None
        if dmu_spec.get("sweep") or dmu_spec.get("disassembly") or len(set(dmu_spec.get("coupled_joints") or [])) >= 2:
            from studio.checks.swept_dmu import build_coal_bvhs

            save(
                "state.json",
                {
                    "phase": "dmu",
                    "stage": "prepare",
                    "fraction": 0.05,
                    "detail": f"正在准备 {len(shapes)} 个零件的碰撞几何索引…",
                },
            )
            raw_map = {k: (s.wrapped if hasattr(s, "wrapped") else s) for k, s in sorted(shapes.items())}
            shared_coal_metas = build_coal_bvhs(raw_map, parts_meta=parts_meta)

        if dmu_spec.get("sweep") and assembly and joint_indices:
            from studio.checks.swept_dmu import run_swept_dmu

            total_j = len(joint_indices)
            for idx_pos, j_idx in enumerate(joint_indices):
                j_label = (joints[j_idx].get("label") if 0 <= j_idx < len(joints) else None) or f"#{j_idx}"
                save(
                    "state.json",
                    {
                        "phase": "dmu",
                        "stage": "sweep",
                        "joint": j_idx,
                        "label": j_label,
                        "fraction": round(idx_pos / max(1, total_j), 3),
                        "detail": f"正在检查运动碰撞 ({idx_pos + 1}/{total_j})：{j_label}…",
                    },
                )
                try:
                    def _sweep_cb(p: dict, _pos: int = idx_pos, _tot: int = total_j, _lbl: str = j_label) -> None:
                        sub_frac = float(p.get("fraction") or 0.0)
                        overall = (_pos + sub_frac) / max(1, _tot)
                        save(
                            "state.json",
                            {
                                **p,
                                "fraction": round(overall, 3),
                                "detail": f"运动碰撞检查 ({_pos + 1}/{_tot}) · {_lbl} @ {p.get('value', 0)}{'°' if p.get('unit') == 'deg' else 'mm'}",
                            },
                        )

                    sw = run_swept_dmu(
                        shapes,
                        assembly,
                        j_idx,
                        min_gap_mm=float(dmu_spec.get("min_gap_mm") or 0.0),
                        max_step=(float(dmu_spec["max_step"]) if dmu_spec.get("max_step") else None),
                        find_stop=bool(dmu_spec.get("find_stop", True)),
                        envelope=bool(dmu_spec.get("envelope", False)),
                        out_dir=out_dir,
                        dynamic_targets=dmu_spec.get("dynamic_targets") or [],
                        progress_cb=_sweep_cb,
                        coal_metas=shared_coal_metas,
                        parts_meta=parts_meta,
                    )
                    dmu_out["sweeps"].append(sw)
                except Exception as exc:
                    dmu_out["sweeps"].append({"joint": j_idx, "label": j_label, "error": str(exc)[:240]})
                    dmu_out["status"] = "partial"

        coupled = [int(i) for i in (dmu_spec.get("coupled_joints") or [])]
        if assembly and len(set(coupled)) >= 2:
            from studio.checks.swept_dmu_coupled import run_coupled_dmu

            save(
                "state.json",
                {"phase": "dmu", "stage": "coupled", "fraction": 0.7, "detail": "正在检查多动作组合工况…"},
            )
            try:
                dmu_out["coupled_sweep"] = run_coupled_dmu(
                    shapes,
                    assembly,
                    coupled,
                    grid_steps=int(dmu_spec.get("grid_steps") or 9),
                    min_gap_mm=float(dmu_spec.get("min_gap_mm") or 0.0),
                    envelope=bool(dmu_spec.get("envelope", False)),
                    out_dir=out_dir,
                    progress_cb=lambda p: save("state.json", p),
                    coal_metas=shared_coal_metas,
                )
            except Exception as exc:
                dmu_out["coupled_sweep"] = {"drivers": coupled, "error": str(exc)[:240]}
                dmu_out["status"] = "partial"

        if dmu_spec.get("disassembly"):
            from studio.assembly.disassembly import check_disassembly

            save(
                "state.json",
                {
                    "phase": "dmu",
                    "stage": "disassembly",
                    "fraction": 0.75,
                    "detail": f"正在检查 {len(shapes)} 个零件的拆装顺序与抽离通道…",
                },
            )
            dmu_out["disassembly"] = check_disassembly(
                shapes,
                assembly or None,
                part_keys=dmu_spec.get("part_keys"),
                coal_metas=shared_coal_metas,
            )

        if (dyn_cfg := dmu_spec.get("dynamics")) and assembly and joint_indices:
            from studio.assembly.dynamics import DEFAULT_GRAVITY_MM_S2, run_dynamics

            grav = tuple(float(x) for x in (dyn_cfg.get("gravity_mm_s2") or DEFAULT_GRAVITY_MM_S2))
            shared_mass_props: dict[str, dict] = {}
            total_d = len(joint_indices)
            for idx_pos, j_idx in enumerate(joint_indices):
                j_label = (joints[j_idx].get("label") if 0 <= j_idx < len(joints) else None) or f"#{j_idx}"
                save(
                    "state.json",
                    {
                        "phase": "dmu",
                        "stage": "dynamics",
                        "joint": j_idx,
                        "label": j_label,
                        "fraction": round(0.8 + 0.2 * (idx_pos / max(1, total_d)), 3),
                        "detail": f"正在计算驱动力矩 ({idx_pos + 1}/{total_d})：{j_label}…",
                    },
                )
                try:
                    dyn = run_dynamics(
                        shapes,
                        assembly,
                        j_idx,
                        parts_meta=dmu_spec.get("parts_meta") or [],
                        density_overrides=dyn_cfg.get("densities"),
                        gravity_mm_s2=(grav[0], grav[1], grav[2]),
                        rpm=float(dyn_cfg.get("rpm") or 0.0),
                        external_torque_nmm=float(dyn_cfg.get("external_torque_nmm") or 0.0),
                        samples=int(dyn_cfg.get("samples") or 17),
                        mass_props_cache=shared_mass_props,
                    )
                    dmu_out["dynamics"].append(dyn)
                except Exception as exc:
                    dmu_out["dynamics"].append({"joint": j_idx, "label": j_label, "error": str(exc)[:240]})
                    dmu_out["status"] = "partial"

        if invalid:
            dmu_out["status"] = "partial"
        save("report.json", dmu_out)
        return
    if sweep_spec := spec.get("sweep"):
        result = sweep_interference(
            shapes,
            sweep_spec["assembly"],
            int(sweep_spec["joint"]),
            steps=int(sweep_spec.get("steps", 5)),
            clearance_pairs=sweep_spec.get("clearance_pairs"),
            part_roles=spec.get("part_roles"),
            allow_interference=spec.get("allow_interference"),
        )
        result["invalid"] = invalid
        if invalid:
            result["status"] = "partial"
        save("report.json", result)
        return
    focus = spec.get("focus")
    part_roles = {str(k): str(v) for k, v in (spec.get("part_roles") or {}).items()}
    allow_pairs = _allow_pair_set(spec.get("allow_interference"))
    requested = {
        tuple(sorted(row["keys"]))
        for row in spec["targets"]
        if (row.get("kind") or ("span" if "axis" in row else "min_gap")) == "min_gap"
        and len(row["keys"]) == 2
    }
    if focus:
        requested.add(tuple(sorted(focus)))
    total = len(keys) * (len(keys) - 1) // 2
    report = dict(
        total=total,
        excluded=0,
        tested=0,
        unknown=0,
        pairs=[],
        expected_overlaps=[],
        floating_parts=[],
        mate_closure=[],
        invalid=invalid,
        targets=[],
    )
    clash_meta = {k: _prepare_clash_meta(shp) for k, shp in shapes.items()}
    aabb_bounds = {k: _aabb_tuple(shp.wrapped)[1] for k, shp in shapes.items()}
    contact_edges: set[tuple[str, str]] = set()
    measured = {}
    last_emit = time.monotonic()
    overlap_cnt = 0
    for idx_pair, (a, b) in enumerate(combinations(keys, 2), start=1):
        key = tuple(sorted((a, b)))
        if a not in shapes or b not in shapes:
            pair = dict(a=a, b=b, state="unknown", error="缺少有效实体")
        elif key not in requested and boxes[a].IsOut(boxes[b]):
            report["excluded"] += 1
            continue
        else:
            pair = inspect_pair(shapes, a, b, len(report["pairs"]), key in requested, clash_meta=clash_meta)
        if pair["state"] == "unknown":
            report["unknown"] += 1
        else:
            report["tested"] += 1
        if pair["state"] in ("overlap", "touch"):
            contact_edges.add(key)
        expected_reason = (
            _expected_overlap_reason(a, b, part_roles, allow_pairs) if pair["state"] == "overlap" else None
        )
        if expected_reason is not None:
            exp_entry = dict(pair, state="expected_overlap", reason=expected_reason)
            exp_entry.pop("mesh", None)
            report["expected_overlaps"].append(exp_entry)
            if key in requested:
                measured[key] = exp_entry
                report["pairs"].append(exp_entry)
        else:
            if pair["state"] == "overlap":
                overlap_cnt += 1
            if key in requested:
                measured[key] = pair
            if pair["state"] in ("unknown", "overlap") or key in requested:
                report["pairs"].append(pair)
        now = time.monotonic()
        if now - last_emit >= 0.25:
            last_emit = now
            save(
                "state.json",
                {
                    "phase": "check",
                    "done": idx_pair,
                    "total": total,
                    "excluded": report["excluded"],
                    "tested": report["tested"],
                    "overlaps": overlap_cnt,
                },
            )
    report["floating_parts"] = _check_floating_parts(
        shapes,
        aabb_bounds,
        spec.get("assembly"),
        contact_edges,
    )
    report["mate_closure"] = _check_mate_closure(
        shapes,
        spec.get("assembly"),
        spec.get("mate_specs"),
    )
    report["targets"] = evaluate_targets(
        shapes,
        spec["targets"],
        measured=measured,
        baseline_fingerprints=spec.get("baseline_fingerprints"),
    )
    report["tight_clearances"] = _static_tight_clearances(
        shapes, aabb_bounds, float(spec.get("min_gap_mm") or 0.0), contact_edges
    )
    report["interface_drifts"] = list(spec.get("interface_drifts") or [])
    if focus:
        report["recheck"] = measured.get(tuple(sorted(focus)), dict(a=focus[0], b=focus[1], state="missing"))
    save("report.json", report)
