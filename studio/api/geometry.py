"""Measurement, assembly pose and read-only artifact routes."""

import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from studio.assembly.relations import drive
from studio.checks import review
from studio.design.selection import pick_index
from studio.geometry.measure import angle_between, axis_distance, enclosed_area, minimum_distance
from studio.projects import workspace as ws
from studio.projects.artifacts import mesh_path

from .contracts import Action, Drive, MeasureRequest

router = APIRouter()


@router.post("/api/geometry/check")
def check_version(req: Action):
    with ws.lock:
        project = ws.current()
        if req.project != ws.data["active"]:
            raise HTTPException(409, "当前工程已切换，请刷新再试")
        if not req.version:
            raise HTTPException(422, "请先打开模型")
        if req.version not in ws.valid_project_versions(project):
            raise HTTPException(409, "当前版本已变更，请刷新再试")
        preview = ws.job.get("preview") if ws.job else None
        if preview and preview["id"] == req.version and not (preview.get("report") or {}).get("complete"):
            raise HTTPException(409, "实时预览仍在生成中，完成后可运行完整工程检查")
        saved = review.read(ws.ROOT / req.version)
        has_unverified = bool(saved and any(t.get("actual") is None for t in saved.get("targets") or []))
        if not saved or saved["status"] in ("error", "partial") or has_unverified:
            project = ws.current()
            prev = ws.previous_id(project)
            current_report = ws.read_report(req.version)
            baseline_report = ws.read_report(prev) if prev else None
            _, _, fps = review.prepare_targets(
                current_report,
                locked=project.get("locked", []),
                baseline_report=baseline_report,
                baseline_dir=(ws.ROOT / prev) if prev else None,
            )
            review.schedule(
                ws.ROOT,
                req.version,
                current_report,
                (saved or {}).get("issue"),
                locked=project.get("locked", []),
                baseline_fingerprints=fps,
            )
        return {"ok": True}


@router.post("/api/geometry/measure")
def measure(req: MeasureRequest):

    if req.operation in ("distance", "axis_distance", "angle") and len(req.picks) != 2:
        raise HTTPException(422, "该测量需要两个对象")

    with ws.lock:
        project = ws.current()
        if (
            req.project != ws.data["active"]
            or not req.version
            or req.version not in ws.valid_project_versions(project)
        ):
            raise HTTPException(409, "测量对象版本已变更")
        preview = ws.job.get("preview") if ws.job else None
        report = (
            preview["report"] if preview and preview["id"] == req.version else ws.read_report(req.version)
        )
        valid_keys = {p["key"] for p in report["parts"]}
    refs = []
    for item in req.picks:
        kind, index = pick_index(item)
        if item.key not in valid_keys:
            raise HTTPException(422, "所选零件已失效")
        path = mesh_path(req.version, f"p-{item.key}.json").with_suffix(".brep")
        refs.append((path, kind, index))
    try:
        if req.operation == "enclosed":
            return enclosed_area(refs)
        if req.operation == "axis_distance":
            return axis_distance(refs)
        if req.operation == "angle":
            return angle_between(refs)
        return minimum_distance(refs)
    except (IndexError, RuntimeError, ValueError) as exc:
        if req.operation == "enclosed":
            raise HTTPException(422, "请选择同一平面内的一条闭合边，或多条首尾相接的边") from exc
        if req.operation in ("axis_distance", "angle"):
            raise HTTPException(422, str(exc)) from exc
        raise HTTPException(422, "无法测量这两个对象，请重新选择") from exc


@router.post("/api/assembly/drive")
def motion(req: Drive):
    with ws.lock:
        project = ws.current()
        if (
            req.project != ws.data["active"]
            or not req.version
            or req.version not in ws.valid_project_versions(project)
        ):
            raise HTTPException(409, "当前版本已变更，请刷新再试")
        preview = ws.job.get("preview") if ws.job else None
        report = (
            preview["report"] if preview and preview["id"] == req.version else ws.read_report(req.version)
        )
    try:
        return {"poses": drive((report or {}).get("assembly"), req.index, req.value)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/geometry/{ident}/{name}")
def geometry(ident: str, name: str):
    if not re.fullmatch(r"[0-9a-f]{32}", ident):
        # Existing projects can have older revision IDs. Only serve saved entries.
        with ws.lock:
            known = any(
                rev["id"] == ident for project in ws.data["projects"].values() for rev in project["versions"]
            )
        if not known or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", ident):
            raise HTTPException(404)
    if re.fullmatch(r"check-[0-9a-f]{32}-x-\d+\.json", name):
        path = ws.ROOT / ident / name
    elif re.fullmatch(r"model\.step|report\.json|p-[A-Za-z][A-Za-z0-9_-]{0,79}\.json|x-\d+\.json", name):
        path = mesh_path(ident, name)
    else:
        raise HTTPException(404)
    if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
        raise HTTPException(404)
    return FileResponse(
        path,
        filename="EasyCAD-" + ident[:8] + ".step" if name == "model.step" else None,
        headers={"Cache-Control": "private, max-age=86400, immutable"},
    )
