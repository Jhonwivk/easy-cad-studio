"""Resolve references in the original assembly coordinates before sending design intent."""

import base64
import json
from io import BytesIO

from fastapi import HTTPException
from PIL import Image

from studio.api.contracts import Design, Pick
from studio.projects import workspace as ws
from studio.projects.artifacts import mesh_path


def pick_index(item: Pick):
    refs = [
        (key, getattr(item, key))
        for key in ("face", "vertex", "edge", "solid")
        if getattr(item, key) is not None
    ]
    if len(refs) > 1:
        raise HTTPException(422, "一次引用只能指向一个几何对象")
    return refs[0] if refs else ("part", 0)


def selection(req: Design, report):
    parts = {p["key"]: p for p in report["parts"]} if report else {}
    branches = {}
    paths = {}

    def index_branch(node, ancestors):
        if not node["children"]:
            paths[node["key"]] = ancestors
            return [node["key"]]
        label = node.get("label", node["key"])
        path = [*ancestors, label]
        keys = [k for child in node["children"] for k in index_branch(child, path)]
        branches[node["key"]] = dict(kind="assembly", key=node["key"], label=label, path=path, members=keys)
        return keys

    if report:
        for node in ws.model_tree(report, ws.current()["name"]):
            index_branch(node, [])
    selected = []
    meshes = {}
    for item in req.picks:
        if item.key not in parts:
            if item.key in branches and pick_index(item)[0] == "part":
                selected.append(branches[item.key])
                continue
            raise HTTPException(422, "所选零件已失效")
        kind, index = pick_index(item)
        part = parts[item.key]
        hit = dict(
            key=item.key,
            label=part["label"],
            kind="part",
            path=paths.get(item.key, []),
            bounds_mm=[part.get("lo"), part.get("hi")],
        )
        if kind != "part":
            if item.key not in meshes:
                meshes[item.key] = json.loads(mesh_path(req.version, f"p-{item.key}.json").read_bytes())
            mesh = meshes[item.key]
            items = mesh.get(
                {"vertex": "nodes", "face": "faces", "edge": "edges", "solid": "solids"}[kind], []
            )
            if index >= len(items) or (kind == "face" and item.point is None):
                raise HTTPException(422, "所选几何已失效，请重新选择")
            hit.update(kind=kind, point_mm=item.point)
            hit[kind + "_index"] = index
            if kind == "face":
                face_info = items[index][1]
                hit["surface"] = face_info
                adj_ids = face_info.get("adjacent_faces") or []
                if adj_ids:
                    hit["adjacent_faces_summary"] = [
                        {
                            "face_index": fid,
                            "type": items[fid][1].get("type"),
                            **{
                                k: items[fid][1][k]
                                for k in ("diameter", "minor_radius", "semi_angle_deg")
                                if k in items[fid][1]
                            },
                        }
                        for fid in adj_ids[:8]
                        if 0 <= fid < len(items)
                    ]
            elif kind == "vertex":
                hit["point_mm"] = items[index]
            elif kind == "edge":
                hit["curve"] = items[index]["curve"]
            else:
                hit["solid"] = items[index]
        selected.append(hit)
    return selected


def screenshot(encoded):
    if not encoded:
        return None
    try:
        image = Image.open(BytesIO(base64.b64decode(encoded, validate=True)), formats=["JPEG"])
        if image.width * image.height > 12000000:
            raise ValueError
        image.thumbnail((1600, 1400))
        output = BytesIO()
        image.save(output, "JPEG", quality=89)
        return output.getvalue()
    except Exception as exc:
        raise HTTPException(422, "当前视图无法读取") from exc


def selected_relation(req, report):
    if not req.view or not req.view.relation:
        return None
    ref = req.view.relation
    assembly = (report or {}).get("assembly") or {}
    rows = (
        assembly.get("joints", [])
        if ref[0] == "j"
        else [
            *assembly.get("constraints", []),
            *(dict(a=k, kind="fixed") for k in assembly.get("grounded", [])),
        ]
    )
    if int(ref[1:]) >= len(rows):
        raise HTTPException(422, "所选关系已失效")
    return rows[int(ref[1:])]
