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
from OCP.GeomAbs import (
    GeomAbs_BSplineSurface,
    GeomAbs_Cone,
    GeomAbs_Cylinder,
    GeomAbs_Plane,
    GeomAbs_Sphere,
)
from OCP.gp import gp_Pnt, gp_Vec
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

_COS_1DEG = float(np.cos(np.radians(1.5)))
_COS_2DEG = float(np.cos(np.radians(2.5)))
_AABB_PAD = 2.0  # mm broadphase padding for direct contacts
_CLEVIS_AXIAL_GAP_TOL = 18.0  # mm max axial gap for pinless coaxial clevis ear bores
_COAXIAL_DIST_TOL = 0.2  # mm max axis-to-axis offset
_RADIAL_BAND_TOL = 0.6  # mm max |r_a - r_b| direct contact fit band
_AIR_GAP_RADIAL_TOL = 1.5  # mm max |r_a - r_b| air-gap coaxial tolerance
_CONE_ANGLE_TOL_RAD = float(np.radians(1.8))
_PLANE_GAP_TOL = 0.3  # mm max opposing plane separation (direct contact)
_GUIDE_PLANE_GAP_TOL = 1.5  # mm max opposing plane separation for clearance-guided linear slides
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


def _solid_volume_and_com(shape) -> tuple[float, np.ndarray]:
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    vol = max(0.0, abs(float(props.Mass())))
    cm = props.CentreOfMass()
    return vol, np.array([cm.X(), cm.Y(), cm.Z()], dtype=np.float64)


def _solid_volume(shape) -> float:
    return _solid_volume_and_com(shape)[0]


def _aabb_corners(b: tuple[float, ...]) -> np.ndarray:
    xs, ys, zs = (b[0], b[3]), (b[1], b[4]), (b[2], b[5])
    return np.array([[x, y, z] for x in xs for y in ys for z in zs], dtype=np.float64)


def _canonicalize_bspline(
    face,
    adaptor: BRepAdaptor_Surface,
    face_idx: int,
    fbox: tuple[float, ...],
    area: float,
    corners: np.ndarray,
) -> tuple[str, dict[str, Any]] | None:
    """Attempt analytical plane, sphere, or cylinder fitting on a NURBS B-spline face."""
    u0, u1 = float(adaptor.FirstUParameter()), float(adaptor.LastUParameter())
    v0, v1 = float(adaptor.FirstVParameter()), float(adaptor.LastVParameter())
    if not np.isfinite([u0, u1, v0, v1]).all() or abs(u1 - u0) < 1e-7 or abs(v1 - v0) < 1e-7:
        return None
    us = np.linspace(u0 + 0.08 * (u1 - u0), u1 - 0.08 * (u1 - u0), 5)
    vs = np.linspace(v0 + 0.08 * (v1 - v0), v1 - 0.08 * (v1 - v0), 5)
    pts: list[np.ndarray] = []
    normals: list[np.ndarray] = []
    flipped = face.Orientation() == TopAbs_REVERSED
    for u in us:
        for v in vs:
            p = gp_Pnt()
            d1u = gp_Vec()
            d1v = gp_Vec()
            try:
                adaptor.D1(float(u), float(v), p, d1u, d1v)
            except Exception:
                continue
            pts.append(np.array([p.X(), p.Y(), p.Z()], dtype=np.float64))
            n_vec = np.cross(
                np.array([d1u.X(), d1u.Y(), d1u.Z()], dtype=np.float64),
                np.array([d1v.X(), d1v.Y(), d1v.Z()], dtype=np.float64),
            )
            n_unit = _unit(n_vec)
            if n_unit is not None:
                normals.append(-n_unit if flipped else n_unit)
    if len(pts) < 9:
        return None
    P = np.asarray(pts, dtype=np.float64)
    mean_p = np.mean(P, axis=0)
    centered = P - mean_p

    # 1. Plane fit via SVD
    _, _, vt = np.linalg.svd(centered, full_matrices=False)
    normal = _unit(vt[-1])
    if normal is not None:
        plane_err = float(np.max(np.abs(centered @ normal)))
        if plane_err < 0.02:
            if normals:
                avg_n = np.mean(np.asarray(normals, dtype=np.float64), axis=0)
                if float(np.dot(avg_n, normal)) < 0:
                    normal = -normal
            return (
                "plane",
                {
                    "face_index": face_idx,
                    "origin": mean_p,
                    "normal": normal,
                    "center": np.array(
                        [0.5 * (fbox[0] + fbox[3]), 0.5 * (fbox[1] + fbox[4]), 0.5 * (fbox[2] + fbox[5])],
                        dtype=np.float64,
                    ),
                    "area": area,
                    "box": fbox,
                    "corners": corners,
                    "canonicalized": True,
                },
            )

    # 2. Cylinder fit via normal PCA (all cylinder normals are perpendicular to axis)
    if len(normals) >= 9:
        N = np.asarray(normals, dtype=np.float64)
        _, svals_n, vt_n = np.linalg.svd(N, full_matrices=False)
        axis = _unit(vt_n[-1])
        # Require normals to be nearly perpendicular to axis AND span a non-degenerate arc around axis
        if axis is not None and float(np.max(np.abs(N @ axis))) < 0.03 and svals_n[1] > 0.35:
            ref = np.zeros(3)
            ref[int(np.argmin(np.abs(axis)))] = 1.0
            e1 = _unit(np.cross(axis, ref))
            if e1 is not None:
                e2 = np.cross(axis, e1)
                uv = np.column_stack([centered @ e1, centered @ e2])
                A = np.column_stack([2.0 * uv[:, 0], 2.0 * uv[:, 1], np.ones(len(uv))])
                rhs = uv[:, 0] ** 2 + uv[:, 1] ** 2
                try:
                    sol, *_ = np.linalg.lstsq(A, rhs, rcond=None)
                    cu, cv, d = float(sol[0]), float(sol[1]), float(sol[2])
                    r2 = d + cu * cu + cv * cv
                    if r2 > 0.04:
                        radius = float(np.sqrt(r2))
                        dists = np.hypot(uv[:, 0] - cu, uv[:, 1] - cv)
                        rad_err = float(np.max(np.abs(dists - radius)))
                        if 0.25 <= radius <= 5000.0 and rad_err < 0.03:
                            origin = mean_p + cu * e1 + cv * e2
                            proj = (corners - origin) @ axis
                            return (
                                "cylinder",
                                {
                                    "face_index": face_idx,
                                    "origin": origin,
                                    "axis": axis,
                                    "radius": radius,
                                    "z_min": float(np.min(proj)),
                                    "z_max": float(np.max(proj)),
                                    "center": origin + axis * (0.5 * float(np.min(proj) + np.max(proj))),
                                    "area": area,
                                    "box": fbox,
                                    "canonicalized": True,
                                },
                            )
                except np.linalg.LinAlgError:
                    pass

    # 3. Sphere fit via algebraic least squares
    A_s = np.column_stack([2.0 * centered, np.ones(len(centered))])
    rhs_s = np.sum(centered**2, axis=1)
    try:
        sol_s, *_ = np.linalg.lstsq(A_s, rhs_s, rcond=None)
        c_local = sol_s[:3]
        r2_s = float(sol_s[3] + np.dot(c_local, c_local))
        if r2_s > 0.25:
            radius_s = float(np.sqrt(r2_s))
            err_s = float(np.max(np.abs(np.linalg.norm(centered - c_local, axis=1) - radius_s)))
            if 0.5 <= radius_s <= 5000.0 and err_s < 0.03:
                return (
                    "sphere",
                    {
                        "face_index": face_idx,
                        "center": mean_p + c_local,
                        "radius": radius_s,
                        "area": area,
                        "box": fbox,
                        "canonicalized": True,
                    },
                )
    except np.linalg.LinAlgError:
        pass
    return None


def _extract_part_features(key: str, raw_shape) -> dict[str, Any]:
    """Extract canonical B-Rep cylinder, cone, plane, sphere (and NURBS-fitted) descriptors."""
    part_box = _box_tuple(raw_shape)
    vol, com = _solid_volume_and_com(raw_shape)
    cylinders: list[dict[str, Any]] = []
    cones: list[dict[str, Any]] = []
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
        elif stype == GeomAbs_Cone and area > 1e-3:
            cone = adaptor.Cone()
            axis = _unit(np.asarray(cone.Axis().Direction().Coord(), dtype=np.float64))
            if axis is not None:
                origin = np.asarray(cone.Location().Coord(), dtype=np.float64)
                proj = (corners - origin) @ axis
                z_min, z_max = float(np.min(proj)), float(np.max(proj))
                semi_signed = float(cone.SemiAngle())
                semi = abs(semi_signed)
                taper_dir = axis if semi_signed >= 0.0 else -axis
                ref_r = float(cone.RefRadius())
                r_mid = max(0.0, ref_r + 0.5 * (z_min + z_max) * float(np.tan(semi_signed)))
                cones.append(
                    {
                        "face_index": face_idx,
                        "origin": origin,
                        "axis": axis,
                        "taper_dir": taper_dir,
                        "semi_angle": semi,
                        "radius": r_mid,
                        "z_min": z_min,
                        "z_max": z_max,
                        "center": origin + axis * (0.5 * (z_min + z_max)),
                        "area": area,
                        "box": fbox,
                    }
                )
        elif stype == GeomAbs_Plane and area > 1e-3:
            pln = adaptor.Plane()
            normal = _unit(np.asarray(pln.Axis().Direction().Coord(), dtype=np.float64))
            if normal is not None:
                if (face.Orientation() == TopAbs_REVERSED) != (not pln.Direct()):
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
        elif stype == GeomAbs_BSplineSurface and area > 1e-3:
            fitted = _canonicalize_bspline(face, adaptor, face_idx, fbox, area, corners)
            if fitted is not None:
                fkind, fdata = fitted
                if fkind == "cylinder":
                    cylinders.append(fdata)
                elif fkind == "plane":
                    planes.append(fdata)
                elif fkind == "sphere":
                    spheres.append(fdata)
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
        "com": com,
        "downward_area": downward_area,
        "cylinders": cylinders,
        "cones": cones,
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
            if rad_diff > _AIR_GAP_RADIAL_TOL:
                continue
            fit_type = "contact" if rad_diff <= _RADIAL_BAND_TOL else "air_gap"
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
                "fit_type": fit_type,
                "area": min(ca["area"], cb["area"]),
            }
            if axial_gap <= 1.5:
                coax_matches.append(entry)
            elif fit_type == "contact":
                clevis_matches.append(entry)

    # 1b. Coaxial cone pairs (taper seats / countersinks / bearing tapers)
    cone_matches: list[dict[str, Any]] = []
    for ca in fa.get("cones") or []:
        for cb in fb.get("cones") or []:
            if not _boxes_near(ca["box"], cb["box"], pad=_AABB_PAD):
                continue
            # Cones must widen in the same direction (reject oppositely tapered hourglass pairs)
            if float(np.dot(ca["taper_dir"], cb["taper_dir"])) < _COS_1DEG:
                continue
            offset = _axis_offset(ca["origin"], ca["axis"], cb["origin"])
            if offset > _COAXIAL_DIST_TOL:
                continue
            if abs(ca["semi_angle"] - cb["semi_angle"]) > _CONE_ANGLE_TOL_RAD:
                continue
            rad_diff = abs(ca["radius"] - cb["radius"])
            if rad_diff > _AIR_GAP_RADIAL_TOL:
                continue
            cb_lo = float(np.dot(cb["center"] - ca["origin"], ca["axis"])) - 0.5 * (cb["z_max"] - cb["z_min"])
            cb_hi = float(np.dot(cb["center"] - ca["origin"], ca["axis"])) + 0.5 * (cb["z_max"] - cb["z_min"])
            ov_lo = max(ca["z_min"], cb_lo)
            ov_hi = min(ca["z_max"], cb_hi)
            if ov_lo - ov_hi > 1.5:
                continue
            origin = ca["origin"] + ca["axis"] * (0.5 * (ov_lo + ov_hi))
            cone_matches.append(
                {
                    "face_a": ca["face_index"],
                    "face_b": cb["face_index"],
                    "axis": ca["axis"],
                    "origin": origin,
                    "axis_offset_mm": round(offset, 5),
                    "radial_gap_mm": round(rad_diff, 5),
                    "semi_angle_deg": round(float(np.degrees(ca["semi_angle"])), 3),
                    "fit_type": "contact" if rad_diff <= _RADIAL_BAND_TOL else "air_gap",
                    "area": min(ca["area"], cb["area"]),
                }
            )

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
        is_air = c.get("fit_type") == "air_gap"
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
                "label": "转动副 (同轴+端面)" if not is_air else "转动副 (间隙同轴+端面)",
                "origin": [round(float(x), 6) for x in c["origin"]],
                "axis": [round(float(x), 6) for x in c["axis"]],
                "status": "inferred",
                "source": "inferred",
                "fit_type": c.get("fit_type", "contact"),
                "confidence": 0.78 if is_air else 0.91,
                "evidence": [
                    {"kind": "coaxial", "face_a": c["face_a"], "face_b": c["face_b"], "axis_offset_mm": c["axis_offset_mm"], "radial_gap_mm": c["radial_gap_mm"]},
                    {"kind": "coincident", "face_a": top_p["face_a"], "face_b": top_p["face_b"], "gap_mm": top_p["gap_mm"]},
                ],
            }
        return {
            "a": fa["key"],
            "b": fb["key"],
            "kind": "cylindrical",
            "label": "圆柱副 (纯同轴)" if not is_air else "圆柱副 (间隙同轴)",
            "origin": [round(float(x), 6) for x in c["origin"]],
            "axis": [round(float(x), 6) for x in c["axis"]],
            "status": "inferred",
            "source": "inferred",
            "fit_type": c.get("fit_type", "contact"),
            "confidence": 0.72 if is_air else 0.82,
            "evidence": [
                {"kind": "coaxial", "face_a": c["face_a"], "face_b": c["face_b"], "axis_offset_mm": c["axis_offset_mm"], "radial_gap_mm": c["radial_gap_mm"]},
            ],
        }

    # Case B1b: Coaxial cone taper seat -> revolute (taper locks axial translation)
    if cone_matches:
        cm = max(cone_matches, key=lambda x: x["area"])
        is_air = cm.get("fit_type") == "air_gap"
        return {
            "a": fa["key"],
            "b": fb["key"],
            "kind": "revolute",
            "label": "转动副 (锥面同轴定位)",
            "origin": [round(float(x), 6) for x in cm["origin"]],
            "axis": [round(float(x), 6) for x in cm["axis"]],
            "status": "inferred",
            "source": "inferred",
            "fit_type": cm.get("fit_type", "contact"),
            "confidence": 0.76 if is_air else 0.88,
            "evidence": [
                {
                    "kind": "coaxial_cone",
                    "face_a": cm["face_a"],
                    "face_b": cm["face_b"],
                    "axis_offset_mm": cm["axis_offset_mm"],
                    "radial_gap_mm": cm["radial_gap_mm"],
                    "semi_angle_deg": cm["semi_angle_deg"],
                }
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

    # Case B3: Flush end-face with stepped coaxial cylinders (e.g. reducer output flange <-> arm body)
    if plane_matches and not distinct_axes and not clevis_groups:
        stepped_axes: list[dict[str, Any]] = []
        for ca in fa["cylinders"]:
            if ca["radius"] < 3.5:
                continue
            for cb in fb["cylinders"]:
                if cb["radius"] < 3.5:
                    continue
                if abs(float(np.dot(ca["axis"], cb["axis"]))) < _COS_1DEG:
                    continue
                offset = _axis_offset(ca["origin"], ca["axis"], cb["origin"])
                if offset > _COAXIAL_DIST_TOL:
                    continue
                cb_lo = float(np.dot(cb["center"] - ca["origin"], ca["axis"])) - 0.5 * (cb["z_max"] - cb["z_min"])
                cb_hi = float(np.dot(cb["center"] - ca["origin"], ca["axis"])) + 0.5 * (cb["z_max"] - cb["z_min"])
                ov_lo = max(ca["z_min"], cb_lo)
                ov_hi = min(ca["z_max"], cb_hi)
                ax_gap = max(0.0, ov_lo - ov_hi)
                if ax_gap > 12.0:
                    continue
                axial_pl = [p for p in plane_matches if abs(float(np.dot(p["normal"], ca["axis"]))) >= _COS_2DEG]
                if not axial_pl:
                    continue
                top_pl = max(axial_pl, key=lambda x: x["area"])
                pl_proj = float(np.dot(top_pl["origin"] - ca["origin"], ca["axis"]))
                pl_origin = ca["origin"] + ca["axis"] * pl_proj
                entry_s = {
                    "face_a": ca["face_index"],
                    "face_b": cb["face_index"],
                    "plane_a": top_pl["face_a"],
                    "plane_b": top_pl["face_b"],
                    "plane_gap_mm": top_pl["gap_mm"],
                    "axis": ca["axis"],
                    "origin": pl_origin,
                    "axis_offset_mm": round(offset, 5),
                    "radial_gap_mm": round(abs(ca["radius"] - cb["radius"]), 5),
                    "area": min(ca["area"], cb["area"]) + top_pl["area"],
                }
                if not any(
                    abs(float(np.dot(entry_s["axis"], k["axis"]))) >= _COS_1DEG
                    and _axis_offset(k["origin"], k["axis"], entry_s["origin"]) <= 1.5
                    for k in stepped_axes
                ):
                    stepped_axes.append(entry_s)
        if len(stepped_axes) >= 2:
            return {
                "a": fa["key"],
                "b": fb["key"],
                "kind": "rigid",
                "label": f"固定连接 ({len(stepped_axes)} 处同轴基准)",
                "status": "inferred",
                "source": "inferred",
                "fit_type": "multi_coaxial",
                "confidence": 0.92,
                "evidence": [
                    {"kind": "coaxial", "face_a": s["face_a"], "face_b": s["face_b"], "axis_offset_mm": s["axis_offset_mm"]}
                    for s in stepped_axes[:4]
                ],
            }
        if len(stepped_axes) == 1:
            s0 = stepped_axes[0]
            return {
                "a": fa["key"],
                "b": fb["key"],
                "kind": "revolute",
                "label": "转动副 (同轴端面配合，待确认是否锁死)",
                "origin": [round(float(x), 6) for x in s0["origin"]],
                "axis": [round(float(x), 6) for x in s0["axis"]],
                "status": "inferred",
                "source": "inferred",
                "fit_type": "stepped_coaxial",
                "confidence": 0.72,
                "ambiguous_kinds": ["revolute", "rigid"],
                "ambiguity": "两零件同轴且端面贴合，无穿通螺钉孔：可能是旋转关节，也可能是螺钉未建模的固定法兰",
                "evidence": [
                    {"kind": "coaxial", "face_a": s0["face_a"], "face_b": s0["face_b"], "axis_offset_mm": s0["axis_offset_mm"], "radial_gap_mm": s0["radial_gap_mm"]},
                    {"kind": "coincident", "face_a": s0["plane_a"], "face_b": s0["plane_b"], "gap_mm": s0["plane_gap_mm"]},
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
            "label": "平面贴合 (待确认是否滑动)",
            "origin": [round(float(x), 6) for x in p0["origin"]],
            "axis": [round(float(x), 6) for x in p0["normal"]],
            "status": "inferred",
            "source": "inferred",
            "fit_type": "single_plane",
            "confidence": 0.68,
            "evidence": [
                {"kind": "coincident", "face_a": p0["face_a"], "face_b": p0["face_b"], "gap_mm": p0["gap_mm"]},
            ],
        }

    return None


def _opposing_planes_between(
    fa: dict[str, Any],
    fb: dict[str, Any],
    *,
    max_gap: float = _GUIDE_PLANE_GAP_TOL,
) -> list[dict[str, Any]]:
    """Find opposing parallel planar face pairs between two parts within `max_gap` (mm) with 2D overlap."""
    if not _boxes_near(fa["box"], fb["box"], pad=max_gap + 0.5):
        return []
    matches: list[dict[str, Any]] = []
    for pa in fa["planes"]:
        for pb in fb["planes"]:
            if not _boxes_near(pa["box"], pb["box"], pad=max_gap + 0.3):
                continue
            dot = float(np.dot(pa["normal"], pb["normal"]))
            if dot > -_COS_1DEG:
                continue
            # Signed gap along pa's outward normal: positive means pb sits in front of pa (not deep overlap)
            signed_gap = float(np.dot(pb["center"] - pa["origin"], pa["normal"]))
            if signed_gap < -0.15 or signed_gap > max_gap:
                continue
            gap = max(0.0, signed_gap)
            if not _plane_2d_overlap(pa, pb):
                continue
            matches.append(
                {
                    "host": fa["key"],
                    "mover": fb["key"],
                    "face_a": pa["face_index"],
                    "face_b": pb["face_index"],
                    "normal": pa["normal"],
                    "origin": 0.5 * (pa["center"] + pb["center"]),
                    "gap_mm": round(gap, 5),
                    "area": min(pa["area"], pb["area"]),
                    "host_corners": pa["corners"],
                    "mover_corners": pb["corners"],
                }
            )
    return matches


def _infer_cluster_clearance_guides(
    features: dict[str, dict[str, Any]],
    joints: list[dict[str, Any]],
    grounded: list[str],
) -> list[dict[str, Any]]:
    """Infer clearance-guided slider joints between a rigid frame/rail cluster and a moving part.

    Handles both multi-face orthogonal channels (gap <= 1.5 mm) and bilateral flanking guide rails
    (e.g. separate left/right rails mounted to a frame with nominal 0.1~1.5 mm clearance per side).
    """
    if not grounded:
        return joints
    dsu = _DSU()
    for g in grounded:
        dsu.union(g, grounded[0])
    for j in joints:
        if j.get("kind") == "rigid":
            dsu.union(j["a"], j["b"])

    clusters: dict[str, list[str]] = {}
    for k in sorted(features):
        clusters.setdefault(dsu.find(k), []).append(k)

    # Track pairs (mover, cluster_root) already constrained by a kinematic or rigid joint (other than weak planar)
    strong_kinds = {"rigid", "revolute", "cylindrical", "ball", "slider"}
    constrained: set[tuple[str, str]] = set()
    for j in joints:
        if j.get("kind") in strong_kinds:
            ca, cb = dsu.find(j["a"]), dsu.find(j["b"])
            if ca != cb:
                constrained.add((j["a"], cb))
                constrained.add((j["b"], ca))

    ground_root = dsu.find(grounded[0])
    new_sliders: list[dict[str, Any]] = []
    drop_planar_for: set[tuple[str, str]] = set()

    # Evaluate moving parts against every multi-part or grounded rigid cluster (prefer grounded cluster first)
    ordered_roots = sorted(clusters.keys(), key=lambda r: (0 if r == ground_root else 1, -len(clusters[r]), r))
    for c_root in ordered_roots:
        members = clusters[c_root]
        if c_root != ground_root and len(members) < 2:
            continue
        member_set = set(members)
        for mover in sorted(features):
            if mover in member_set or (mover, c_root) in constrained:
                continue
            fm = features[mover]
            all_planes: list[dict[str, Any]] = []
            for host in members:
                all_planes.extend(_opposing_planes_between(features[host], fm, max_gap=_GUIDE_PLANE_GAP_TOL))
            if not all_planes:
                continue

            # 1. Check for 2+ non-parallel plane normals across the rigid cluster -> exact cross-product slide axis
            distinct: list[dict[str, Any]] = []
            for p in sorted(all_planes, key=lambda x: (x["gap_mm"] > _PLANE_GAP_TOL, -x["area"])):
                if all(abs(float(np.dot(p["normal"], q["normal"]))) < 0.94 for q in distinct):
                    distinct.append(p)

            if len(distinct) == 2:
                p0, p1 = distinct[0], distinct[1]
                slide_axis = _unit(np.cross(p0["normal"], p1["normal"]))
                if slide_axis is not None:
                    max_g = max(p0["gap_mm"], p1["gap_mm"])
                    is_clr = max_g > _PLANE_GAP_TOL
                    b = fm["box"]
                    m_center = [round(0.5 * (b[0] + b[3]), 6), round(0.5 * (b[1] + b[4]), 6), round(0.5 * (b[2] + b[5]), 6)]
                    new_sliders.append(
                        {
                            "a": p0["host"],
                            "b": mover,
                            "kind": "slider",
                            "label": "移动副 (间隙双导轨面)" if is_clr else "移动副 (跨件双导轨面)",
                            "origin": m_center,
                            "axis": [round(float(x), 6) for x in slide_axis],
                            "status": "inferred",
                            "source": "inferred",
                            "fit_type": "clearance_guide" if is_clr else "contact",
                            "confidence": 0.80 if is_clr else 0.85,
                            "evidence": [
                                {
                                    "kind": "clearance_guide" if p["gap_mm"] > _PLANE_GAP_TOL else "coincident",
                                    "host": p["host"],
                                    "face_a": p["face_a"],
                                    "face_b": p["face_b"],
                                    "gap_mm": p["gap_mm"],
                                }
                                for p in (p0, p1)
                            ],
                        }
                    )
                    constrained.add((mover, c_root))
                    drop_planar_for.add((mover, c_root))
                    continue

            # 2. Check for bilateral opposing parallel walls (+n and -n flanking mover, e.g. left & right guide rails)
            bilateral_pair: tuple[dict[str, Any], dict[str, Any]] | None = None
            sorted_pl = sorted(all_planes, key=lambda x: (-x["area"], x["gap_mm"]))
            for idx_a, pa in enumerate(sorted_pl):
                for pb in sorted_pl[idx_a + 1 :]:
                    if float(np.dot(pa["normal"], pb["normal"])) < -0.94:
                        bilateral_pair = (pa, pb)
                        break
                if bilateral_pair is not None:
                    break
            if bilateral_pair is not None:
                pa, pb = bilateral_pair
                n_wall = pa["normal"]
                ref = np.zeros(3)
                ref[int(np.argmin(np.abs(n_wall)))] = 1.0
                u_ax = _unit(np.cross(n_wall, ref))
                if u_ax is not None:
                    v_ax = np.cross(n_wall, u_ax)
                    # Determine the elongated longitudinal rail direction from the host guide wall faces
                    pts_2d_list = []
                    for corners in (pa["host_corners"], pb["host_corners"]):
                        pts_2d_list.append(np.column_stack([corners @ u_ax, corners @ v_ax]))
                    pts_2d = np.vstack(pts_2d_list)
                    pts_centered = pts_2d - np.mean(pts_2d, axis=0)
                    _, svals_2d, vt_2d = np.linalg.svd(pts_centered, full_matrices=False)
                    # Project onto principal axes to measure true rail length vs rail height
                    proj_l = pts_centered @ vt_2d[0]
                    proj_s = pts_centered @ vt_2d[1]
                    span_l = float(np.max(proj_l) - np.min(proj_l))
                    span_s = max(1e-6, float(np.max(proj_s) - np.min(proj_s)))
                    if span_l / span_s >= 1.5:
                        slide_vec = vt_2d[0, 0] * u_ax + vt_2d[0, 1] * v_ax
                        slide_axis = _unit(slide_vec)
                        if slide_axis is not None:
                            # Canonicalize axis sign (+largest component positive)
                            dom = int(np.argmax(np.abs(slide_axis)))
                            if slide_axis[dom] < 0:
                                slide_axis = -slide_axis
                            b = fm["box"]
                            m_center = [
                                round(0.5 * (b[0] + b[3]), 6),
                                round(0.5 * (b[1] + b[4]), 6),
                                round(0.5 * (b[2] + b[5]), 6),
                            ]
                            new_sliders.append(
                                {
                                    "a": pa["host"],
                                    "b": mover,
                                    "kind": "slider",
                                    "label": "移动副 (双侧间隙导轨)",
                                    "origin": m_center,
                                    "axis": [round(float(x), 6) for x in slide_axis],
                                    "status": "inferred",
                                    "source": "inferred",
                                    "fit_type": "clearance_guide",
                                    "confidence": 0.76,
                                    "ambiguity": "由双侧平行导轨间隙面推断移动副，请核对导向轴线与行程限位",
                                    "evidence": [
                                        {
                                            "kind": "clearance_guide",
                                            "host": p["host"],
                                            "face_a": p["face_a"],
                                            "face_b": p["face_b"],
                                            "gap_mm": p["gap_mm"],
                                        }
                                        for p in (pa, pb)
                                    ],
                                }
                            )
                            constrained.add((mover, c_root))
                            drop_planar_for.add((mover, c_root))

    if not new_sliders:
        return joints

    kept = [
        j
        for j in joints
        if not (
            j.get("kind") == "planar"
            and ((j["a"], dsu.find(j["b"])) in drop_planar_for or (j["b"], dsu.find(j["a"])) in drop_planar_for)
        )
    ]
    kept.extend(new_sliders)
    return kept


def _summarize_repeated_mechanisms(
    features: dict[str, dict[str, Any]],
    joints: list[dict[str, Any]],
    grounded: list[str],
) -> list[dict[str, Any]]:
    """Group topologically and geometrically isomorphic non-ground sub-mechanisms (name-agnostic)."""
    if not grounded:
        return []
    dsu = _DSU()
    for g in grounded:
        dsu.union(g, grounded[0])
    for j in joints:
        if j.get("kind") == "rigid":
            dsu.union(j["a"], j["b"])
    ground_root = dsu.find(grounded[0])
    ground_set = {k for k in features if dsu.find(k) == ground_root}

    # Build connected components of non-ground parts via all joints connecting two non-ground parts
    m_dsu = _DSU()
    moving_parts = sorted(k for k in features if k not in ground_set)
    for k in moving_parts:
        m_dsu.find(k)
    for j in joints:
        a, b = j["a"], j["b"]
        if a not in ground_set and b not in ground_set:
            m_dsu.union(a, b)

    comp_parts: dict[str, list[str]] = {}
    for k in moving_parts:
        comp_parts.setdefault(m_dsu.find(k), []).append(k)

    sig_groups: dict[tuple, list[dict[str, Any]]] = {}
    for _root_k, parts in sorted(comp_parts.items()):
        part_set = set(parts)
        comp_joints = [j for j in joints if j["a"] in part_set or j["b"] in part_set]
        if not comp_joints:
            continue
        kind_counts: dict[str, int] = {}
        for j in comp_joints:
            jk = str(j.get("kind") or "")
            kind_counts[jk] = kind_counts.get(jk, 0) + 1
        # Quantized volume signature (~5% buckets) to verify geometric isomorphism without names
        vols = tuple(sorted(round(float(features[k]["volume"]), -1) for k in parts))
        sig = (len(parts), tuple(sorted(kind_counts.items())), vols)
        # Representative grounded joint origin if available (for spatial pitch / phase inspection)
        g_joints = [
            j
            for j in comp_joints
            if j.get("origin") and (j["a"] in ground_set or j["b"] in ground_set) and j.get("kind") != "rigid"
        ]
        rep_origin = g_joints[0]["origin"] if g_joints else None
        sig_groups.setdefault(sig, []).append(
            {
                "parts": sorted(parts),
                "joint_count": len(comp_joints),
                "joint_kinds": kind_counts,
                "primary_origin": rep_origin,
            }
        )

    out: list[dict[str, Any]] = []
    for sig, insts in sorted(sig_groups.items(), key=lambda kv: (-len(kv[1]), -kv[0][0])):
        if len(insts) < 2:
            continue
        out.append(
            {
                "count": len(insts),
                "part_count_each": sig[0],
                "joint_kinds": dict(sig[1]),
                "instances": insts,
                "note": (
                    f"检测到 {len(insts)} 组几何与拓扑同构的独立子机构；"
                    "单个静态 STEP 快照无法唯一确定各组间的驱动方式、转向或相位同步规律，需结合设计依据确认。"
                ),
            }
        )
    return out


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
            cand.setdefault("source", "inferred")
            cand.setdefault("fit_type", "contact")
            # Orient edge so grounded part is parent `a` when involved
            if cand["b"] in grounded and cand["a"] not in grounded:
                cand["a"], cand["b"] = cand["b"], cand["a"]
                for ev in cand.get("evidence") or []:
                    if "face_a" in ev and "face_b" in ev:
                        ev["face_a"], ev["face_b"] = ev["face_b"], ev["face_a"]
            raw_joints.append(cand)

    raw_joints = _infer_cluster_clearance_guides(features, raw_joints, grounded)
    # Unguided single-plane flush contacts default to rigid fastening (0 DOF) rather than 3-DOF floating pucks
    for j in raw_joints:
        if j.get("kind") == "planar" and j.get("fit_type") == "single_plane":
            j["kind"] = "rigid"
            j["label"] = "固定连接 (平面贴合)"
            j["confidence"] = 0.76
    raw_joints.sort(key=lambda j: (-float(j.get("confidence", 0.0)), j["a"], j["b"]))
    raw_joints, redundant = _prune_redundant(
        raw_joints,
        grounded,
        {k: f["volume"] for k, f in features.items()},
        features=features,
    )
    repeated = _summarize_repeated_mechanisms(features, raw_joints, grounded)
    ambiguous_cnt = sum(1 for j in raw_joints if j.get("ambiguity") or j.get("ambiguous_kinds"))

    return {
        "grounded": grounded,
        "joints": raw_joints,
        "redundant_candidates": redundant,
        "repeated_mechanisms": repeated,
        "constraints": [],
        "summary": {
            "parts": len(keys),
            "contacts": len(raw_joints),
            "redundant": len(redundant),
            "ambiguous": ambiguous_cnt,
            "repeated_groups": len(repeated),
            "grounded_reason": f"最低支承底面 (Z={ground_feat['min_z']:.2f} mm, 支承面积 {ground_feat['downward_area']:.1f} mm²)",
        },
    }


_COS_1P5DEG = float(np.cos(np.radians(1.5)))


class _DSU:
    def __init__(self) -> None:
        self.p: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: str, b: str) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        self.p[ra] = rb
        return True


def _prune_redundant(
    joints: list[dict[str, Any]],
    grounded: list[str],
    volumes: dict[str, float],
    *,
    features: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Eliminate physical over-constraints, fastener spin DOFs, and coaxial/rigid cycles purely by geometry."""
    redundant: list[dict[str, Any]] = []
    all_parts = set(volumes) | set(grounded) | {k for j in joints for k in (j["a"], j["b"])}
    total_parts = len(all_parts)

    # 0a. Bolt-circle / fastener pattern: >=3 equal-volume parallel leaf pins on the same mounting plane -> rigid
    deg_count: dict[str, int] = {}
    for j in joints:
        deg_count[j["a"]] = deg_count.get(j["a"], 0) + 1
        deg_count[j["b"]] = deg_count.get(j["b"], 0) + 1

    leaf_coax: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for j in joints:
        if j.get("kind") not in ("revolute", "cylindrical") or not j.get("axis") or not j.get("origin"):
            continue
        da, db = deg_count.get(j["a"], 0), deg_count.get(j["b"], 0)
        if da == 1 and db > 1 and j["a"] not in grounded:
            leaf_coax.setdefault(j["b"], []).append((j["a"], j))
        elif db == 1 and da > 1 and j["b"] not in grounded:
            leaf_coax.setdefault(j["a"], []).append((j["b"], j))

    for host, items in leaf_coax.items():
        if len(items) < 2:
            continue
        host_vol = max(1e-6, volumes.get(host, 0.0))
        buckets: list[list[tuple[str, dict[str, Any]]]] = []
        for l_key, j_edge in items:
            ax = np.asarray(j_edge["axis"], float)
            og = np.asarray(j_edge["origin"], float)
            lv = volumes.get(l_key, 0.0)
            placed = False
            for bkt in buckets:
                k0, j0 = bkt[0]
                ax0 = np.asarray(j0["axis"], float)
                og0 = np.asarray(j0["origin"], float)
                v0 = max(1e-6, volumes.get(k0, 0.0))
                if (
                    abs(float(np.dot(ax, ax0))) >= _COS_1P5DEG
                    and abs(float(np.dot(og - og0, ax0))) <= 3.5
                    and 0.8 <= (lv / v0) <= 1.25
                ):
                    bkt.append((l_key, j_edge))
                    placed = True
                    break
            if not placed:
                buckets.append([(l_key, j_edge)])
        for bkt in buckets:
            sample_vol = volumes.get(bkt[0][0], 0.0)
            if len(bkt) >= 3 or (len(bkt) >= 2 and total_parts >= 10 and sample_vol < 0.05 * host_vol):
                for _lk, je in bkt:
                    je["kind"] = "rigid"
                    je["label"] = "固定连接 (紧固件阵列)"
                    je.pop("limits", None)
                    je.pop("ambiguity", None)
                    je.pop("ambiguous_kinds", None)
                    je["confidence"] = 0.88

    # 1. Coaxial connected components: break coaxial loops AND collapse multi-part coaxial stacks (A - Pin/Reducer - B)
    axial = [j for j in joints if j.get("kind") in ("revolute", "cylindrical") and j.get("axis") and j.get("origin")]
    line_groups: list[list[dict[str, Any]]] = []
    for j in axial:
        ax = np.asarray(j["axis"], float)
        og = np.asarray(j["origin"], float)
        for g in line_groups:
            g_ax = np.asarray(g[0]["axis"], float)
            g_og = np.asarray(g[0]["origin"], float)
            if abs(float(np.dot(ax, g_ax))) >= _COS_1P5DEG and _axis_offset(g_og, g_ax, og) <= 1.5:
                g.append(j)
                break
        else:
            line_groups.append([j])

    # Pre-compute upstream graph distance from grounded base so coaxial series stacks pin to upstream carrier
    adj_all: dict[str, set[str]] = {}
    for j in joints:
        adj_all.setdefault(j["a"], set()).add(j["b"])
        adj_all.setdefault(j["b"], set()).add(j["a"])
    dist_ground: dict[str, int] = {g: 0 for g in grounded}
    bfs_q = list(grounded)
    while bfs_q:
        cur = bfs_q.pop(0)
        for nb in adj_all.get(cur, ()):
            if nb not in dist_ground:
                dist_ground[nb] = dist_ground[cur] + 1
                bfs_q.append(nb)

    drop: set[int] = set()
    for g in line_groups:
        # Split collinear line group into graph-connected components (e.g. separate J4 and J6 on same line!)
        comp_dsu = _DSU()
        for j in g:
            comp_dsu.union(j["a"], j["b"])
        comps: dict[str, list[dict[str, Any]]] = {}
        for j in g:
            comps.setdefault(comp_dsu.find(j["a"]), []).append(j)

        for comp_edges in comps.values():
            members = {k for j in comp_edges for k in (j["a"], j["b"])}
            if len(members) < 3:
                continue
            tree_dsu = _DSU()
            kept: list[dict[str, Any]] = []
            # Prefer direct pin/bore contact over stepped end-face when breaking coaxial triangles
            for j in sorted(
                comp_edges,
                key=lambda e: (e.get("fit_type") == "stepped_coaxial", -float(e.get("confidence", 0.0))),
            ):
                if tree_dsu.union(j["a"], j["b"]):
                    kept.append(j)
                else:
                    drop.add(id(j))
                    redundant.append(dict(j, redundant_reason="同一轴线上的重复转动关系（形成闭环）"))

            # First break coaxial closed loops in this connected component
            joints_tmp = [e for e in comp_edges if id(e) not in drop]
            # Pin axisymmetric dead-end caps/bolts hanging off multi-connection carriers BEFORE series-stack collapse
            if features is not None and total_parts >= 6:
                cur_deg: dict[str, int] = {}
                for je in joints:
                    if id(je) not in drop:
                        cur_deg[je["a"]] = cur_deg.get(je["a"], 0) + 1
                        cur_deg[je["b"]] = cur_deg.get(je["b"], 0) + 1
                for e in kept:
                    if e.get("kind") != "revolute" or not e.get("origin") or not e.get("axis"):
                        continue
                    da, db = cur_deg.get(e["a"], 0), cur_deg.get(e["b"], 0)
                    if da == 1 and db >= 2 and e["a"] not in grounded:
                        leaf, host = e["a"], e["b"]
                    elif db == 1 and da >= 2 and e["b"] not in grounded:
                        leaf, host = e["b"], e["a"]
                    else:
                        continue
                    com = (features.get(leaf) or {}).get("com")
                    if com is None or _axis_offset(np.asarray(e["origin"], float), np.asarray(e["axis"], float), com) > 1.5:
                        continue
                    lv, hv = volumes.get(leaf, 0.0), max(1e-6, volumes.get(host, 0.0))
                    has_twin = sum(1 for ok, ov in volumes.items() if ok != leaf and 0.9 <= (ov / max(1e-6, lv)) <= 1.1) >= 1
                    if lv <= 1.25 * hv or has_twin or e.get("fit_type") == "stepped_coaxial":
                        e["kind"] = "rigid"
                        e["label"] = "固定连接 (同轴紧固件/端盖，可改为转动副)"
                        e.pop("limits", None)
                        e["confidence"] = 0.79
                        e["ambiguous_kinds"] = ["rigid", "revolute"]
                        e["ambiguity"] = "末端轴对称紧固件/端盖/电机壳默认按固定处理；若为旋转轮盘可切换为转动副"
            del joints_tmp

            # Collapse local coaxial series stack (e.g. Housing - Pin/Bearing/Reducer - Arm) to 1 clean rotational DOF
            ref_ax = np.asarray(kept[0]["axis"], float)
            ref_og = np.asarray(kept[0]["origin"], float)
            active_kept = [e for e in kept if e.get("kind") != "rigid"]
            if len(active_kept) >= 2:
                deg_k: dict[str, list[dict[str, Any]]] = {}
                for e in active_kept:
                    deg_k.setdefault(e["a"], []).append(e)
                    deg_k.setdefault(e["b"], []).append(e)
                # Intermediate nodes (degree >= 2 among remaining active coaxial edges) act as pins/sleeves/reducers
                mids = sorted(
                    (k for k, es in deg_k.items() if len(es) >= 2),
                    key=lambda k: volumes.get(k, 0.0),
                )
                for mid in mids:
                    active_edges = [e for e in deg_k[mid] if e.get("kind") != "rigid"]
                    if len(active_edges) < 2:
                        continue
                    e_projs = [float(np.dot(np.asarray(e["origin"], float) - ref_og, ref_ax)) for e in active_edges]
                    if (max(e_projs) - min(e_projs)) > 80.0:
                        continue

                    def _carrier_rank(e: dict[str, Any], _m: str = mid) -> tuple[int, int, float]:
                        other = e["b"] if e["a"] == _m else e["a"]
                        return (
                            1 if other in grounded else 0,
                            -dist_ground.get(other, 999),
                            volumes.get(other, 0.0),
                        )

                    host_edge = max(active_edges, key=_carrier_rank)
                    host_edge["kind"] = "rigid"
                    host_edge["label"] = "固定连接 (同轴中间体随基座件，可改为转动副)"
                    host_edge.pop("limits", None)
                    host_edge["confidence"] = round(min(float(host_edge.get("confidence", 0.8)), 0.74), 3)
                    host_edge["ambiguous_kinds"] = ["rigid", "revolute"]
                    host_edge["ambiguity"] = "同轴串联中间体（销轴/轴承/减速器壳）默认与上游件固定，保留单一主旋转自由度"

    joints = [j for j in joints if id(j) not in drop]

    # Also pin any remaining 2-node coaxial revolute dead-end axisymmetric caps/bolts on multi-part (>=6) assemblies
    if features is not None and total_parts >= 6:
        rem_deg: dict[str, int] = {}
        for je in joints:
            rem_deg[je["a"]] = rem_deg.get(je["a"], 0) + 1
            rem_deg[je["b"]] = rem_deg.get(je["b"], 0) + 1
        for e in joints:
            if e.get("kind") != "revolute" or not e.get("origin") or not e.get("axis"):
                continue
            da, db = rem_deg.get(e["a"], 0), rem_deg.get(e["b"], 0)
            if da == 1 and db >= 2 and e["a"] not in grounded:
                leaf, host = e["a"], e["b"]
            elif db == 1 and da >= 2 and e["b"] not in grounded:
                leaf, host = e["b"], e["a"]
            else:
                continue
            com = (features.get(leaf) or {}).get("com")
            if com is None or _axis_offset(np.asarray(e["origin"], float), np.asarray(e["axis"], float), com) > 1.5:
                continue
            lv, hv = volumes.get(leaf, 0.0), max(1e-6, volumes.get(host, 0.0))
            has_twin = sum(1 for ok, ov in volumes.items() if ok != leaf and 0.9 <= (ov / max(1e-6, lv)) <= 1.1) >= 1
            if lv <= 1.25 * hv or has_twin or e.get("fit_type") == "stepped_coaxial":
                e["kind"] = "rigid"
                e["label"] = "固定连接 (同轴紧固件/端盖，可改为转动副)"
                e.pop("limits", None)
                e["confidence"] = 0.79
                e["ambiguous_kinds"] = ["rigid", "revolute"]
                e["ambiguity"] = "末端轴对称紧固件/端盖/电机壳默认按固定处理；若为旋转轮盘可切换为转动副"

    # 2. Rigid-cluster cycle pruning & through-fastener bridge collapse (guarantees 0 rigid-loop over-constraints)
    changed = True
    while changed:
        changed = False
        r_dsu = _DSU()
        for k in grounded:
            r_dsu.union(k, grounded[0])
        next_joints: list[dict[str, Any]] = []
        for j in joints:
            if j.get("kind") == "rigid":
                if r_dsu.union(j["a"], j["b"]):
                    next_joints.append(j)
                else:
                    redundant.append(dict(j, redundant_reason="同一固定组内的重复刚性连接"))
                    changed = True
            else:
                next_joints.append(j)

        filtered: list[dict[str, Any]] = []
        for j in next_joints:
            if j.get("kind") != "rigid" and r_dsu.find(j["a"]) == r_dsu.find(j["b"]):
                redundant.append(dict(j, redundant_reason="两端零件已固定为同一刚体，运动副被锁死"))
                changed = True
            else:
                filtered.append(j)
        joints = filtered

        # Collapse degree-2 coaxial through-fasteners whose two neighbors belong to the SAME rigid cluster
        inc: dict[str, list[dict[str, Any]]] = {}
        for j in joints:
            inc.setdefault(j["a"], []).append(j)
            inc.setdefault(j["b"], []).append(j)
        bridge_drop: set[int] = set()
        for part_k, es in inc.items():
            if len(es) != 2 or part_k in grounded:
                continue
            e0, e1 = es[0], es[1]
            if e0.get("kind") not in ("revolute", "cylindrical") or e1.get("kind") not in ("revolute", "cylindrical"):
                continue
            if not (e0.get("axis") and e1.get("axis") and e0.get("origin") and e1.get("origin")):
                continue
            ax0, ax1 = np.asarray(e0["axis"], float), np.asarray(e1["axis"], float)
            og0, og1 = np.asarray(e0["origin"], float), np.asarray(e1["origin"], float)
            if abs(float(np.dot(ax0, ax1))) < _COS_1P5DEG or _axis_offset(og0, ax0, og1) > 1.5:
                continue
            n0 = e0["b"] if e0["a"] == part_k else e0["a"]
            n1 = e1["b"] if e1["a"] == part_k else e1["a"]
            if r_dsu.find(n0) == r_dsu.find(n1):
                e0["kind"] = "rigid"
                e0["label"] = "固定连接 (穿通紧固件)"
                e0.pop("limits", None)
                e0.pop("ambiguity", None)
                e0.pop("ambiguous_kinds", None)
                e0["confidence"] = 0.90
                bridge_drop.add(id(e1))
                redundant.append(dict(e1, redundant_reason="穿通同一刚体组件的紧固件冗余闭环边"))
                changed = True
        if bridge_drop:
            joints = [j for j in joints if id(j) not in bridge_drop]

    # 3. Repeated guides: one moving cluster joined to the same host cluster by several parallel same-kind joints
    dsu = _DSU()
    for k in grounded:
        dsu.union(k, grounded[0])
    for j in joints:
        if j.get("kind") == "rigid":
            dsu.union(j["a"], j["b"])
    seen: list[tuple[str, str, str, np.ndarray | None]] = []
    out: list[dict[str, Any]] = []
    for j in joints:
        kind = j.get("kind")
        if kind == "rigid":
            out.append(j)
            continue
        ca, cb = dsu.find(j["a"]), dsu.find(j["b"])
        ax = np.asarray(j["axis"], float) if j.get("axis") else None
        dup = False
        for c1, c2, s_kind, s_ax in seen:
            if ((ca == c1 and cb == c2) or (ca == c2 and cb == c1)) and kind == s_kind:
                if ax is None or s_ax is None or abs(float(np.dot(ax, s_ax))) >= _COS_1P5DEG:
                    dup = True
        if dup:
            redundant.append(dict(j, redundant_reason="同一运动组与同一支撑组之间的重复平行导向"))
            continue
        seen.append((ca, cb, kind, ax))
        out.append(j)
    return out, redundant
