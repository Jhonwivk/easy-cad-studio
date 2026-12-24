"""Index immutable OCCT geometry for picking and emit display meshes in mm."""

import json
import math
import os
from pathlib import Path

import numpy as np
from OCP.BinTools import BinTools
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepGProp import BRepGProp
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.GCPnts import GCPnts_TangentialDeflection
from OCP.gp import gp_Trsf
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


def _build_indexed_compound(shape, *groups) -> TopoDS_Compound:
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
    return root


def geometry_index(filename, shape, *groups):
    # Keep an ordered reference table in a single OCCT document. Shared geometry is written once.
    root = _build_indexed_compound(shape, *groups)
    if not BinTools.Write_s(root, str(Path(filename).with_suffix(".brep"))):
        raise ValueError("无法保存测量几何")
    return root


def topology(shape, faces, filename=None):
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
    if filename is not None:
        indexed_root = geometry_index(filename, shape, nodes, edges, faces, bodies)
    else:
        indexed_root = _build_indexed_compound(shape, nodes, edges, faces, bodies)
    return (
        dict(
            nodes=[list(v) for v in nodes],
            edges=[edge_geometry(edge) for edge in edges],
            solids=solids,
            faceSolid=[owners.get(f) for f in faces],
        ),
        indexed_root,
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


def _ensure_face_triangulation(face_wrapped, linear: float, angular: float):
    """Fetch face triangulation, retrying tighter local deflection passes on tiny chamfers/fillets."""
    loc = TopLoc_Location()
    rep = BRep_Tool.Triangulation_s(face_wrapped, loc)
    if rep:
        return rep, loc
    for f_lin, f_ang in (
        (min(linear * 0.25, 0.02), min(angular, 0.1)),
        (0.005, 0.05),
        (0.001, 0.05),
    ):
        try:
            BRepMesh_IncrementalMesh(face_wrapped, f_lin, False, f_ang, True)
        except Exception:
            continue
        loc = TopLoc_Location()
        rep = BRep_Tool.Triangulation_s(face_wrapped, loc)
        if rep:
            return rep, loc
    return None, loc


def _mesh_document(shape, *, include_topology: bool = True, brep_filename: str | None = None):
    linear, angular = adaptive_deflection(shape)
    shape.mesh(linear, angular)
    vertices, triangles, faces = [], [], []
    ordered_faces = shape.faces()
    adjacency = _face_adjacency(ordered_faces) if include_topology else [[] for _ in ordered_faces]
    for face_idx, face in enumerate(ordered_faces):
        rep, loc = _ensure_face_triangulation(face.wrapped, linear, angular)
        face_area = float(face.area)
        if not rep:
            if face_area >= 1e-4:
                raise ValueError("曲面未能三角化")
        else:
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
            "area": round(face_area, 6),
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
    if not triangles:
        raise ValueError("曲面未能三角化")
    doc = dict(vertices=vertices, triangles=triangles, faces=faces)
    indexed_root = None
    if include_topology:
        topo_doc, indexed_root = topology(shape, ordered_faces, brep_filename)
        doc.update(topo_doc)
    diameters = sorted(
        {round(info["diameter"], 6) for _, info in faces if info.get("type") == "CYLINDER" and "diameter" in info}
    )
    return doc, indexed_root, diameters


def mesh(shape, filename):
    include_topo = filename.startswith("p-")
    doc, _, diameters = _mesh_document(
        shape,
        include_topology=include_topo,
        brep_filename=filename if include_topo else None,
    )
    save(filename, doc)
    return diameters


def _transform_aabb(lo: list[float], hi: list[float], R: np.ndarray, t: np.ndarray) -> tuple[list[float], list[float]]:
    corners = np.array(
        [[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])],
        dtype=np.float64,
    )
    moved = corners @ R.T + t
    return (
        [round(float(v), 5) for v in np.min(moved, axis=0)],
        [round(float(v), 5) for v in np.max(moved, axis=0)],
    )


def build_part_prototype(shape, slug: str) -> dict:
    """Tessellate & index a shared PartDef ONCE in local frame, writing `def-<slug>.json` for client reuse."""
    doc, indexed_root, diameters = _mesh_document(shape, include_topology=True, brep_filename=None)
    def_filename = f"def-{slug}.json"
    save(def_filename, doc)
    fp = part_fingerprint(shape)
    verts_np = (
        np.asarray(doc["vertices"], dtype=np.float64).reshape(-1, 3)
        if doc["vertices"]
        else np.empty((0, 3), dtype=np.float64)
    )
    nodes_np = (
        np.asarray(doc["nodes"], dtype=np.float64).reshape(-1, 3)
        if doc.get("nodes")
        else np.empty((0, 3), dtype=np.float64)
    )
    return {
        "slug": slug,
        "mesh_ref": def_filename,
        "doc": doc,
        "verts_np": verts_np,
        "nodes_np": nodes_np,
        "indexed_root": indexed_root,
        "diameters": diameters,
        "fingerprint": fp,
    }


def emit_rigid_instance(proto: dict, mat4: list[float], shape_world, filename: str) -> tuple[list[float], dict]:
    """Emit `p-<key>.brep` and `p-<key>.json` from a cached prototype in <0.5ms without re-tessellating OCCT."""
    m = np.asarray(mat4, dtype=np.float64).reshape(4, 4)
    R = m[:3, :3]
    t = m[:3, 3]
    if abs(float(np.linalg.det(R)) - 1.0) > 1e-3 or float(np.max(np.abs(R.T @ R - np.eye(3)))) > 1e-3:
        # Non-rigid / mirrored fallback
        return mesh(shape_world, filename), part_fingerprint(shape_world)

    trsf = gp_Trsf()
    trsf.SetValues(
        float(R[0, 0]), float(R[0, 1]), float(R[0, 2]), float(t[0]),
        float(R[1, 0]), float(R[1, 1]), float(R[1, 2]), float(t[1]),
        float(R[2, 0]), float(R[2, 1]), float(R[2, 2]), float(t[2]),
    )
    moved_root = proto["indexed_root"].Moved(TopLoc_Location(trsf))
    if not BinTools.Write_s(moved_root, str(Path(filename).with_suffix(".brep"))):
        raise ValueError("无法保存实例测量几何")

    base_doc = proto["doc"]
    verts_np = proto["verts_np"]
    w_verts = np.round(verts_np @ R.T + t, 5).reshape(-1).tolist() if verts_np.size else []
    nodes_np = proto["nodes_np"]
    w_nodes = np.round(nodes_np @ R.T + t, 5).tolist() if nodes_np.size else []

    w_faces = []
    for tri_end, info in base_doc["faces"]:
        n_info = dict(info)
        for pt_field in ("origin", "center_mm", "apex"):
            if pt_field in n_info:
                p_rot = R @ np.asarray(n_info[pt_field], dtype=np.float64) + t
                n_info[pt_field] = [round(float(v), 5) for v in p_rot]
        for dir_field in ("normal", "axis"):
            if dir_field in n_info:
                d_rot = R @ np.asarray(n_info[dir_field], dtype=np.float64)
                n_info[dir_field] = [round(float(v), 6) for v in d_rot]
        if "bounds_mm" in n_info:
            blo, bhi = _transform_aabb(n_info["bounds_mm"][0], n_info["bounds_mm"][1], R, t)
            n_info["bounds_mm"] = [blo, bhi]
        w_faces.append([tri_end, n_info])

    w_edges = []
    for e in base_doc.get("edges") or []:
        pts = np.asarray(e["path"], dtype=np.float64)
        w_path = np.round(pts @ R.T + t, 5).tolist()
        c_info = dict(e["curve"])
        c_info["start"] = w_path[0]
        c_info["end"] = w_path[-1]
        if "center" in c_info:
            c_info["center"] = [round(float(v), 5) for v in (R @ np.asarray(c_info["center"], dtype=np.float64) + t)]
        if "axis" in c_info:
            c_info["axis"] = [round(float(v), 6) for v in (R @ np.asarray(c_info["axis"], dtype=np.float64))]
        w_edges.append({"curve": c_info, "path": w_path})

    w_solids = []
    for s in base_doc.get("solids") or []:
        slo, shi = _transform_aabb(s["lo"], s["hi"], R, t)
        w_solids.append({"lo": slo, "hi": shi, "volume": s["volume"]})

    inst_doc = {
        "vertices": w_verts,
        "triangles": base_doc["triangles"],
        "faces": w_faces,
        "nodes": w_nodes,
        "edges": w_edges,
        "solids": w_solids,
        "faceSolid": base_doc.get("faceSolid") or [],
    }
    save(filename, inst_doc)

    base_fp = proto["fingerprint"]
    box = shape_world.bounding_box()
    w_center = [round(float(v), 6) for v in (R @ np.asarray(base_fp["center"], dtype=np.float64) + t)]
    inst_fp = {
        "solids": base_fp["solids"],
        "volume": base_fp["volume"],
        "area": base_fp["area"],
        "center": w_center,
        "inertia": base_fp["inertia"],
        "bounds": [
            [round(float(x), 6) for x in box.min],
            [round(float(x), 6) for x in box.max],
        ],
    }
    return proto["diameters"], inst_fp
