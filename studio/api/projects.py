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

from studio.assembly import relations as asm_relations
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
        package_info=report.get("package_info"),
        revision_audit=report.get("revision_audit"),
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


@router.get("/api/projects/bom")
def project_bom(project: str | None = None, version: str | None = None):
    """Return structured BOM and global parameter summary for a project revision."""
    from studio.projects.bom import build_bom_report

    with ws.lock:
        proj = (ws.data.get("projects") or {}).get(project) if project else ws.current()
        if proj is None:
            raise HTTPException(404, "找不到指定工程")
        ident = version or ws.head(proj)
        if not ident or ident not in ws.valid_project_versions(proj):
            raise HTTPException(404, "找不到指定版本")
    report = ws.read_report(ident)
    if report is None:
        raise HTTPException(404, "找不到指定版本的几何报告")
    return {"ok": True, "revision": ident, **build_bom_report(report, ws.ROOT / ident)}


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


def _match_parts_for_reimport(old_parts: list[dict], new_parts: list[dict]) -> dict[str, str]:
    """Match baseline part keys to newly imported STEP part keys by label + nearest centroid."""
    import math

    def _center(p: dict) -> tuple[float, float, float]:
        lo, hi = p.get("lo") or [0, 0, 0], p.get("hi") or [0, 0, 0]
        return (0.5 * (lo[0] + hi[0]), 0.5 * (lo[1] + hi[1]), 0.5 * (lo[2] + hi[2]))

    def _dist(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
        return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)

    mapping: dict[str, str] = {}
    used_new: set[str] = set()

    # Pass 1: exact key match if identical labels or same key space
    new_by_key = {p["key"]: p for p in new_parts if p.get("key")}
    for op in old_parts:
        ok = op.get("key")
        if ok and ok in new_by_key and ok not in used_new:
            np_part = new_by_key[ok]
            if (op.get("label") or "").strip() == (np_part.get("label") or "").strip():
                mapping[ok] = ok
                used_new.add(ok)

    # Pass 2: exact label match, breaking ties by closest centroid
    for op in old_parts:
        ok = op.get("key")
        if not ok or ok in mapping:
            continue
        olabel = (op.get("label") or "").strip()
        if not olabel:
            continue
        oc = _center(op)
        cands = [
            np_part
            for np_part in new_parts
            if np_part.get("key") not in used_new and (np_part.get("label") or "").strip() == olabel
        ]
        if cands:
            best = min(cands, key=lambda np_part: _dist(oc, _center(np_part)))
            mapping[ok] = best["key"]
            used_new.add(best["key"])

    # Pass 3: geometric fingerprint / volume + tight centroid match for renamed parts
    for op in old_parts:
        ok = op.get("key")
        if not ok or ok in mapping:
            continue
        oc = _center(op)
        ovol = float(op.get("volume") or 0.0)
        best_np = None
        best_score = float("inf")
        for np_part in new_parts:
            nk = np_part.get("key")
            if not nk or nk in used_new:
                continue
            d = _dist(oc, _center(np_part))
            nvol = float(np_part.get("volume") or 0.0)
            vol_ratio = abs(nvol - ovol) / max(1.0, ovol)
            if d <= 5.0 and vol_ratio <= 0.15 and d < best_score:
                best_score = d
                best_np = np_part
        if best_np is not None:
            mapping[ok] = best_np["key"]
            used_new.add(best_np["key"])

    return mapping


def register_reimport(report: dict, project_id: str, name: str):
    """Import a supplier STEP revision as a new candidate, computing diff & inheriting valid relations."""
    ident = uuid4().hex
    folder = ws.ROOT / ident
    folder.mkdir()
    geometry = folder / "geometry"
    shutil.copytree(viewer.CACHE / report["id"], geometry, ignore=shutil.ignore_patterns(".cache"))
    for part in report["parts"]:
        part["topology"] = 2

    with ws.lock:
        if ws.job:
            raise HTTPException(409, "请等待当前生成完成")
        project = (ws.data.get("projects") or {}).get(project_id)
        if project is None:
            raise HTTPException(404, "找不到指定工程")
        baseline_id = ws.head(project)
        old_report = ws.read_report(baseline_id) if baseline_id else None

    old_parts = (old_report or {}).get("parts") or []
    new_parts = report.get("parts") or []
    key_map = _match_parts_for_reimport(old_parts, new_parts)
    inv_map = {nk: ok for ok, nk in key_map.items()}
    old_by_key = {p["key"]: p for p in old_parts if p.get("key")}
    new_by_key = {p["key"]: p for p in new_parts if p.get("key")}

    added = [p["key"] for p in new_parts if p["key"] not in inv_map]
    removed = [p["key"] for p in old_parts if p["key"] not in key_map]
    modified: list[str] = []
    unchanged: list[str] = []
    for ok, nk in key_map.items():
        op, np_part = old_by_key[ok], new_by_key[nk]
        ofp, nfp = op.get("fingerprint"), np_part.get("fingerprint")
        same_vol = abs(float(op.get("volume") or 0.0) - float(np_part.get("volume") or 0.0)) <= 1e-2
        same_box = (
            op.get("lo")
            and np_part.get("lo")
            and all(abs(a - b) <= 1e-2 for a, b in zip(op["lo"], np_part["lo"], strict=False))
            and all(abs(a - b) <= 1e-2 for a, b in zip(op["hi"], np_part["hi"], strict=False))
        )
        if (ofp and nfp and ofp == nfp) or (same_vol and same_box):
            unchanged.append(nk)
        else:
            modified.append(nk)

    # Inherit verified assembly relations from baseline onto new revision where endpoints survived
    old_asm = (old_report or {}).get("assembly") or {}
    inherited_joints: list[dict] = []
    broken_joints: list[dict] = []
    inherited_grounded = [key_map[g] for g in (old_asm.get("grounded") or []) if g in key_map]
    for j in old_asm.get("joints") or []:
        ja, jb = j.get("a"), j.get("b")
        if ja in key_map and jb in key_map:
            remapped = {
                k: v
                for k, v in j.items()
                if k in ("label", "kind", "origin", "axis", "limits") and v is not None
            }
            remapped["a"] = key_map[ja]
            remapped["b"] = key_map[jb]
            remapped["status"] = "confirmed"
            inherited_joints.append(remapped)
        else:
            broken_joints.append(
                {
                    "label": j.get("label") or f"{ja} ↔ {jb}",
                    "kind": j.get("kind"),
                    "reason": "关联零件在换版后缺失或无法匹配",
                }
            )

    evaluated_asm = None
    if inherited_joints or inherited_grounded:
        raw_def = {
            "grounded": inherited_grounded,
            "joints": inherited_joints,
            "constraints": [],
            "couplings": [],
        }
        evaluated = asm_relations.evaluate(raw_def, new_parts, geometry)
        if not evaluated.get("issues"):
            evaluated_asm = evaluated
            dmu_dir = folder / "dmu"
            dmu_dir.mkdir(parents=True, exist_ok=True)
            write_json(dmu_dir / "assembly_override.json", evaluated)
        else:
            broken_joints.append(
                {
                    "label": "继承装配关系校验",
                    "kind": "assembly",
                    "reason": "；".join(evaluated["issues"]),
                }
            )

    revision_audit = {
        "source_name": name,
        "baseline_version": baseline_id,
        "matched_count": len(key_map),
        "added": added,
        "removed": removed,
        "modified": modified,
        "unchanged": unchanged,
        "inherited_joints": len(inherited_joints) if evaluated_asm else 0,
        "broken_joints": broken_joints,
    }
    report["revision_audit"] = revision_audit
    write_json(geometry / "report.json", report)
    write_json(folder / "inputs.json", {"input_revision": ident})
    (folder / "model.py").write_text(viewer.source_for_step(report))

    with ws.lock:
        project = (ws.data.get("projects") or {}).get(project_id)
        if project is None:
            raise HTTPException(404, "找不到指定工程")
        candidates = project.setdefault("candidates", [])
        if project.get("draft") and not any(c["id"] == project["draft"]["id"] for c in candidates):
            candidates.append(project["draft"])
        draft = dict(id=ident, name=f"换版导入 · {name}"[:80], parent=project.get("current"))
        candidates.append(draft)
        while len(candidates) > 8:
            project.setdefault("previous_drafts", []).append(candidates.pop(0))
        project["draft"] = draft
        # Remap flexible parts & locked keys conservatively onto matched new keys
        if project.get("flexible_parts"):
            project["flexible_parts"] = sorted(
                {key_map.get(k, k) for k in project["flexible_parts"] if k in key_map or k in new_by_key}
            )
        ws.append_evolution_step(
            project,
            revision=ident,
            title=f"换版导入 {name}"[:80],
            kind="import",
            report=report,
            parent_revision=baseline_id,
        )
        ws.persist()
        ws.notify("state")
        return {
            "ok": True,
            "version": ident,
            "revision_audit": revision_audit,
            "model": scene(project),
        }


@router.post("/api/view/reimport")
async def reimport_file(request: Request):
    project_id = request.query_params.get("project", "").strip()
    if not project_id:
        raise HTTPException(422, "需要指定要换版的工程 ID")
    report = await viewer.load(request)
    title = request.query_params.get("name", "").strip()[:160] or "新版 STEP"
    return await run_in_threadpool(register_reimport, report, project_id, title)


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
