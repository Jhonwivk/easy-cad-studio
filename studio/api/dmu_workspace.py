"""Dedicated REST API routes for the EasyCAD DMU Workspace (Studies, Immutable Runs, Binary Frames, Envelopes, Comparison & Tool Access)."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat
from starlette.concurrency import run_in_threadpool

from studio.api.dmu import _resolve_revision
from studio.dmu.compare import compare_runs
from studio.dmu.engine import reevaluate_run_rules_and_sensors
from studio.dmu.frames import read_case_frame_slice, reconstruct_full_poses_from_cache
from studio.dmu.models import DmuStudy
from studio.dmu.recognition import build_mechanism_graph
from studio.dmu.studies import (
    build_default_study,
    delete_study,
    duplicate_study,
    evaluate_run_validity,
    list_runs,
    list_studies,
    load_run_record,
    load_study,
    run_folder,
    save_run_record,
    save_study,
    summarize_run,
    update_study,
)
from studio.geometry.runner import SandboxRunner
from studio.projects import workspace as ws

router = APIRouter()

_ARTIFACT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,95}$")


class StudyCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    version: str | None = None
    name: str = Field(default="新建数字样机算例", max_length=120)
    description: str = Field(default="", max_length=600)
    study: dict[str, Any] | None = None


class StudyUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    study_id: str
    patch: dict[str, Any]


class StudyActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    study_id: str
    name: str | None = None


class StudyExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    version: str
    study_id: str
    incremental: bool = True


class RunCompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    base_run_id: str
    target_run_id: str


class EnvelopeGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    version: str
    run_id: str
    case_id: str | None = None
    level: str = Field(default="L3", pattern=r"^(L1|L2|L3|l1|l2|l3)$")
    parts: list[str] = Field(min_length=1, max_length=64)
    safety_margin_mm: FiniteFloat = Field(default=0.0, ge=0.0, le=500.0)
    mount_keepout: bool = False


class ToolAccessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    version: str
    target_part: str
    origin: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    axis: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    tool_kind: str = Field(default="wrench_sector", pattern=r"^(wrench_sector|socket)$")
    head_radius_mm: FiniteFloat = Field(default=14.0, gt=0.5, le=200.0)
    tool_length_mm: FiniteFloat = Field(default=95.0, gt=5.0, le=800.0)
    tool_thickness_mm: FiniteFloat = Field(default=10.0, gt=1.0, le=120.0)
    sweep_deg: FiniteFloat = Field(default=60.0, ge=15.0, le=360.0)


@router.get("/api/dmu/workspace")
def get_dmu_workspace(project: str, version: str = ""):
    with ws.lock:
        proj = (ws.data.get("projects") or {}).get(project)
        if proj is None:
            raise HTTPException(404, "找不到指定工程")
        ver = version or ws.head(proj) or ""
        report = ws.read_report(ver) if ver and ver in ws.valid_project_versions(proj) else None
        locked = list(proj.get("locked") or [])

    mechanism = build_mechanism_graph(report)
    studies = list_studies(ws.ROOT, project, auto_create_report=report, locked=locked)
    studies_map = {s.id: s for s in studies}
    runs_all = list_runs(
        ws.ROOT,
        project,
        current_version=ver or None,
        current_report=report,
        studies_by_id=studies_map,
    )
    latest_run = runs_all[0] if runs_all else None
    keepouts = list((proj or {}).get("dmu_keepouts") or [])

    return {
        "ok": True,
        "project": project,
        "version": ver,
        "mechanism": mechanism,
        "studies": [s.model_dump(mode="json") for s in studies],
        "runs": [summarize_run(r) for r in runs_all],
        "latest_run": latest_run,
        "keepouts": keepouts,
    }


@router.post("/api/dmu/studies/create")
def api_create_study(req: StudyCreateRequest):
    with ws.lock:
        proj = (ws.data.get("projects") or {}).get(req.project)
        if proj is None:
            raise HTTPException(404, "找不到指定工程")
        ver = req.version or ws.head(proj) or ""
        report = ws.read_report(ver) if ver and ver in ws.valid_project_versions(proj) else None
        locked = list(proj.get("locked") or [])

    base = build_default_study(req.project, report, locked=locked)
    base.name = req.name.strip() or base.name
    base.description = req.description.strip() or base.description
    if req.study:
        merged = {**base.model_dump(mode="json"), **req.study, "id": base.id, "project_id": req.project}
        base = DmuStudy.model_validate(merged)
    save_study(ws.ROOT, base)
    return {"ok": True, "study": base.model_dump(mode="json")}


@router.post("/api/dmu/studies/update")
def api_update_study(req: StudyUpdateRequest):
    with ws.lock:
        if req.project not in (ws.data.get("projects") or {}):
            raise HTTPException(404, "找不到指定工程")
    try:
        st = update_study(ws.ROOT, req.project, req.study_id, req.patch)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"ok": True, "study": st.model_dump(mode="json")}


@router.post("/api/dmu/studies/duplicate")
def api_duplicate_study(req: StudyActionRequest):
    with ws.lock:
        if req.project not in (ws.data.get("projects") or {}):
            raise HTTPException(404, "找不到指定工程")
    try:
        st = duplicate_study(ws.ROOT, req.project, req.study_id, req.name)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"ok": True, "study": st.model_dump(mode="json")}


@router.post("/api/dmu/studies/delete")
def api_delete_study(req: StudyActionRequest):
    with ws.lock:
        if req.project not in (ws.data.get("projects") or {}):
            raise HTTPException(404, "找不到指定工程")
    ok = delete_study(ws.ROOT, req.project, req.study_id)
    return {"ok": True, "deleted": ok}


def _execute_study_sync(project_id: str, version: str, study: DmuStudy, incremental: bool) -> dict[str, Any]:
    proj, report, files = _resolve_revision(project_id, version)
    existing_runs = list_runs(ws.ROOT, project_id)
    seq_num = len(existing_runs) + 1
    run_id = f"run_{seq_num:03d}_{uuid4().hex[:6]}"
    seq_label = f"Run_{seq_num:03d}"
    target_dir = run_folder(ws.ROOT, project_id, run_id)

    # Check if we can execute a fast incremental re-evaluation on cached binary frames (`partially_stale`)
    if incremental:
        study_runs = [r for r in existing_runs if r.get("study_id") == study.id]
        if study_runs:
            prev_run = study_runs[0]
            v_status, _ = evaluate_run_validity(prev_run, study, version, report)
            if v_status == "partially_stale":
                prev_dir = run_folder(ws.ROOT, project_id, str(prev_run["id"]))
                if prev_dir.is_dir():
                    doc = reevaluate_run_rules_and_sensors(
                        new_run_id=run_id,
                        seq_label=seq_label,
                        source_run_doc=prev_run,
                        source_run_dir=prev_dir,
                        new_run_dir=target_dir,
                        study=study,
                        version_id=version,
                        report=report,
                        project_name=str(proj.get("name") or "EasyCAD 工程"),
                    )
                    save_run_record(ws.ROOT, project_id, doc)
                    return doc

    prev_ver = ws.previous_id(proj)
    baseline_report = ws.read_report(prev_ver) if (prev_ver and prev_ver != version) else None

    cancel_ev = Event()
    with ws.lock:
        if version in ws.active_dmu:
            raise HTTPException(409, "当前版本已有正在运行的 DMU 计算任务")
        ws.active_dmu[version] = {
            "cancel": cancel_ev,
            "progress": {"phase": "dmu", "stage": "starting", "fraction": 0.02, "detail": f"正在启动算例 {study.name} ({seq_label})…"},
        }
    ws.notify("state")

    def on_publish(payload: dict[str, Any]) -> None:
        if isinstance(payload, dict) and payload.get("phase") == "dmu":
            with ws.lock:
                entry = ws.active_dmu.get(version)
                if entry is not None:
                    entry["progress"] = dict(payload)
            ws.notify("state")

    dmu_spec = {
        "mode": "study_run",
        "run_id": run_id,
        "seq_label": seq_label,
        "project_id": project_id,
        "project_name": str(proj.get("name") or "EasyCAD 工程"),
        "version_id": version,
        "report": report,
        "study": study.model_dump(mode="json"),
        "baseline_report": baseline_report,
        "locked_fingerprints": proj.get("locked_fingerprints") or {},
        "flexible_parts": proj.get("flexible_parts") or [],
        "exempt_overlaps": proj.get("exempt_overlaps") or [],
    }

    try:
        with TemporaryDirectory(prefix="easycad-study-run-") as tmp:
            out = Path(tmp) / "run"
            try:
                run_doc = SandboxRunner().run(
                    "",
                    out,
                    cancel_ev,
                    publish=on_publish,
                    inspection=(files, {"targets": [], "dmu": dmu_spec}),
                )
            except RuntimeError:
                if cancel_ev.is_set():
                    cancelled_doc = {
                        "id": run_id,
                        "seq_label": seq_label,
                        "project_id": project_id,
                        "study_id": study.id,
                        "study_name": study.name,
                        "execution_status": "cancelled",
                        "validity_status": "stale",
                        "engineering_status": "unverified",
                        "counts": {},
                    }
                    save_run_record(ws.ROOT, project_id, cancelled_doc)
                    return cancelled_doc
                raise

            target_dir.mkdir(parents=True, exist_ok=True)
            geo_out = out / "geometry"
            if geo_out.is_dir():
                for child in geo_out.iterdir():
                    if child.is_file() and child.name not in ("report.json", "state.json"):
                        shutil.copy2(child, target_dir / child.name)
    finally:
        with ws.lock:
            ws.active_dmu.pop(version, None)
        ws.notify("state")

    save_run_record(ws.ROOT, project_id, run_doc)
    ws.notify("state")
    return run_doc


@router.post("/api/dmu/runs/execute")
async def api_execute_study_run(req: StudyExecuteRequest):
    study = load_study(ws.ROOT, req.project, req.study_id)
    if study is None:
        raise HTTPException(404, f"找不到算例: {req.study_id}")
    run_doc = await run_in_threadpool(_execute_study_sync, req.project, req.version, study, req.incremental)
    return {"ok": run_doc.get("execution_status") != "cancelled", "run": run_doc}


@router.get("/api/dmu/runs/detail")
def api_get_run_detail(project: str, run_id: str, version: str = ""):
    with ws.lock:
        proj = (ws.data.get("projects") or {}).get(project)
        if proj is None:
            raise HTTPException(404, "找不到指定工程")
        ver = version or ws.head(proj) or ""
        report = ws.read_report(ver) if ver and ver in ws.valid_project_versions(proj) else None

    doc = load_run_record(ws.ROOT, project, run_id)
    if doc is None:
        raise HTTPException(404, f"找不到计算记录: {run_id}")
    st = load_study(ws.ROOT, project, str(doc.get("study_id") or ""))
    if st is not None:
        v_status, v_reasons = evaluate_run_validity(doc, st, ver or None, report)
        doc["validity_status"] = v_status
        doc["stale_reasons"] = v_reasons
    return {"ok": True, "run": doc}


@router.get("/api/dmu/runs/frames")
def api_get_run_frames(
    project: str,
    run_id: str,
    case_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=250, ge=1, le=2000),
    expand: bool = True,
):
    with ws.lock:
        if project not in (ws.data.get("projects") or {}):
            raise HTTPException(404, "找不到指定工程")
    rdir = run_folder(ws.ROOT, project, run_id)
    try:
        data = read_case_frame_slice(rdir, case_id, offset=offset, limit=limit, expand_parts=expand)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"ok": True, **data}


@router.post("/api/dmu/runs/compare")
def api_compare_runs(req: RunCompareRequest):
    with ws.lock:
        proj = (ws.data.get("projects") or {}).get(req.project)
        if proj is None:
            raise HTTPException(404, "找不到指定工程")
    base_doc = load_run_record(ws.ROOT, req.project, req.base_run_id)
    target_doc = load_run_record(ws.ROOT, req.project, req.target_run_id)
    if base_doc is None or target_doc is None:
        raise HTTPException(404, "指定的计算记录不存在")

    b_ver = (base_doc.get("snapshot") or {}).get("model_version_id")
    t_ver = (target_doc.get("snapshot") or {}).get("model_version_id")
    b_rep = ws.read_report(b_ver) if b_ver else None
    t_rep = ws.read_report(t_ver) if t_ver else None
    diff = compare_runs(base_doc, target_doc, base_report=b_rep, target_report=t_rep)
    return {"ok": True, "comparison": diff}


def _generate_envelope_sync(req: EnvelopeGenerateRequest) -> dict[str, Any]:
    proj, report, files = _resolve_revision(req.project, req.version)
    run_doc = load_run_record(ws.ROOT, req.project, req.run_id)
    if run_doc is None:
        raise HTTPException(404, f"找不到计算记录: {req.run_id}")
    rdir = run_folder(ws.ROOT, req.project, req.run_id)
    cases = run_doc.get("cases") or []
    cid = req.case_id or (cases[0]["case_id"] if cases else "")
    if not cid:
        raise HTTPException(422, "当前计算记录没有可提取姿态的工况")
    posed_frames = reconstruct_full_poses_from_cache(rdir, cid)
    if not posed_frames:
        raise HTTPException(422, "找不到该工况的姿态帧缓存")

    serial_frames = [
        {
            "header": hdr,
            "poses": {k: [float(x) for x in mat.reshape(-1)] for k, mat in poses.items()},
        }
        for hdr, poses in posed_frames
    ]
    snap = run_doc.get("snapshot") or {}
    dmu_spec = {
        "mode": "envelope_gen",
        "run_id": req.run_id,
        "study_id": run_doc.get("study_id") or "",
        "case_id": cid,
        "level": req.level.upper(),
        "source_parts": req.parts,
        "posed_frames": serial_frames,
        "safety_margin_mm": float(req.safety_margin_mm),
        "precision": snap.get("precision") or "standard",
        "source_version_id": req.version,
        "source_geometry_hash": snap.get("geometry_hash") or "",
        "parts_meta": report.get("parts") or [],
    }
    with TemporaryDirectory(prefix="easycad-env-") as tmp:
        out = Path(tmp) / "env"
        res = SandboxRunner().run("", out, Event(), inspection=(files, {"targets": [], "dmu": dmu_spec}))
        geo_out = out / "geometry"
        if geo_out.is_dir():
            for child in geo_out.iterdir():
                if child.is_file() and child.name not in ("report.json", "state.json"):
                    shutil.copy2(child, rdir / child.name)

    env_doc = {**res["envelope"], "neighbor_clearances": res.get("neighbor_clearances") or []}
    if req.mount_keepout:
        keepout_key = f"keepout_{env_doc['id']}"
        env_doc["mounted_keepout_key"] = keepout_key
        with ws.lock:
            keepouts = list(proj.get("dmu_keepouts") or [])
            keepouts.append(
                {
                    "key": keepout_key,
                    "envelope_id": env_doc["id"],
                    "run_id": req.run_id,
                    "study_id": run_doc.get("study_id"),
                    "level": env_doc["level"],
                    "source_parts": env_doc["source_parts"],
                    "safety_margin_mm": env_doc["safety_margin_mm"],
                    "bounds_mm": env_doc.get("bounds_mm"),
                    "mesh_file": env_doc.get("mesh_file"),
                    "step_file": env_doc.get("step_file"),
                    "source_version_id": req.version,
                    "source_geometry_hash": snap.get("geometry_hash"),
                }
            )
            proj["dmu_keepouts"] = keepouts
            ws.persist()

    run_doc.setdefault("envelopes", []).append(env_doc)
    save_run_record(ws.ROOT, req.project, run_doc)
    return env_doc


@router.post("/api/dmu/runs/envelope")
async def api_generate_envelope(req: EnvelopeGenerateRequest):
    env_doc = await run_in_threadpool(_generate_envelope_sync, req)
    return {"ok": True, "envelope": env_doc}


def _check_tool_access_sync(req: ToolAccessRequest) -> dict[str, Any]:
    _, _, files = _resolve_revision(req.project, req.version)
    dmu_spec = {
        "mode": "tool_access",
        "target_part": req.target_part,
        "origin": list(req.origin),
        "axis": list(req.axis),
        "tool_kind": req.tool_kind,
        "head_radius_mm": float(req.head_radius_mm),
        "tool_length_mm": float(req.tool_length_mm),
        "tool_thickness_mm": float(req.tool_thickness_mm),
        "sweep_deg": float(req.sweep_deg),
    }
    with TemporaryDirectory(prefix="easycad-tool-") as tmp:
        out = Path(tmp) / "tool"
        return SandboxRunner().run("", out, Event(), inspection=(files, {"targets": [], "dmu": dmu_spec}))


@router.post("/api/dmu/reachability/tool_access")
async def api_check_tool_access(req: ToolAccessRequest):
    res = await run_in_threadpool(_check_tool_access_sync, req)
    return {"ok": True, "result": res}


@router.get("/api/dmu/runs/artifact/{project_id}/{run_id}/{filename}")
def api_get_run_artifact(project_id: str, run_id: str, filename: str):
    if not _ARTIFACT_RE.fullmatch(filename):
        raise HTTPException(404, "非法文件名")
    with ws.lock:
        if project_id not in (ws.data.get("projects") or {}):
            raise HTTPException(404, "找不到指定工程")
    target = run_folder(ws.ROOT, project_id, run_id) / filename
    if not target.is_file() or target.is_symlink():
        raise HTTPException(404, "找不到指定的分析产物")
    ext = target.suffix.lower()
    media = (
        "text/html; charset=utf-8"
        if ext == ".html"
        else ("text/csv; charset=utf-8" if ext == ".csv" else ("application/step" if ext == ".step" else "application/json"))
    )
    return FileResponse(target, media_type=media, headers={"Cache-Control": "no-store"})
