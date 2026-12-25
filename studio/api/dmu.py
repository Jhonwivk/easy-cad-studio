"""Controlled deterministic DMU endpoints: B-Rep auto-mating, confirmation, swept DMU, DFA & Exudyn."""

from __future__ import annotations

import re
import shutil
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat
from starlette.concurrency import run_in_threadpool

from studio.assembly import relations
from studio.geometry.runner import SandboxRunner
from studio.projects import workspace as ws
from studio.projects.artifacts import mesh_path
from studio.projects.storage import write_json

router = APIRouter()

_DMU_MESH_RE = re.compile(r"^(x-dmu|env)-[A-Za-z0-9_-]{1,48}\.json$")
_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,79}$")


class DmuInferRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    version: str
    probe: bool = False


class DmuConfirmRelationsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    version: str
    grounded: list[str] = Field(default_factory=list)
    joints: list[dict[str, Any]] = Field(default_factory=list)
    constraints: list[dict[str, Any]] = Field(default_factory=list)
    couplings: list[dict[str, Any]] = Field(default_factory=list)


class DmuUpdateJointRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    version: str
    index: int = Field(ge=0)
    kind: str = Field(pattern=r"^(rigid|revolute|slider|cylindrical|ball|planar)$")
    limits: tuple[FiniteFloat, FiniteFloat] | None = None


class DynamicsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rpm: FiniteFloat = Field(default=0.0, ge=0.0, le=50000.0)
    external_torque_nmm: FiniteFloat = 0.0
    gravity_mm_s2: tuple[FiniteFloat, FiniteFloat, FiniteFloat] = (0.0, 0.0, -9806.65)
    densities: dict[str, FiniteFloat] | None = None
    samples: int = Field(default=17, ge=3, le=61)


class DmuCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    version: str


class DmuRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str
    version: str
    joint: int | None = Field(default=None, ge=0)
    sweep: bool = True
    find_stop: bool = True
    envelope: bool = False
    disassembly: bool = False
    part_keys: list[str] | None = None
    dynamics: DynamicsConfig | None = None
    min_gap_mm: FiniteFloat = Field(default=0.0, ge=0.0)
    max_step: FiniteFloat | None = Field(default=None, gt=0)
    coupled_joints: list[int] | None = Field(default=None, max_length=6)
    grid_steps: int = Field(default=9, ge=3, le=41)


def _resolve_revision(project_id: str, version: str) -> tuple[dict, dict, dict[str, Path]]:
    with ws.lock:
        project = (ws.data.get("projects") or {}).get(project_id)
        if project is None:
            raise HTTPException(404, "找不到指定工程")
        if version not in ws.valid_project_versions(project):
            raise HTTPException(409, "版本不属于当前工程，请刷新后再试")
        report = ws.read_report(version)
    if not report:
        raise HTTPException(404, "找不到指定版本的几何报告")
    solid_parts = [p for p in report.get("parts") or [] if p.get("role", "solid") in ("solid", "flexible")]
    if not solid_parts:
        raise HTTPException(422, "当前版本没有可分析的实体零件")
    files: dict[str, Path] = {}
    for p in solid_parts:
        key = p["key"]
        if not _KEY_RE.fullmatch(key):
            raise HTTPException(422, f"非法零件标识: {key}")
        brep = mesh_path(version, f"p-{key}.json").with_suffix(".brep")
        if not brep.is_file():
            geo_brep = ws.ROOT / version / "geometry" / f"p-{key}.brep"
            if geo_brep.is_file():
                brep = geo_brep
            else:
                raise HTTPException(422, f"零件 {key} 缺少精确 B-Rep 文件")
        files[key] = brep
    return project, report, files


def _run_infer_sync(version: str, files: dict[str, Path], *, probe: bool = False, parts_meta: list | None = None) -> dict[str, Any]:
    with TemporaryDirectory(prefix="easycad-dmu-infer-") as tmp:
        out = Path(tmp) / "infer"
        spec = {"targets": [], "dmu": {"mode": "infer", "probe": bool(probe), "parts_meta": parts_meta or []}}
        return SandboxRunner().run("", out, Event(), inspection=(files, spec))


def _run_dmu_sync(version: str, report: dict, files: dict[str, Path], req: DmuRunRequest) -> dict[str, Any]:
    assembly = report.get("assembly") or {}
    if (req.sweep or req.dynamics is not None) and (not assembly or not assembly.get("joints")):
        if not req.disassembly:
            raise HTTPException(422, "当前版本未定义运动副，请先自动识别或声明配合关系")

    dynamic_targets = [
        t
        for t in (report.get("requirements") or [])
        if isinstance(t, dict) and t.get("kind") in ("dynamic_gap", "stroke", "hard_stop")
    ]
    dmu_spec: dict[str, Any] = {
        "mode": "run",
        "assembly": assembly,
        "joint": req.joint,
        "sweep": req.sweep,
        "find_stop": req.find_stop,
        "envelope": req.envelope,
        "disassembly": req.disassembly,
        "part_keys": req.part_keys,
        "min_gap_mm": float(req.min_gap_mm),
        "max_step": float(req.max_step) if req.max_step else None,
        "coupled_joints": list(req.coupled_joints or []) or None,
        "grid_steps": int(req.grid_steps),
        "dynamic_targets": dynamic_targets,
        "parts_meta": report.get("parts") or [],
        "dynamics": req.dynamics.model_dump(mode="json") if req.dynamics is not None else None,
    }
    dmu_dir = ws.ROOT / version / "dmu"
    dmu_dir.mkdir(parents=True, exist_ok=True)
    cancel_ev = Event()
    with ws.lock:
        if version in ws.active_dmu:
            raise HTTPException(409, "当前版本已有正在进行的 DMU 任务")
        ws.active_dmu[version] = {
            "cancel": cancel_ev,
            "progress": {"phase": "dmu", "stage": "starting", "detail": "正在启动 DMU 求解…"},
        }
    ws.notify("state")

    def on_publish(payload: dict[str, Any]) -> None:
        if isinstance(payload, dict) and payload.get("phase") == "dmu":
            with ws.lock:
                entry = ws.active_dmu.get(version)
                if entry is not None:
                    entry["progress"] = dict(payload)
            ws.notify("state")

    try:
        with TemporaryDirectory(prefix="easycad-dmu-run-") as tmp:
            out = Path(tmp) / "run"
            try:
                result = SandboxRunner().run(
                    "",
                    out,
                    cancel_ev,
                    publish=on_publish,
                    inspection=(files, {"targets": [], "dmu": dmu_spec}),
                    timeout_s=480.0,
                )
            except RuntimeError:
                if cancel_ev.is_set():
                    return {"status": "cancelled", "cancelled": True, "version": version}
                raise
            geo_out = out / "geometry"
            if geo_out.is_dir():
                for child in geo_out.iterdir():
                    if child.is_file() and _DMU_MESH_RE.fullmatch(child.name):
                        shutil.copy2(child, dmu_dir / child.name)
    finally:
        with ws.lock:
            ws.active_dmu.pop(version, None)
        ws.notify("state")

    result["version"] = version
    result["generated_at"] = round(time.time(), 3)
    write_json(dmu_dir / "dmu_report.json", result)
    ws.notify("state")
    return result


@router.post("/api/dmu/infer")
async def dmu_infer(req: DmuInferRequest):
    _, rep_meta, files = _resolve_revision(req.project, req.version)
    inferred = await run_in_threadpool(_run_infer_sync, req.version, files, probe=req.probe, parts_meta=(rep_meta or {}).get("parts"))
    raw_report_path = ws.ROOT / req.version / "geometry" / "report.json"
    raw_report = {}
    if raw_report_path.is_file():
        import json

        try:
            raw_report = json.loads(raw_report_path.read_bytes())
        except Exception:
            raw_report = {}
    orig_asm = raw_report.get("assembly") if isinstance(raw_report, dict) else None
    has_native = bool(
        isinstance(orig_asm, dict) and (orig_asm.get("joints") or orig_asm.get("constraints"))
    )
    clean_joints = [
        {
            k: v
            for k, v in j.items()
            if k in ("a", "b", "label", "kind", "origin", "axis", "limits") and v is not None
        }
        for j in (inferred.get("joints") or [])
    ]
    geo_dir = ws.ROOT / req.version / "picking-v2"
    if not geo_dir.is_dir():
        geo_dir = ws.ROOT / req.version / "geometry"
    try:
        preview_eval = relations.evaluate(
            {"grounded": inferred.get("grounded") or [], "joints": clean_joints, "constraints": []},
            (raw_report.get("parts") if isinstance(raw_report, dict) else None) or [],
            geo_dir,
        )
        from studio.assembly.solver import diagnose_assembly

        inferred["preview_diagnosis"] = preview_eval.get("diagnosis") or diagnose_assembly(preview_eval)
        inferred["unlinked_count"] = len(preview_eval.get("unlinked") or [])
    except Exception:
        inferred["preview_diagnosis"] = None
        inferred["unlinked_count"] = 0
    inferred["has_native_assembly"] = has_native
    return {"ok": True, "version": req.version, "inferred": inferred}


@router.post("/api/dmu/reset_relations")
def dmu_reset_relations(req: DmuInferRequest):
    """Remove assembly_override.json and restore the version's original declared assembly relations."""
    _resolve_revision(req.project, req.version)
    dmu_dir = ws.ROOT / req.version / "dmu"
    ov_file = dmu_dir / "assembly_override.json"
    rep_file = dmu_dir / "dmu_report.json"
    removed = False
    if ov_file.is_file():
        ov_file.unlink()
        removed = True
    if rep_file.is_file():
        rep_file.unlink()
    ws.notify("state")
    restored = ws.read_report(req.version) or {}
    return {"ok": True, "removed": removed, "version": req.version, "assembly": restored.get("assembly")}


@router.post("/api/dmu/confirm_relations")
def dmu_confirm_relations(req: DmuConfirmRelationsRequest):
    _, report, _ = _resolve_revision(req.project, req.version)
    # Strip inference-only keys before strict Pydantic evaluation in relations.evaluate
    clean_joints = []
    for j in req.joints:
        item = {
            k: v
            for k, v in j.items()
            if k in ("a", "b", "label", "kind", "origin", "axis", "limits") and v is not None
        }
        item["status"] = "confirmed"
        clean_joints.append(item)
    clean_constraints = [
        {
            k: v
            for k, v in m.items()
            if k in ("a", "b", "label", "kind", "face_a", "face_b", "value") and v is not None
        }
        for m in req.constraints
    ]
    raw_def = {
        "grounded": list(req.grounded),
        "joints": clean_joints,
        "constraints": clean_constraints,
        "couplings": list(req.couplings),
    }
    geo_dir = ws.ROOT / req.version / "picking-v2"
    if not geo_dir.is_dir():
        geo_dir = ws.ROOT / req.version / "geometry"
    evaluated = relations.evaluate(raw_def, report.get("parts") or [], geo_dir)
    if evaluated.get("issues"):
        raise HTTPException(422, "；".join(evaluated["issues"]))

    dmu_dir = ws.ROOT / req.version / "dmu"
    dmu_dir.mkdir(parents=True, exist_ok=True)
    write_json(dmu_dir / "assembly_override.json", evaluated)
    # Clear stale dmu_report.json when relations change
    old_rep = dmu_dir / "dmu_report.json"
    if old_rep.is_file():
        old_rep.unlink()
    ws.notify("state")
    return {"ok": True, "version": req.version, "assembly": evaluated}


@router.post("/api/dmu/update_joint")
def dmu_update_joint(req: DmuUpdateJointRequest):
    """Switch an existing joint's kinematic kind (e.g. rigid <-> revolute/slider/cylindrical/ball/planar)."""
    _, report, _ = _resolve_revision(req.project, req.version)
    asm = report.get("assembly") or {}
    joints = list(asm.get("joints") or [])
    if not (0 <= req.index < len(joints)):
        raise HTTPException(422, "指定的运动副序号不存在")

    clean_joints = []
    for idx, j in enumerate(joints):
        item = {
            k: v
            for k, v in j.items()
            if k in ("a", "b", "label", "kind", "origin", "axis", "limits", "saved_limits") and v is not None
        }
        if idx == req.index:
            prev_kind = item.get("kind")
            # Keep the engineer's travel range when temporarily switching to a non-driven joint kind
            if prev_kind in ("revolute", "slider") and item.get("limits") is not None:
                item["saved_limits"] = {**(item.get("saved_limits") or {}), prev_kind: list(item["limits"])}
            item["kind"] = req.kind
            if prev_kind != req.kind:
                kind_cn = {
                    "rigid": "固定副",
                    "revolute": "转动副",
                    "slider": "移动副",
                    "cylindrical": "圆柱副",
                    "ball": "球面副",
                    "planar": "平面副",
                }
                old_lbl = str(item.get("label") or "")
                auto_prefixes = ("固定连接", "固定副", "转动副", "移动副", "圆柱副", "球面副", "平面副")
                if not old_lbl or old_lbl.startswith(auto_prefixes):
                    item["label"] = kind_cn.get(req.kind, req.kind)
            saved = (item.get("saved_limits") or {}).get(req.kind)
            if req.kind == "rigid":
                item.pop("limits", None)
            elif req.limits is not None:
                item["limits"] = [float(req.limits[0]), float(req.limits[1])]
            elif req.kind in ("revolute", "slider"):
                if saved is not None:
                    item["limits"] = list(saved)
                elif item.get("limits") is None or prev_kind != req.kind:
                    item["limits"] = [-90.0, 90.0] if req.kind == "revolute" else [-25.0, 25.0]
            else:
                item.pop("limits", None)
            if req.kind != "rigid":
                item.setdefault("origin", [0.0, 0.0, 0.0])
                item.setdefault("axis", [0.0, 0.0, 1.0])
            item["status"] = "confirmed"
        clean_joints.append(item)

    clean_constraints = [
        {
            k: v
            for k, v in m.items()
            if k in ("a", "b", "label", "kind", "face_a", "face_b", "value") and v is not None
        }
        for m in (asm.get("constraints") or [])
    ]
    raw_def = {
        "grounded": list(asm.get("grounded") or []),
        "joints": clean_joints,
        "constraints": clean_constraints,
        "couplings": list(asm.get("couplings") or []),
    }
    geo_dir = ws.ROOT / req.version / "picking-v2"
    if not geo_dir.is_dir():
        geo_dir = ws.ROOT / req.version / "geometry"
    evaluated = relations.evaluate(raw_def, report.get("parts") or [], geo_dir)
    if evaluated.get("issues"):
        raise HTTPException(422, "；".join(evaluated["issues"]))

    dmu_dir = ws.ROOT / req.version / "dmu"
    dmu_dir.mkdir(parents=True, exist_ok=True)
    write_json(dmu_dir / "assembly_override.json", evaluated)
    old_rep = dmu_dir / "dmu_report.json"
    if old_rep.is_file():
        old_rep.unlink()
    ws.notify("state")
    return {"ok": True, "version": req.version, "assembly": evaluated}


@router.post("/api/dmu/run")
async def dmu_run(req: DmuRunRequest):
    _, report, files = _resolve_revision(req.project, req.version)
    result = await run_in_threadpool(_run_dmu_sync, req.version, report, files, req)
    if result.get("cancelled"):
        return {"ok": False, "cancelled": True, "version": req.version}
    return {"ok": True, "report": result}


@router.post("/api/dmu/cancel")
def dmu_cancel(req: DmuCancelRequest):
    _resolve_revision(req.project, req.version)
    with ws.lock:
        entry = ws.active_dmu.get(req.version)
        if entry is not None:
            entry["cancel"].set()
            return {"ok": True, "cancelled": True, "version": req.version}
    return {"ok": True, "cancelled": False, "version": req.version}


@router.get("/api/dmu/report")
def dmu_report(project: str, version: str):
    _resolve_revision(project, version)
    rep = ws.read_dmu_report(version)
    if rep is None:
        return {"status": "not_run", "version": version}
    return rep


@router.get("/api/dmu/mesh/{ident}/{name}")
def dmu_mesh(ident: str, name: str):
    if not _DMU_MESH_RE.fullmatch(name):
        raise HTTPException(404, "无效 DMU 网格文件名")
    with ws.lock:
        valid = any(ident in ws.valid_project_versions(p) for p in (ws.data.get("projects") or {}).values())
    if not valid:
        raise HTTPException(404, "找不到指定版本")
    target = ws.ROOT / ident / "dmu" / name
    if not target.is_file() or target.is_symlink():
        raise HTTPException(404, "找不到 DMU 网格")
    return FileResponse(target, media_type="application/json", headers={"Cache-Control": "no-store"})
