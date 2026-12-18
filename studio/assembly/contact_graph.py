"""Pure B-Rep geometric contact graph & candidate assembly relation inference.

Inputs: world-space OCCT B-Rep shapes keyed by instance key.
Outputs: candidate grounded bases, inferred joints (rigid, revolute, slider, cylindrical, ball, planar),
and face-level geometric evidence. Never inspects part keys, labels, or product/industry names.
"""

from __future__ import annotations

from itertools import combinations
from typing import Any

import numpy as np
from OCP.Bnd import Bnd_Box
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

_COS_1DEG = float(np.cos(np.radians(1.5)))
_COS_2DEG = float(np.cos(np.radians(2.5)))
_AABB_PAD = 2.0  # mm broadphase padding for direct contacts
_CLEVIS_AXIAL_GAP_TOL = 18.0  # mm max axial gap for pinless coaxial clevis ear bores
_COAXIAL_DIST_TOL = 0.2  # mm max axis-to-axis offset
_RADIAL_BAND_TOL = 0.6  # mm max |r_a - r_b| fit clearance band
_PLANE_GAP_TOL = 0.3  # mm max opposing plane separation
_SPHERE_CENTER_TOL = 0.25  # mm max concentric sphere center offset


def _unit(v: np.ndarray) -> np.ndarray | None:
    n = float(np.linalg.norm(v))
    if n < 1e-10:
        return None
    return v / n


def _box_tuple(shape) -> tuple[float, float, float, float, float, float]:
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, False)
    if box.IsVoid():
        return (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    mn, mx = box.CornerMin(), box.CornerMax()
    return (mn.X(), mn.Y(), mn.Z(), mx.X(), mx.Y(), mx.Z())


def _boxes_near(a: tuple[float, ...], b: tuple[float, ...], pad: float = _AABB_PAD) -> bool:
    return (
        a[0] <= b[3] + pad
        and a[3] + pad >= b[0]
        and a[1] <= b[4] + pad
        and a[4] + pad >= b[1]
        and a[2] <= b[5] + pad
        and a[5] + pad >= b[2]
    )


def _face_area(face) -> float:
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    return max(0.0, float(props.Mass()))


def _solid_volume(shape) -> float:
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return max(0.0, float(props.Mass()))


def _aabb_corners(b: tuple[float, ...]) -> np.ndarray:
    xs, ys, zs = (b[0], b[3]), (b[1], b[4]), (b[2], b[5])
    return np.array([[x, y, z] for x in xs for y in ys for z in zs], dtype=np.float64)


def _extract_part_features(key: str, raw_shape) -> dict[str, Any]:
    """Extract canonical B-Rep cylinder, plane, and sphere face descriptors from a TopoDS_Shape."""
    part_box = _box_tuple(raw_shape)
    vol = _solid_volume(raw_shape)
    cylinders: list[dict[str, Any]] = []
    planes: list[dict[str, Any]] = []
    spheres: list[dict[str, Any]] = []

    exp = TopExp_Explorer(raw_shape, TopAbs_FACE)
    face_idx = 0
    while exp.More():
        face = TopoDS.Face(exp.Current())
        adaptor = BRepAdaptor_Surface(face, True)
        stype = adaptor.GetType()
        fbox = _box_tuple(face)
        area = _face_area(face)
        corners = _aabb_corners(fbox)

        if stype == GeomAbs_Cylinder and area > 1e-3:
            cyl = adaptor.Cylinder()
            axis = _unit(np.asarray(cyl.Axis().Direction().Coord(), dtype=np.float64))
            if axis is not None:
                origin = np.asarray(cyl.Location().Coord(), dtype=np.float64)
                proj = (corners - origin) @ axis
                cylinders.append(
                    {
                        "face_index": face_idx,
                        "origin": origin,
                        "axis": axis,
                        "radius": float(cyl.Radius()),
                        "z_min": float(np.min(proj)),
                        "z_max": float(np.max(proj)),
                        "center": origin + axis * (0.5 * float(np.min(proj) + np.max(proj))),
                        "area": area,
                        "box": fbox,
                    }
                )
        elif stype == GeomAbs_Plane and area > 1e-3:
            pln = adaptor.Plane()
            normal = _unit(np.asarray(pln.Axis().Direction().Coord(), dtype=np.float64))
            if normal is not None:
                if face.Orientation() == TopAbs_REVERSED:
                    normal = -normal
                origin = np.asarray(pln.Location().Coord(), dtype=np.float64)
                center = np.array(
                    [0.5 * (fbox[0] + fbox[3]), 0.5 * (fbox[1] + fbox[4]), 0.5 * (fbox[2] + fbox[5])],
                    dtype=np.float64,
                )
                planes.append(
                    {
                        "face_index": face_idx,
                        "origin": origin,
                        "normal": normal,
                        "center": center,
                        "area": area,
                        "box": fbox,
                        "corners": corners,
                    }
                )
        elif stype == GeomAbs_Sphere and area > 1e-3:
            sph = adaptor.Sphere()
            center = np.asarray(sph.Location().Coord(), dtype=np.float64)
            spheres.append(
                {
                    "face_index": face_idx,
                    "center": center,
                    "radius": float(sph.Radius()),
                    "area": area,
                    "box": fbox,
                }
            )
        face_idx += 1
        exp.Next()

    # Support score for bottom-most grounded candidate (pure geometry: lowest Z + downward planar support)
    downward_area = sum(
        p["area"]
        for p in planes
        if p["normal"][2] < -0.95 and abs(p["box"][2] - part_box[2]) <= 1.0
    )
    return {
        "key": key,
        "box": part_box,
        "min_z": part_box[2],
        "volume": vol,
        "downward_area": downward_area,
        "cylinders": cylinders,
        "planes": planes,
        "spheres": spheres,
    }


def _axis_offset(o1: np.ndarray, d1: np.ndarray, o2: np.ndarray) -> float:
    diff = o2 - o1
    perp = diff - float(np.dot(diff, d1)) * d1
    return float(np.linalg.norm(perp))


def _plane_2d_overlap(pa: dict[str, Any], pb: dict[str, Any]) -> bool:
    """Check if two opposing coplanar faces overlap when projected onto their shared plane."""
    n = pa["normal"]
    ref = np.zeros(3)
    ref[int(np.argmin(np.abs(n)))] = 1.0
    u = _unit(np.cross(n, ref))
    if u is None:
        return True
    v = np.cross(n, u)
    ua, va = pa["corners"] @ u, pa["corners"] @ v
    ub, vb = pb["corners"] @ u, pb["corners"] @ v
    pad = 0.5
    return (
        float(np.min(ua)) <= float(np.max(ub)) + pad
        and float(np.max(ua)) + pad >= float(np.min(ub))
        and float(np.min(va)) <= float(np.max(vb)) + pad
        and float(np.max(va)) + pad >= float(np.min(vb))
    )


def _match_pair(fa: dict[str, Any], fb: dict[str, Any]) -> dict[str, Any] | None:
    """Analyze geometric surface contacts between two parts and propose a single best candidate joint."""
    if not _boxes_near(fa["box"], fb["box"], pad=_CLEVIS_AXIAL_GAP_TOL):
        return None

    # 1. Coaxial cylinder pairs (both direct overlapping pin-in-bore and adjacent pinless clevis bores)
    coax_matches: list[dict[str, Any]] = []
    clevis_matches: list[dict[str, Any]] = []
    for ca in fa["cylinders"]:
        for cb in fb["cylinders"]:
            if not _boxes_near(ca["box"], cb["box"], pad=_CLEVIS_AXIAL_GAP_TOL):
                continue
            dot = abs(float(np.dot(ca["axis"], cb["axis"])))
            if dot < _COS_1DEG:
                continue
            offset = _axis_offset(ca["origin"], ca["axis"], cb["origin"])
            if offset > _COAXIAL_DIST_TOL:
                continue
            rad_diff = abs(ca["radius"] - cb["radius"])
            if rad_diff > _RADIAL_BAND_TOL:
                continue
            # Project cb's axial span onto ca's axis
            cb_lo = float(np.dot(cb["center"] - ca["origin"], ca["axis"])) - 0.5 * (cb["z_max"] - cb["z_min"])
            cb_hi = float(np.dot(cb["center"] - ca["origin"], ca["axis"])) + 0.5 * (cb["z_max"] - cb["z_min"])
            ov_lo = max(ca["z_min"], cb_lo)
            ov_hi = min(ca["z_max"], cb_hi)
            axial_gap = max(0.0, ov_lo - ov_hi)
            if axial_gap > _CLEVIS_AXIAL_GAP_TOL:
                continue
            mid_z = 0.5 * (ov_lo + ov_hi)
            origin = ca["origin"] + ca["axis"] * mid_z
            entry = {
                "face_a": ca["face_index"],
                "face_b": cb["face_index"],
                "axis": ca["axis"],
                "origin": origin,
                "radius_a": ca["radius"],
                "radius_b": cb["radius"],
                "axis_offset_mm": round(offset, 5),
                "radial_gap_mm": round(rad_diff, 5),
                "axial_gap_mm": round(axial_gap, 4),
                "area": min(ca["area"], cb["area"]),
            }
            if axial_gap <= 1.5:
                coax_matches.append(entry)
            else:
                clevis_matches.append(entry)

    # Deduplicate distinct coaxial axes (e.g. concentric bolt holes vs single hinge pin)
    distinct_axes: list[dict[str, Any]] = []
    for m in sorted(coax_matches, key=lambda x: -x["area"]):
        is_same_axis = False
        for kept in distinct_axes:
            if (
                abs(float(np.dot(m["axis"], kept["axis"]))) >= _COS_1DEG
                and _axis_offset(kept["origin"], kept["axis"], m["origin"]) <= 1.5
            ):
                is_same_axis = True
                break
        if not is_same_axis:
            distinct_axes.append(m)

    # Group pinless coaxial clevis ear bores by shared axis (average origins across flanking ears!)
    clevis_groups: list[dict[str, Any]] = []
    for m in sorted(clevis_matches, key=lambda x: (x["axial_gap_mm"], -x["area"])):
        grouped = False
        for grp in clevis_groups:
            if (
                abs(float(np.dot(m["axis"], grp["axis"]))) >= _COS_1DEG
                and _axis_offset(grp["origin"], grp["axis"], m["origin"]) <= 1.5
            ):
                grp["members"].append(m)
                grouped = True
                break
        if not grouped:
            clevis_groups.append({"axis": m["axis"], "origin": m["origin"], "members": [m]})

    direct_near = _boxes_near(fa["box"], fb["box"], pad=_AABB_PAD)

    # 2. Opposing coplanar plane pairs (only when parts are directly adjacent)
    plane_matches: list[dict[str, Any]] = []
    if direct_near:
        for pa in fa["planes"]:
            for pb in fb["planes"]:
                if not _boxes_near(pa["box"], pb["box"], pad=0.6):
                    continue
                dot = float(np.dot(pa["normal"], pb["normal"]))
                if dot > -_COS_1DEG:
                    continue
                gap = abs(float(np.dot(pb["center"] - pa["origin"], pa["normal"])))
                if gap > _PLANE_GAP_TOL:
                    continue
                if not _plane_2d_overlap(pa, pb):
                    continue
                plane_matches.append(
                    {
                        "face_a": pa["face_index"],
                        "face_b": pb["face_index"],
                        "normal": pa["normal"],
                        "origin": 0.5 * (pa["center"] + pb["center"]),
                        "gap_mm": round(gap, 5),
                        "area": min(pa["area"], pb["area"]),
                    }
                )

    # 3. Concentric sphere pairs
    sphere_matches: list[dict[str, Any]] = []
    if direct_near:
        for sa in fa["spheres"]:
            for sb in fb["spheres"]:
                dist = float(np.linalg.norm(sa["center"] - sb["center"]))
                if dist > _SPHERE_CENTER_TOL:
                    continue
                if abs(sa["radius"] - sb["radius"]) > _RADIAL_BAND_TOL:
                    continue
                sphere_matches.append(
                    {
                        "face_a": sa["face_index"],
                        "face_b": sb["face_index"],
                        "center": 0.5 * (sa["center"] + sb["center"]),
                        "offset_mm": round(dist, 5),
                        "area": min(sa["area"], sb["area"]),
                    }
                )

    # Classification (pure geometric rules)
    # Case A: Multi-axis coaxial cylinders (bolt-hole pattern / dowel pins) -> rigid
    if len(distinct_axes) >= 2:
        ev_faces = [
            {"kind": "coaxial", "face_a": c["face_a"], "face_b": c["face_b"], "axis_offset_mm": c["axis_offset_mm"]}
            for c in distinct_axes[:4]
        ]
        if plane_matches:
            top_p = max(plane_matches, key=lambda x: x["area"])
            ev_faces.append({"kind": "coincident", "face_a": top_p["face_a"], "face_b": top_p["face_b"], "gap_mm": top_p["gap_mm"]})
        return {
            "a": fa["key"],
            "b": fb["key"],
            "kind": "rigid",
            "label": f"刚性连接 ({len(distinct_axes)} 同轴基准)",
            "status": "inferred",
            "confidence": 0.94 if plane_matches else 0.88,
            "evidence": ev_faces,
        }

    # Case B: Single coaxial cylinder axis
    if len(distinct_axes) == 1:
        c = distinct_axes[0]
        # Check for axial thrust plane (normal parallel to cylinder axis)
        axial_planes = [
            p for p in plane_matches if abs(float(np.dot(p["normal"], c["axis"]))) >= _COS_2DEG
        ]
        if axial_planes:
            top_p = max(axial_planes, key=lambda x: x["area"])
            return {
                "a": fa["key"],
                "b": fb["key"],
                "kind": "revolute",
                "label": "转动副 (同轴+端面)",
                "origin": [round(float(x), 6) for x in c["origin"]],
                "axis": [round(float(x), 6) for x in c["axis"]],
                "status": "inferred",
                "confidence": 0.91,
                "evidence": [
                    {"kind": "coaxial", "face_a": c["face_a"], "face_b": c["face_b"], "axis_offset_mm": c["axis_offset_mm"], "radial_gap_mm": c["radial_gap_mm"]},
                    {"kind": "coincident", "face_a": top_p["face_a"], "face_b": top_p["face_b"], "gap_mm": top_p["gap_mm"]},
                ],
            }
        return {
            "a": fa["key"],
            "b": fb["key"],
            "kind": "cylindrical",
            "label": "圆柱副 (纯同轴)",
            "origin": [round(float(x), 6) for x in c["origin"]],
            "axis": [round(float(x), 6) for x in c["axis"]],
            "status": "inferred",
            "confidence": 0.82,
            "evidence": [
                {"kind": "coaxial", "face_a": c["face_a"], "face_b": c["face_b"], "axis_offset_mm": c["axis_offset_mm"], "radial_gap_mm": c["radial_gap_mm"]},
            ],
        }

    # Case B2: Pinless coaxial clevis bores (e.g. double-ear suspension clevis + arm bushing bore)
    if not distinct_axes and len(clevis_groups) == 1:
        grp = clevis_groups[0]
        members = grp["members"]
        avg_origin = np.mean([m["origin"] for m in members], axis=0)
        return {
            "a": fa["key"],
            "b": fb["key"],
            "kind": "revolute",
            "label": "转动副 (同轴叉耳孔)",
            "origin": [round(float(x), 6) for x in avg_origin],
            "axis": [round(float(x), 6) for x in grp["axis"]],
            "status": "inferred",
            "confidence": 0.89 if len(members) >= 2 else 0.84,
            "evidence": [
                {
                    "kind": "coaxial_clevis",
                    "face_a": m["face_a"],
                    "face_b": m["face_b"],
                    "axis_offset_mm": m["axis_offset_mm"],
                    "axial_gap_mm": m["axial_gap_mm"],
                }
                for m in members[:4]
            ],
        }

    # Case C: Concentric spheres -> ball joint
    if sphere_matches:
        s = max(sphere_matches, key=lambda x: x["area"])
        return {
            "a": fa["key"],
            "b": fb["key"],
            "kind": "ball",
            "label": "球副 (同心球面)",
            "origin": [round(float(x), 6) for x in s["center"]],
            "status": "inferred",
            "confidence": 0.86,
            "evidence": [
                {"kind": "concentric_sphere", "face_a": s["face_a"], "face_b": s["face_b"], "offset_mm": s["offset_mm"]},
            ],
        }

    # Case D: Planar guide contacts -> slider (2+ non-parallel planes) or planar (1 plane direction)
    if plane_matches:
        # Group planes by distinct normal directions
        distinct_planes: list[dict[str, Any]] = []
        for p in sorted(plane_matches, key=lambda x: -x["area"]):
            if all(abs(float(np.dot(p["normal"], q["normal"]))) < 0.94 for q in distinct_planes):
                distinct_planes.append(p)
        if len(distinct_planes) >= 3:
            # 3 mutually independent contact planes lock all 6 DOF -> rigid
            return {
                "a": fa["key"],
                "b": fb["key"],
                "kind": "rigid",
                "label": "刚性连接 (三向面定位)",
                "status": "inferred",
                "confidence": 0.85,
                "evidence": [
                    {"kind": "coincident", "face_a": p["face_a"], "face_b": p["face_b"], "gap_mm": p["gap_mm"]}
                    for p in distinct_planes[:3]
                ],
            }
        if len(distinct_planes) == 2:
            p0, p1 = distinct_planes[0], distinct_planes[1]
            slide_axis = _unit(np.cross(p0["normal"], p1["normal"]))
            if slide_axis is not None:
                return {
                    "a": fa["key"],
                    "b": fb["key"],
                    "kind": "slider",
                    "label": "移动副 (双导轨面)",
                    "origin": [round(float(x), 6) for x in p0["origin"]],
                    "axis": [round(float(x), 6) for x in slide_axis],
                    "status": "inferred",
                    "confidence": 0.86,
                    "evidence": [
                        {"kind": "coincident", "face_a": p0["face_a"], "face_b": p0["face_b"], "gap_mm": p0["gap_mm"]},
                        {"kind": "coincident", "face_a": p1["face_a"], "face_b": p1["face_b"], "gap_mm": p1["gap_mm"]},
                    ],
                }
        p0 = distinct_planes[0]
        return {
            "a": fa["key"],
            "b": fb["key"],
            "kind": "planar",
            "label": "平面副 (单面贴合)",
            "origin": [round(float(x), 6) for x in p0["origin"]],
            "axis": [round(float(x), 6) for x in p0["normal"]],
            "status": "inferred",
            "confidence": 0.68,
            "evidence": [
                {"kind": "coincident", "face_a": p0["face_a"], "face_b": p0["face_b"], "gap_mm": p0["gap_mm"]},
            ],
        }

    return None


def infer_assembly_relations(shapes: dict[str, Any]) -> dict[str, Any]:
    """Build pure B-Rep contact graph across parts and emit candidate ASSEMBLY relations (status='inferred')."""
    if not shapes:
        return {"grounded": [], "joints": [], "constraints": [], "summary": {"parts": 0, "contacts": 0}}

    features: dict[str, dict[str, Any]] = {}
    for key, shp in shapes.items():
        raw = shp.wrapped if hasattr(shp, "wrapped") else shp
        features[key] = _extract_part_features(key, raw)

    # Pick grounded candidate by pure geometry: lowest min_z within 1.5mm band, breaking ties by downward area & volume
    global_min_z = min(f["min_z"] for f in features.values())
    bottom_pool = [f for f in features.values() if f["min_z"] <= global_min_z + 1.5]
    ground_feat = max(
        bottom_pool,
        key=lambda f: (round(f["downward_area"], 2), round(f["volume"], 2), -f["min_z"]),
    )
    grounded = [ground_feat["key"]]

    # Match all pairs
    raw_joints: list[dict[str, Any]] = []
    keys = sorted(features.keys())
    for ka, kb in combinations(keys, 2):
        cand = _match_pair(features[ka], features[kb])
        if cand is not None:
            # Orient edge so grounded part is parent `a` when involved
            if cand["b"] in grounded and cand["a"] not in grounded:
                cand["a"], cand["b"] = cand["b"], cand["a"]
                for ev in cand.get("evidence") or []:
                    if "face_a" in ev and "face_b" in ev:
                        ev["face_a"], ev["face_b"] = ev["face_b"], ev["face_a"]
            raw_joints.append(cand)

    raw_joints.sort(key=lambda j: (-float(j.get("confidence", 0.0)), j["a"], j["b"]))

    return {
        "grounded": grounded,
        "joints": raw_joints,
        "constraints": [],
        "summary": {
            "parts": len(keys),
            "contacts": len(raw_joints),
            "grounded_reason": f"最低支承底面 (Z={ground_feat['min_z']:.2f} mm, 支承面积 {ground_feat['downward_area']:.1f} mm²)",
        },
    }
