"""Index immutable OCCT geometry for picking and emit display meshes in mm."""

import json
import math
import os
from pathlib import Path

from OCP.BinTools import BinTools
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepGProp import BRepGProp
from OCP.GCPnts import GCPnts_TangentialDeflection
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Compound


def part_fingerprint(shape) -> dict:
    """Compute rigid-body and pose invariants for exact cross-revision regression checks."""
    surf_props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape.wrapped, surf_props)
    area = abs(float(surf_props.Mass()))
    solids = shape.solids()
    if solids:
        vol_props = GProp_GProps()
        BRepGProp.VolumeProperties_s(shape.wrapped, vol_props)
        volume = abs(float(vol_props.Mass()))
        center = [round(float(x), 6) for x in vol_props.CentreOfMass().Coord()]
        moments = sorted(abs(float(x)) for x in vol_props.PrincipalProperties().Moments())
    else:
        volume = 0.0
        center = [round(float(x), 6) for x in surf_props.CentreOfMass().Coord()]
        moments = sorted(abs(float(x)) for x in surf_props.PrincipalProperties().Moments())
    box = shape.bounding_box()
    return {
        "solids": len(solids),
        "volume": round(volume, 6),
        "area": round(area, 6),
        "center": center,
        "inertia": [round(x, 5) for x in moments],
        "bounds": [
            [round(float(x), 6) for x in box.min],
            [round(float(x), 6) for x in box.max],
        ],
    }


def classify_change(before: dict | None, after: dict | None) -> str:
    """Return 'unchanged', 'moved' (rigid displacement/flip) or 'changed' (shape modified)."""
    if not before or not after:
        return "changed"
    if before.get("solids") != after.get("solids"):
        return "changed"

    def close(a: float, b: float, atol: float, rtol: float) -> bool:
        return abs(a - b) <= max(atol, rtol * max(abs(a), abs(b)))

    if not close(before["volume"], after["volume"], 1e-4, 1e-5):
        return "changed"
    if not close(before["area"], after["area"], 1e-4, 1e-5):
        return "changed"
    for ia, ib in zip(before.get("inertia", ()), after.get("inertia", ()), strict=True):
        if not close(ia, ib, 1e-3, 1e-4):
            return "changed"

    if any(abs(a - b) > 1e-4 for a, b in zip(before["center"], after["center"], strict=True)):
        return "moved"
    for side in (0, 1):
        if any(
            abs(a - b) > 1e-4
            for a, b in zip(before["bounds"][side], after["bounds"][side], strict=True)
        ):
            return "moved"
    return "unchanged"


def save(name, data):
    tmp = Path(name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")))
    os.replace(tmp, name)


def edge_geometry(edge):
    # Sampling serves only screen-space snapping. The lengths and radii come from the curve.
    curve = BRepAdaptor_Curve(edge.wrapped)
    poly = GCPnts_TangentialDeflection(curve, 0.075, 0.035)
    points = [list(poly.Value(i).Coord()) for i in range(1, poly.NbPoints() + 1)]
    if len(points) < 2:
        raise ValueError("边离散失败")
    info = dict(
        type=edge.geom_type.name, length=edge.length, closed=edge.is_closed, start=points[0], end=points[-1]
    )
    if info["type"] == "CIRCLE":
        c = curve.Circle()
        info.update(
            diameter=c.Radius() * 2,
            center=list(c.Location().Coord()),
            axis=list(c.Axis().Direction().Coord()),
        )
    return {"curve": info, "path": points}


def geometry_index(filename, shape, *groups):
    # Keep an ordered reference table in a single OCCT document. Shared geometry is written once.
    builder = BRep_Builder()
    root = TopoDS_Compound()
    builder.MakeCompound(root)
    builder.Add(root, shape.wrapped)
    for elements in groups:
        group = TopoDS_Compound()
        builder.MakeCompound(group)
        for element in elements:
            builder.Add(group, element.wrapped)
        builder.Add(root, group)
    if not BinTools.Write_s(root, str(Path(filename).with_suffix(".brep"))):
        raise ValueError("无法保存测量几何")


def topology(shape, faces, filename):
    solids = []
    owners = {}
    bodies = shape.solids()
    for i, solid in enumerate(bodies):
        box = solid.bounding_box()
        solids.append(dict(lo=list(box.min), hi=list(box.max), volume=solid.volume))
        for face in solid.faces():
            owners[face] = i
    nodes = shape.vertices()
    edges = [edge for edge in shape.edges() if not BRep_Tool.Degenerated_s(edge.wrapped)]
    geometry_index(filename, shape, nodes, edges, faces, bodies)
    return dict(
        nodes=[list(v) for v in nodes],
        edges=[edge_geometry(edge) for edge in edges],
        solids=solids,
        faceSolid=[owners.get(f) for f in faces],
    )


def adaptive_deflection(shape) -> tuple[float, float]:
    """Scale display tessellation chord tolerance to part diagonal while keeping small parts crisp."""
    diag = float(shape.bounding_box().diagonal)
    linear = max(0.03, min(0.45, diag * 0.0012))
    angular = 0.15 if diag < 200.0 else 0.22
    return (round(linear, 5), angular)


def _face_adjacency(ordered_faces) -> list[list[int]]:
    owners: dict = {}
    for fi, face in enumerate(ordered_faces):
        for edge in face.edges():
            if BRep_Tool.Degenerated_s(edge.wrapped):
                continue
            owners.setdefault(edge, []).append(fi)
    adj: list[set[int]] = [set() for _ in ordered_faces]
    for face_ids in owners.values():
        if len(face_ids) < 2:
            continue
        for a in face_ids:
            for b in face_ids:
                if a != b:
                    adj[a].add(b)
    return [sorted(s) for s in adj]


def mesh(shape, filename):
    linear, angular = adaptive_deflection(shape)
    shape.mesh(linear, angular)
    vertices, triangles, faces = [], [], []
    ordered_faces = shape.faces()
    adjacency = _face_adjacency(ordered_faces) if filename.startswith("p-") else [[] for _ in ordered_faces]
    for face_idx, face in enumerate(ordered_faces):
        loc = TopLoc_Location()
        rep = BRep_Tool.Triangulation_s(face.wrapped, loc)
        if not rep:
            raise ValueError("曲面未能三角化")
        tr = loc.Transformation()
        offset = len(vertices) // 3 - 1
        for i in range(1, rep.NbNodes() + 1):
            p = rep.Node(i).Transformed(tr)
            vertices.extend(round(x, 5) for x in p.Coord())
        flip = face.wrapped.Orientation() == TopAbs_REVERSED
        for i in range(1, rep.NbTriangles() + 1):
            a, b, c = rep.Triangle(i).Get()
            triangles.extend((a + offset, (c if flip else b) + offset, (b if flip else c) + offset))
        fbox = face.bounding_box()
        info = {
            "type": face.geom_type.name,
            "area": round(float(face.area), 6),
            "bounds_mm": [
                [round(float(x), 5) for x in fbox.min],
                [round(float(x), 5) for x in fbox.max],
            ],
            "center_mm": [round(float(x), 5) for x in face.center()],
        }
        if adjacency[face_idx]:
            info["adjacent_faces"] = adjacency[face_idx]
        if info["type"] == "PLANE":
            info["normal"] = list(face.normal_at())
            info["origin"] = list(face.center())
        elif info["type"] == "CYLINDER":
            c = BRepAdaptor_Surface(face.wrapped).Cylinder()
            info.update(
                axis=list(c.Axis().Direction().Coord()),
                diameter=2 * c.Radius(),
                origin=list(c.Location().Coord()),
            )
        elif info["type"] == "CONE":
            cone = BRepAdaptor_Surface(face.wrapped).Cone()
            info.update(
                axis=list(cone.Axis().Direction().Coord()),
                origin=list(cone.Location().Coord()),
                apex=list(cone.Apex().Coord()),
                semi_angle_deg=round(math.degrees(abs(cone.SemiAngle())), 4),
                ref_diameter=round(2 * cone.RefRadius(), 5),
            )
        elif info["type"] == "SPHERE":
            sph = BRepAdaptor_Surface(face.wrapped).Sphere()
            info.update(origin=list(sph.Location().Coord()), diameter=round(2 * sph.Radius(), 5))
        elif info["type"] == "TORUS":
            tor = BRepAdaptor_Surface(face.wrapped).Torus()
            info.update(
                axis=list(tor.Axis().Direction().Coord()),
                origin=list(tor.Location().Coord()),
                major_radius=round(tor.MajorRadius(), 5),
                minor_radius=round(tor.MinorRadius(), 5),
            )
        else:
            try:
                info["normal"] = [round(float(x), 5) for x in face.normal_at()]
            except Exception:
                pass
        faces.append([len(triangles) // 3, info])
    doc = dict(vertices=vertices, triangles=triangles, faces=faces)
    if filename.startswith("p-"):
        doc.update(topology(shape, ordered_faces, filename))
    save(filename, doc)
    return sorted({round(info["diameter"], 6) for _, info in faces if info.get("type") == "CYLINDER" and "diameter" in info})
