"""Measurement, assembly pose and read-only artifact routes."""

import json
import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from studio.assembly.relations import drive, drive_multi
from studio.checks import review
from studio.design.selection import pick_index
from studio.geometry.materials import DEFAULT_MATERIAL_ID, MATERIAL_PRESET_LIST, MATERIAL_PRESETS
from studio.geometry.measure import angle_between, axis_distance, enclosed_area, minimum_distance
from studio.projects import workspace as ws
from studio.projects.artifacts import mesh_path

from .contracts import Action, AppearanceUpdate, CheckExemption, Drive, DriveMulti, MeasureRequest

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
                locked_fingerprints=project.get("locked_fingerprints"),
            )
            review.schedule(
                ws.ROOT,
                req.version,
                current_report,
                (saved or {}).get("issue"),
                locked=project.get("locked", []),
                baseline_fingerprints=fps,
                flexible_parts=project.get("flexible_parts", []),
                exempt_overlaps=project.get("exempt_overlaps", []),
                baseline_report=baseline_report,
            )
        return {"ok": True}


@router.post("/api/checks/exempt")
def update_check_exemption(req: CheckExemption):
    """Persist user-confirmed flexible-part or expected-overlap exemptions (never mutates raw geometry)."""
    import time

    with ws.lock:
        if req.project != ws.data.get("active"):
            raise HTTPException(409, "当前工程已切换，请刷新再试")
        project = ws.current()
        flex: list[str] = [str(k) for k in (project.get("flexible_parts") or []) if isinstance(k, str) and k]
        exempts: list[dict] = [dict(e) for e in (project.get("exempt_overlaps") or []) if isinstance(e, dict)]

        if req.mode == "flexible_part":
            key = str(req.key or "").strip()
            if not key:
                raise HTTPException(422, "需要指定零件 key")
            if req.action == "add":
                if key not in flex:
                    flex.append(key)
            else:
                flex = [k for k in flex if k != key]
        else:
            a, b = str(req.a or "").strip(), str(req.b or "").strip()
            if not a or not b or a == b:
                raise HTTPException(422, "需要指定两个不同的零件 key")
            pair_key = tuple(sorted((a, b)))
            exempts = [
                e for e in exempts if tuple(sorted((str(e.get("a") or ""), str(e.get("b") or "")))) != pair_key
            ]
            if req.action == "add":
                exempts.append(
                    {
                        "a": pair_key[0],
                        "b": pair_key[1],
                        "kind": req.kind,
                        "reason": req.reason.strip(),
                        "created_at": int(time.time()),
                    }
                )
        project["flexible_parts"] = sorted(set(flex))
        project["exempt_overlaps"] = exempts
        ws.persist()
        return {
            "ok": True,
            "flexible_parts": project["flexible_parts"],
            "exempt_overlaps": project["exempt_overlaps"],
        }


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


@router.post("/api/assembly/drive_multi")
def motion_multi(req: DriveMulti):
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
        return {"poses": drive_multi((report or {}).get("assembly"), req.drivers)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/api/materials")
def list_materials():
    return {"presets": MATERIAL_PRESET_LIST}


@router.post("/api/geometry/appearance")
def update_appearance(req: AppearanceUpdate):
    if req.material is not None and req.material not in MATERIAL_PRESETS:
        raise HTTPException(422, f"未知材质预设: {req.material}")
    if req.color is not None and not re.fullmatch(r"#[0-9a-fA-F]{6}", req.color):
        raise HTTPException(422, "颜色格式应为 #rrggbb")

    with ws.lock:
        project = ws.current()
        if req.project != ws.data.get("active"):
            raise HTTPException(409, "当前工程已切换，请刷新再试")
        if not req.version or req.version not in ws.valid_project_versions(project):
            raise HTTPException(409, "当前版本已变更，请刷新再试")

        preview = ws.job.get("preview") if ws.job else None
        is_live_preview = bool(preview and preview.get("id") == req.version and isinstance(preview.get("report"), dict))
        if is_live_preview:
            report = preview["report"]
        else:
            try:
                report = ws.read_report(req.version)
            except (OSError, ValueError) as exc:
                raise HTTPException(404, "未找到该版本的几何报告") from exc
        if not isinstance(report, dict):
            raise HTTPException(404, "未找到该版本的几何报告")

        parts = report.get("parts") or []
        part = next((p for p in parts if isinstance(p, dict) and p.get("key") == req.key), None)
        if part is None:
            raise HTTPException(422, "未找到指定零件")

        rev_dir = ws.ROOT / req.version
        rev_dir.mkdir(parents=True, exist_ok=True)
        appearance_path = rev_dir / "appearance.json"
        overrides: dict = {}
        if appearance_path.is_file():
            try:
                loaded = json.loads(appearance_path.read_bytes())
                if isinstance(loaded, dict):
                    overrides = loaded
            except (OSError, ValueError):
                overrides = {}

        existing_ov = overrides.get(req.key) if isinstance(overrides.get(req.key), dict) else {}
        next_material = (
            req.material
            if req.material is not None
            else (existing_ov.get("material") or part.get("material") or DEFAULT_MATERIAL_ID)
        )
        if next_material not in MATERIAL_PRESETS:
            next_material = DEFAULT_MATERIAL_ID
        next_color = (
            req.color
            if req.color is not None
            else (existing_ov.get("color") or part.get("color") or MATERIAL_PRESETS[next_material]["color"])
        )

        overrides[req.key] = {"material": next_material, "color": next_color}
        ws.write_json(appearance_path, overrides)

        updated_part = dict(part)
        updated_part["material"] = next_material
        updated_part["color"] = next_color

        if is_live_preview:
            preview["report"]["parts"] = [
                updated_part if isinstance(p, dict) and p.get("key") == req.key else p for p in parts
            ]

    ws.notify("state")
    return {"ok": True, "part": updated_part}


@router.get("/geometry/{ident}/{name}")
def geometry(ident: str, name: str):
    if not re.fullmatch(r"[0-9a-f]{32}", ident):
        # Existing projects can have older revision IDs, candidates, or evolution steps.
        with ws.lock:
            known = any(ident in ws.valid_project_versions(project) for project in ws.data["projects"].values())
        if not known or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", ident):
            raise HTTPException(404)
    if re.fullmatch(r"check-[0-9a-f]{32}-x-\d+\.json", name) or re.fullmatch(
        r"view-[A-Za-z0-9][A-Za-z0-9._-]{0,60}\.png", name
    ):
        path = ws.ROOT / ident / name
    elif re.fullmatch(
        r"model\.step|report\.json|(?:p|def)-[A-Za-z][A-Za-z0-9_-]{0,79}\.json|x-\d+\.json",
        name,
    ):
        path = mesh_path(ident, name)
    else:
        raise HTTPException(404)
    if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
        raise HTTPException(404)
    if name == "report.json":
        try:
            report = json.loads(path.read_bytes())
        except (OSError, ValueError) as exc:
            raise HTTPException(404) from exc
        report = ws.apply_appearance(ident, report)
        return JSONResponse(report, headers={"Cache-Control": "no-store"})
    return FileResponse(
        path,
        filename="EasyCAD-" + ident[:8] + ".step" if name == "model.step" else None,
        headers={"Cache-Control": "private, max-age=86400, immutable"},
    )
