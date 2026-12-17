"""Read the exact indexed shapes of a revision and measure their minimum distance.
Indices address ordered sub-compounds stored by the worker, never tessellation edges.
"""

import math
from pathlib import Path

import numpy as np
from OCP.BinTools import BinTools
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Line, GeomAbs_Plane
from OCP.gp import gp_Trsf
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Iterator, TopoDS_Shape
from scipy.spatial import cKDTree


def children(shape):
    it = TopoDS_Iterator(shape)
    while it.More():
        yield it.Value()
        it.Next()


def _faces_with_points(shape: TopoDS_Shape) -> tuple[list[TopoDS_Shape], np.ndarray, np.ndarray]:
    faces: list[TopoDS_Shape] = []
    pts_list: list[np.ndarray] = []
    owners_list: list[np.ndarray] = []
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    needs_mesh = False
    while exp.More():
        face = TopoDS.Face(exp.Current())
        faces.append(face)
        loc = TopLoc_Location()
        if BRep_Tool.Triangulation_s(face, loc) is None:
            needs_mesh = True
        exp.Next()
    if needs_mesh and faces:
        BRepMesh_IncrementalMesh(shape, 0.25, False, 0.35, True)
    for idx, face in enumerate(faces):
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None or tri.NbNodes() == 0:
            continue
        tr = loc.Transformation()
        n = tri.NbNodes()
        step = max(1, n // 400)
        coords = [tri.Node(i).Transformed(tr).Coord() for i in range(1, n + 1, step)]
        if coords:
            arr = np.asarray(coords, dtype=np.float64)
            pts_list.append(arr)
            owners_list.append(np.full(len(arr), idx, dtype=np.int32))
    if not pts_list:
        return faces, np.empty((0, 3)), np.empty((0,), dtype=np.int32)
    return faces, np.vstack(pts_list), np.concatenate(owners_list)


def minimum_distance_shapes(shape1: TopoDS_Shape, shape2: TopoDS_Shape) -> dict:
    """Compute exact B-Rep minimum distance with KD-Tree face-pair cross-check for complex surfaces."""
    solver = BRepExtrema_DistShapeShape(shape1, shape2)
    if not solver.IsDone() or solver.NbSolution() < 1:
        raise ValueError("未找到最短距离")
    best_dist = float(solver.Value())
    best_pts = [list(solver.PointOnShape1(1).Coord()), list(solver.PointOnShape2(1).Coord())]

    # Cross-check multi-face or curved shapes where whole-shape extrema may settle in a local minimum.
    if best_dist > 1e-5:
        f1, p1, o1 = _faces_with_points(shape1)
        f2, p2, o2 = _faces_with_points(shape2)
        if len(p1) > 0 and len(p2) > 0 and (len(f1) > 1 or len(f2) > 1):
            dists, idxs = cKDTree(p2).query(p1, k=1)
            if float(np.min(dists)) < best_dist + 1.0:
                order = np.argsort(dists)
                seen: set[tuple[int, int]] = set()
                for k in order:
                    pair = (int(o1[k]), int(o2[idxs[k]]))
                    if pair in seen:
                        continue
                    seen.add(pair)
                    sub = BRepExtrema_DistShapeShape(f1[pair[0]], f2[pair[1]])
                    if sub.IsDone() and sub.NbSolution() >= 1:
                        d = float(sub.Value())
                        if d < best_dist - 1e-6:
                            best_dist = d
                            best_pts = [
                                list(sub.PointOnShape1(1).Coord()),
                                list(sub.PointOnShape2(1).Coord()),
                            ]
                    if len(seen) >= 8:
                        break

    return {"distance": best_dist, "points": best_pts}


def transform_shape(shape: TopoDS_Shape, flat_matrix: list[float] | None) -> tuple[TopoDS_Shape, bool]:
    """Apply a row-major 4x4 rigid transform to an OCCT shape; returns (shape, did_move)."""
    if flat_matrix is None:
        return shape, False
    m = np.asarray(flat_matrix, dtype=np.float64).reshape(4, 4)
    if np.allclose(m, np.eye(4), atol=1e-7):
        return shape, False
    trsf = gp_Trsf()
    trsf.SetValues(
        float(m[0, 0]),
        float(m[0, 1]),
        float(m[0, 2]),
        float(m[0, 3]),
        float(m[1, 0]),
        float(m[1, 1]),
        float(m[1, 2]),
        float(m[1, 3]),
        float(m[2, 0]),
        float(m[2, 1]),
        float(m[2, 2]),
        float(m[2, 3]),
    )
    return BRepBuilderAPI_Transform(shape, trsf, True).Shape(), True


def resolve(refs: list[tuple[Path, str, int]], transforms: list[list[float] | None] | None = None):
    if transforms is not None and len(transforms) != len(refs):
        raise ValueError("transforms 长度必须与 refs 一致")
    cache = {}
    targets = []
    for i, (path, kind, index) in enumerate(refs):
        if path not in cache:
            shape = TopoDS_Shape()
            if (
                not path.is_file()
                or path.is_symlink()
                or not BinTools.Read_s(shape, str(path))
                or shape.IsNull()
            ):
                raise ValueError("无法读取几何")
            cache[path] = list(children(shape))
        groups = cache[path]
        if kind == "part":
            target = groups[0]
        else:
            group = groups[{"vertex": 1, "edge": 2, "face": 3, "solid": 4}[kind]]
            target = list(children(group))[index]
        if transforms is not None and transforms[i] is not None:
            target, _ = transform_shape(target, transforms[i])
        targets.append(target)
    return targets


def minimum_distance(refs, transforms=None):
    s1, s2 = resolve(refs, transforms=transforms)
    return minimum_distance_shapes(s1, s2)


def _extract_axis(shape: TopoDS_Shape) -> tuple[np.ndarray, np.ndarray]:
    if shape.ShapeType() == TopAbs_FACE:
        surf = BRepAdaptor_Surface(TopoDS.Face(shape))
        st = surf.GetType()
        if st == GeomAbs_Cylinder:
            cyl = surf.Cylinder()
            return np.asarray(cyl.Location().Coord(), float), np.asarray(cyl.Axis().Direction().Coord(), float)
        if st == GeomAbs_Cone:
            cone = surf.Cone()
            return np.asarray(cone.Location().Coord(), float), np.asarray(cone.Axis().Direction().Coord(), float)
    elif shape.ShapeType() == TopAbs_EDGE:
        curve = BRepAdaptor_Curve(TopoDS.Edge(shape))
        if curve.GetType() == GeomAbs_Circle:
            circ = curve.Circle()
            return np.asarray(circ.Location().Coord(), float), np.asarray(circ.Axis().Direction().Coord(), float)
    raise ValueError("轴心距测量需要两个圆柱面、圆锥面或圆边")


def _extract_direction(shape: TopoDS_Shape) -> tuple[str, np.ndarray]:
    if shape.ShapeType() == TopAbs_FACE:
        surf = BRepAdaptor_Surface(TopoDS.Face(shape))
        st = surf.GetType()
        if st == GeomAbs_Plane:
            pln = surf.Plane()
            return "plane", np.asarray(pln.Axis().Direction().Coord(), float)
        if st == GeomAbs_Cylinder:
            return "axis", np.asarray(surf.Cylinder().Axis().Direction().Coord(), float)
        if st == GeomAbs_Cone:
            return "axis", np.asarray(surf.Cone().Axis().Direction().Coord(), float)
    elif shape.ShapeType() == TopAbs_EDGE:
        curve = BRepAdaptor_Curve(TopoDS.Edge(shape))
        ct = curve.GetType()
        if ct == GeomAbs_Line:
            return "axis", np.asarray(curve.Line().Direction().Coord(), float)
        if ct == GeomAbs_Circle:
            return "axis", np.asarray(curve.Circle().Axis().Direction().Coord(), float)
    raise ValueError("夹角测量需要平面、圆柱/圆锥面、直线边或圆边")


def axis_distance_vectors(
    o1: np.ndarray, d1: np.ndarray, o2: np.ndarray, d2: np.ndarray
) -> tuple[float, float, list[list[float]]]:
    """Exact shortest distance, angle (deg) and closest points between two 3D axes."""
    d1 = d1 / np.linalg.norm(d1)
    d2 = d2 / np.linalg.norm(d2)
    dot = float(np.clip(abs(float(np.dot(d1, d2))), 0.0, 1.0))
    angle_deg = math.degrees(math.acos(dot))
    sep = o2 - o1
    cross = np.cross(d1, d2)
    cn = float(np.linalg.norm(cross))
    if cn < 1e-8:
        proj = float(np.dot(sep, d1))
        p1 = o1 + proj * d1
        p2 = o2
        dist = float(np.linalg.norm(p2 - p1))
    else:
        b = float(np.dot(d1, d2))
        denom = 1.0 - b * b
        e1 = float(np.dot(sep, d1))
        e2 = float(np.dot(sep, d2))
        t1 = (e1 - b * e2) / denom
        t2 = (b * e1 - e2) / denom
        p1 = o1 + t1 * d1
        p2 = o2 + t2 * d2
        dist = float(np.linalg.norm(p2 - p1))
    return dist, angle_deg, [p1.tolist(), p2.tolist()]


def axis_distance(refs, transforms=None) -> dict:
    """Compute exact 3D axis-to-axis center distance, axis angle and wall clearance."""
    if len(refs) != 2:
        raise ValueError("轴心距测量需要两个对象")
    s1, s2 = resolve(refs, transforms=transforms)
    o1, d1 = _extract_axis(s1)
    o2, d2 = _extract_axis(s2)
    dist, angle_deg, points = axis_distance_vectors(o1, d1, o2, d2)
    wall = None
    try:
        wall = minimum_distance_shapes(s1, s2)["distance"]
    except Exception:
        pass
    out = {"distance": dist, "angle_deg": angle_deg, "points": points}
    if wall is not None:
        out["wall_clearance"] = wall
    return out


def angle_between(refs, transforms=None) -> dict:
    """Compute exact angle in degrees between two planes, axes, or a plane and an axis."""
    if len(refs) != 2:
        raise ValueError("夹角测量需要两个对象")
    s1, s2 = resolve(refs, transforms=transforms)
    k1, v1 = _extract_direction(s1)
    k2, v2 = _extract_direction(s2)
    v1 = v1 / np.linalg.norm(v1)
    v2 = v2 / np.linalg.norm(v2)
    dot = float(np.clip(abs(float(np.dot(v1, v2))), 0.0, 1.0))
    raw_deg = math.degrees(math.acos(dot))
    angle_deg = 90.0 - raw_deg if k1 != k2 else raw_deg
    return {
        "angle_deg": round(angle_deg, 6),
        "supplement_deg": round(180.0 - angle_deg, 6),
    }


def enclosed_area(refs):
    """Measure one planar boundary, rejecting missing, branching and non-planar segments."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.collections import List_TopoDS_Shape
    from OCP.GProp import GProp_GProps

    if any(kind != "edge" for _, kind, _ in refs) or len(set(refs)) != len(refs):
        raise ValueError("仅支持曲线边")
    edges = List_TopoDS_Shape()
    for e in resolve(refs):
        edges.Append(e)
    build = BRepBuilderAPI_MakeWire()
    build.Add(edges)
    if not build.IsDone():
        raise ValueError("未连通")
    wire = build.Wire()
    if not wire.Closed() or sum(1 for _ in children(wire)) != len(refs):
        raise ValueError("轮廓未闭合")
    result = BRepBuilderAPI_MakeFace(wire, True)
    if not result.IsDone() or not BRepCheck_Analyzer(result.Face()).IsValid():
        raise ValueError("需要同一平面内的单个闭合轮廓")
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(result.Face(), props)
    return {"area": abs(props.Mass())}
