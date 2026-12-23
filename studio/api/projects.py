"""Workbench snapshots, project actions and STEP import."""

import shutil
import tempfile
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from studio.checks import review
from studio.design.agent import available_engines, default_engine
from studio.design.memory import list_memories
from studio.projects import viewer
from studio.projects import workspace as ws
from studio.projects.storage import write_json
from studio.projects.video import export_evolution_video

from .contracts import Action, VideoExportRequest

router = APIRouter()


def scene(project):
    preview = ws.job.get("preview") if ws.job else None
    ident = preview["id"] if preview else ws.head(project)
    report = ws.apply_appearance(ident, deepcopy(preview["report"])) if preview else ws.read_report(ident)
    return model_snapshot(project, ident, report)


def model_snapshot(project, ident, report):
    if not report:
        return dict(id="", name=project["name"], parts=[], roots=[], complete=True)
    raw_checks = review.read(ws.ROOT / ident) if report["complete"] else None
    checks = review.apply_exemptions(
        raw_checks,
        flexible_parts=project.get("flexible_parts") or [],
        exempt_overlaps=project.get("exempt_overlaps") or [],
    )
    return dict(
        id=ident,
        name=project["name"],
        parts=report["parts"],
        roots=ws.model_tree(report, project["name"]),
        assembly=report.get("assembly"),
        checks=checks,
        dmu=ws.read_dmu_report(ident) if report["complete"] else None,
        exchange=report.get("exchange"),
        complete=report["complete"],
    )


def candidate_summary(cand: dict, baseline_report: dict | None, project: dict | None = None) -> dict:
    """Attach objective geometry and check metrics to each candidate for side-by-side comparison."""
    ident = cand["id"]
    report = ws.read_report(ident)
    raw_checks = review.read(ws.ROOT / ident)
    checks = review.apply_exemptions(
        raw_checks,
        flexible_parts=(project or {}).get("flexible_parts") or [],
        exempt_overlaps=(project or {}).get("exempt_overlaps") or [],
    )
    info = dict(cand)
    if not report:
        return info
    parts = report.get("parts") or []
    total_vol = sum(
        float(p.get("volume") or 0.0) for p in parts if p.get("role", "solid") in ("solid", "flexible")
    )
    metrics: dict = {"parts": len(parts), "volume_mm3": round(total_vol, 2)}
    if baseline_report:
        diff = ws.summarize_revision_diff(baseline_report, report)
        changed_keys = [*diff["added"], *diff["changed"], *diff["moved"], *diff["removed"]]
        labels_map = {p["key"]: p.get("label", p["key"]) for p in baseline_report.get("parts") or []}
        labels_map.update({p["key"]: p.get("label", p["key"]) for p in parts})
        metrics["changed_parts"] = len(changed_keys)
        metrics["changed_labels"] = [labels_map.get(k, k) for k in changed_keys[:6]]
        base_vol = sum(
            float(p.get("volume") or 0.0)
            for p in baseline_report.get("parts") or []
            if p.get("role", "solid") in ("solid", "flexible")
        )
        metrics["volume_delta_mm3"] = round(total_vol - base_vol, 2)
    if checks:
        metrics["check_status"] = checks.get("status")
        if checks.get("status") in ("done", "partial"):
            metrics["overlaps"] = sum(1 for p in checks.get("pairs") or [] if p.get("state") == "overlap")
            metrics["floating"] = len(checks.get("floating_parts") or [])
            metrics["unclosed_mates"] = sum(
                1 for m in (checks.get("mate_closure") or []) if not m.get("closed")
            )
            targets = checks.get("targets") or []
            if targets:
                metrics["targets_total"] = len(targets)
                metrics["targets_met"] = sum(1 for t in targets if t.get("met") is True)
    info["metrics"] = metrics
    return info


def job_snapshot() -> dict | None:
    if not ws.job:
        return None
    preview = ws.job.get("preview")
    raw_steps = ws.job.get("steps") or []
    clean_steps = [{k: v for k, v in s.items() if not k.startswith("_")} for s in raw_steps]
    return {
        "id": ws.job["id"],
        "status": ws.job["status"],
        "note": ws.job.get("note", ""),
        "changing": ws.job["changing"],
        "started_at": ws.job.get("started_at"),
        "thinking": ws.job.get("thinking", ""),
        "thinking_active": bool(ws.job.get("thinking_active", False)),
        "thinking_ms": ws.job.get("thinking_ms", 0),
        "thinking_entries": list(ws.job.get("thinking_entries") or []),
        "memory_proposals": list(ws.job.get("memory_proposals") or []),
        "steps": clean_steps,
        "preview_id": preview["id"] if preview else None,
        "preview_complete": bool(preview and (preview.get("report") or {}).get("complete")),
    }


def state_snapshot() -> dict:
    with ws.lock:
        project = deepcopy(ws.current())
        previous = ws.previous_id(project)
        before_report = ws.read_report(previous) if previous else None
        if project.get("candidates"):
            project["candidates"] = [candidate_summary(c, before_report, project) for c in project["candidates"]]
        project["evolution"] = ws.project_evolution(project)
        avail = available_engines()
        engine = ws.data.get("engine")
        if engine not in avail:
            engine = default_engine()
        head_id = ws.head(project)
        has_preview = bool(ws.job and ws.job.get("preview"))
        stable_report = ws.read_report(head_id) if (has_preview and head_id) else None
        timeline = (
            ws.last_timeline
            if (not ws.job and ws.last_timeline and ws.last_timeline.get("project") == ws.data["active"])
            else None
        )
        return dict(
            before=model_snapshot(project, previous, before_report) if previous else None,
            stable=model_snapshot(project, head_id, stable_report) if (has_preview and head_id) else None,
            projects=[dict(id=k, name=v["name"]) for k, v in ws.data["projects"].items()],
            active=ws.data["active"],
            project=project,
            job=job_snapshot(),
            timeline=timeline,
            memories=list_memories(ws.ROOT, limit=50),
            model=scene(project),
            connected=bool(avail),
            engine=engine,
            engines=avail,
        )


@router.get("/api/state")
def state():
    return state_snapshot()


def register_import(report, name):
    ident = uuid4().hex
    folder = ws.ROOT / ident
    folder.mkdir()
    geometry = folder / "geometry"
    shutil.copytree(viewer.CACHE / report["id"], geometry, ignore=shutil.ignore_patterns(".cache"))
    for part in report["parts"]:
        part["topology"] = 2
    write_json(geometry / "report.json", report)
    write_json(folder / "inputs.json", {"input_revision": ident})
    (folder / "model.py").write_text(viewer.source_for_step(report))
    with ws.lock:
        if ws.job:
            raise HTTPException(409, "请等待当前生成完成")
        project = ws.blank(name, custom_name=True)
        project["versions"].append({"id": ident, "name": "原始 STEP"})
        project["current"] = ident
        ws.append_evolution_step(
            project,
            revision=ident,
            title=f"导入 {name}" if name else "导入原始 STEP",
            kind="import",
            report=report,
        )
        active = uuid4().hex
        ws.data["projects"][active] = project
        ws.data["active"] = active
        ws.persist()
        return scene(project)


@router.post("/api/view/example")
def open_example():
    report = viewer.example()
    return register_import(report, report["name"])


@router.post("/api/view/open")
async def open_file(request: Request):
    report = await viewer.load(request)
    title = request.query_params.get("name", "").strip()[:160] or "导入的 STEP"
    return await run_in_threadpool(register_import, report, title)


@router.post("/api/projects/export_video")
def export_video(req: VideoExportRequest):
    with ws.lock:
        project = (ws.data.get("projects") or {}).get(req.project)
        if project is None:
            raise HTTPException(404, "找不到指定工程")
        steps = ws.project_evolution(project)
        root = ws.ROOT
    if not steps and not req.frames:
        raise HTTPException(422, "当前工程没有可导出的演化记录")
    tmp_dir = Path(tempfile.mkdtemp(prefix="easycad-video-"))
    out_path = tmp_dir / f"evolution.{req.format}"
    try:
        export_evolution_video(
            root,
            steps,
            out_path,
            fmt=req.format,
            fps=req.fps,
            hold_sec=req.hold_sec,
            width=req.width,
            height=req.height,
            frames=req.frames,
            step_titles=req.step_titles,
        )
    except ValueError as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise HTTPException(500, f"导出视频失败: {exc}") from exc
    media_type = "video/mp4" if req.format == "mp4" else "video/webm"
    return FileResponse(
        out_path,
        media_type=media_type,
        filename=f"EasyCAD-evolution.{req.format}",
        background=BackgroundTask(shutil.rmtree, str(tmp_dir), ignore_errors=True),
    )


@router.post("/api/{action}")
def operate(action: str, req: Action):
    with ws.lock:
        projects = ws.data["projects"]
        if action == "rename":
            if req.project not in projects:
                raise HTTPException(404, "找不到指定工程")
            clean_title = req.title.strip()
            if not clean_title:
                raise HTTPException(422, "工程名称不能为空")
            projects[req.project]["name"] = clean_title
            projects[req.project]["custom_name"] = True
            ws.persist()
            return
        if ws.job:
            if action == "stop" and req.project == ws.data["active"]:
                ws.stop.set()
                ws.job["follow"] = None
                ws.job["changing"] = True
                ws.job["status"] = "正在停止"
                ws.notify("job")
                return
            if (
                action == "select_candidate"
                and req.project == ws.data["active"]
                and any(c["id"] == req.version for c in ws.current().get("candidates", []))
            ):
                p = ws.current()
                p["draft"] = next(c for c in p["candidates"] if c["id"] == req.version)
                ws.persist()
                return
            raise HTTPException(409, "请先等待或停止当前设计")
        p = ws.current()
        if action == "switch" and req.project in projects:
            ws.data["active"] = req.project
        elif action == "new":
            ident = uuid4().hex
            clean_title = req.title.strip()
            projects[ident] = ws.blank(
                clean_title or f"新设计 {len(projects)}",
                custom_name=bool(clean_title),
            )
            ws.data["active"] = ident
        elif (
            action == "restore"
            and req.project == ws.data["active"]
            and not p["draft"]
            and any(v["id"] == req.version for v in p["versions"])
        ):
            p["current"] = req.version
            p["messages"].append(dict(role="info", text="已切换采用版本", version=req.version))
        elif (
            action == "select_candidate"
            and req.project == ws.data["active"]
            and any(c["id"] == req.version for c in p.get("candidates", []))
        ):
            p["draft"] = next(c for c in p["candidates"] if c["id"] == req.version)
        elif action in ("accept", "discard") and p["draft"]:
            ws.check(req)
            draft = p["draft"]
            prev_id = draft.get("parent") or p["current"]
            ws.record_ledger(
                p,
                decision="accepted" if action == "accept" else "discarded",
                draft=draft,
                prev_report=ws.read_report(prev_id) if prev_id else None,
                next_report=ws.read_report(draft["id"]),
            )
            candidates = [c for c in p.get("candidates", []) if c["id"] != draft["id"]]
            if action == "accept":
                p["versions"].append(draft)
                p["current"] = req.version
                if candidates:
                    p.setdefault("previous_drafts", []).extend(candidates)
                p["candidates"] = []
                p["draft"] = None
            else:
                p.setdefault("previous_drafts", []).append(draft)
                p["candidates"] = candidates
                p["draft"] = candidates[-1] if candidates else None
            p["messages"].append(
                dict(
                    role="info",
                    text="已采用新版本" if action == "accept" else "已放弃候选",
                    version=p["current"],
                )
            )
        else:
            raise HTTPException(409, "设计状态已变化，请刷新")
        ws.persist()
