"""Persistence, deterministic snapshot hashing, and 9-state invalidation engine for DMU Studies & Runs."""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from studio.checks.interference import _select_default_dmu_drivers
from studio.dmu.models import (
    DmuDesignLocks,
    DmuDriverSpec,
    DmuLoadCase,
    DmuRule,
    DmuRunSnapshot,
    DmuSensor,
    DmuStudy,
)
from studio.projects import workspace as ws
from studio.projects.storage import write_json

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,63}$")


def _canon_sha256(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def dmu_project_dir(root: Path, project_id: str) -> Path:
    if not _ID_RE.fullmatch(project_id):
        raise ValueError(f"非法工程标识: {project_id}")
    return root / "dmu_workspace" / project_id


def studies_dir(root: Path, project_id: str) -> Path:
    return dmu_project_dir(root, project_id) / "studies"


def runs_dir(root: Path, project_id: str) -> Path:
    return dmu_project_dir(root, project_id) / "runs"


def run_folder(root: Path, project_id: str, run_id: str) -> Path:
    if not _ID_RE.fullmatch(run_id):
        raise ValueError(f"非法计算记录标识: {run_id}")
    return runs_dir(root, project_id) / run_id


def compute_geometry_hash(report: dict | None) -> str:
    """Deterministic digest over all solid/flexible part fingerprints and bounds."""
    if not isinstance(report, dict):
        return _canon_sha256({})
    parts_digest = []
    for p in sorted((report.get("parts") or []), key=lambda item: str(item.get("key") or "")):
        if not isinstance(p, dict) or p.get("role", "solid") == "reference":
            continue
        parts_digest.append(
            {
                "key": p.get("key"),
                "role": p.get("role", "solid"),
                "fingerprint": p.get("fingerprint"),
                "lo": [round(float(x), 4) for x in (p.get("lo") or [0, 0, 0])],
                "hi": [round(float(x), 4) for x in (p.get("hi") or [0, 0, 0])],
            }
        )
    return _canon_sha256(parts_digest)


def compute_mechanism_hash(assembly: dict | None) -> str:
    """Deterministic digest over grounded parts, active joints (kinds/axes/origins/limits), constraints & couplings."""
    if not isinstance(assembly, dict):
        return _canon_sha256({})
    joints_clean = []
    for j in assembly.get("joints") or []:
        if not isinstance(j, dict):
            continue
        joints_clean.append(
            {
                "a": j.get("a"),
                "b": j.get("b"),
                "kind": j.get("kind"),
                "origin": [round(float(x), 5) for x in j["origin"]] if j.get("origin") else None,
                "axis": [round(float(x), 5) for x in j["axis"]] if j.get("axis") else None,
                "limits": [round(float(x), 5) for x in j["limits"]] if j.get("limits") else None,
            }
        )
    return _canon_sha256(
        {
            "grounded": sorted(str(k) for k in (assembly.get("grounded") or [])),
            "joints": joints_clean,
            "constraints": assembly.get("constraints") or [],
            "couplings": assembly.get("couplings") or [],
        }
    )


def compute_kinematic_hash(study: DmuStudy) -> str:
    """Digest over study parameters that alter solved poses or collision sampling."""
    return _canon_sha256(
        {
            "precision": study.precision,
            "analysis_mode": study.analysis_mode,
            "dynamics_level": study.dynamics_level,
            "include_static_clash": study.include_static_clash,
            "include_disassembly": study.include_disassembly,
            "rpm": study.rpm,
            "external_torque_nmm": study.external_torque_nmm,
            "gravity_mm_s2": list(study.gravity_mm_s2),
            "drivers": [d.model_dump(mode="json") for d in study.drivers],
            "cases": [c.model_dump(mode="json") for c in study.cases if c.enabled],
            "watched_pairs": [sorted(list(p)) for p in study.watched_pairs],
        }
    )


def compute_input_hash(study: DmuStudy) -> str:
    """Full study input digest including kinematic settings, active sensors, and engineering rules."""
    return _canon_sha256(
        {
            "kinematic": compute_kinematic_hash(study),
            "sensors": [s.model_dump(mode="json") for s in study.sensors if s.enabled],
            "rules": [r.model_dump(mode="json") for r in study.rules if r.enabled],
        }
    )


def has_pending_relations(assembly: dict | None) -> bool:
    if not isinstance(assembly, dict):
        return False
    for j in assembly.get("joints") or []:
        if isinstance(j, dict) and (
            j.get("status") in ("inferred", "pending_confirmation") or bool(j.get("ambiguity"))
        ):
            return True
    return False


def build_run_snapshot(
    project_id: str,
    version_id: str,
    report: dict,
    study: DmuStudy,
    *,
    locked_fingerprints: dict[str, Any] | None = None,
) -> DmuRunSnapshot:
    assembly = report.get("assembly") or {}
    tol = 1e-4 if study.precision == "fast" else (1e-6 if study.precision == "standard" else 1e-7)
    base_connectors = {
        p["key"]: p.get("connectors")
        for p in (report.get("parts") or [])
        if isinstance(p, dict) and p.get("key") and p.get("connectors")
    }
    fps = dict(locked_fingerprints or {})
    for p in report.get("parts") or []:
        if isinstance(p, dict) and p.get("key") in study.design_locks.locked_parts and p.get("fingerprint"):
            fps.setdefault(p["key"], p["fingerprint"])
    return DmuRunSnapshot(
        project_id=project_id,
        model_version_id=version_id,
        study_id=study.id,
        study_revision=study.study_revision,
        mechanism_revision=int(assembly.get("revision") or 1),
        driver_revision=study.driver_revision,
        rule_revision=study.rule_revision,
        geometry_hash=compute_geometry_hash(report),
        mechanism_hash=compute_mechanism_hash(assembly),
        kinematic_hash=compute_kinematic_hash(study),
        input_hash=compute_input_hash(study),
        precision=study.precision,
        analysis_mode=study.analysis_mode,
        computation_tolerance=tol,
        study_snapshot=study.model_dump(mode="json"),
        locked_fingerprints=fps,
        baseline_connectors=base_connectors,
        created_at=datetime.now(UTC).isoformat(),
    )


def evaluate_run_validity(
    run_doc: dict[str, Any] | None,
    study: DmuStudy,
    current_version: str | None,
    current_report: dict | None,
) -> tuple[str, list[str]]:
    """Compute live 9-state validity status and specific invalidation reasons for a Run."""
    assembly = (current_report or {}).get("assembly") or {}
    if run_doc is None:
        if has_pending_relations(assembly):
            return "pending_confirmation", ["存在尚未确认的推断配合关系"]
        return "not_run", []

    exec_status = str(run_doc.get("execution_status") or "completed")
    if exec_status == "running":
        return "running", []
    if exec_status in ("failed", "cancelled"):
        return "failed" if exec_status == "failed" else "stale", [f"上次计算状态为 {exec_status}"]

    snap = run_doc.get("snapshot") or {}
    reasons: list[str] = []
    hard_stale = False
    soft_stale = False

    if has_pending_relations(assembly):
        return "pending_confirmation", ["存在尚未确认的推断配合关系"]

    if current_version and snap.get("model_version_id") != current_version:
        cur_geo = compute_geometry_hash(current_report)
        if cur_geo != snap.get("geometry_hash"):
            hard_stale = True
            reasons.append("CAD 模型版本与零件几何已变更")
        else:
            reasons.append("版本标识更新（几何指纹一致）")
    elif current_report is not None:
        if compute_geometry_hash(current_report) != snap.get("geometry_hash"):
            hard_stale = True
            reasons.append("零件几何已发生修改")

    if current_report is not None and compute_mechanism_hash(assembly) != snap.get("mechanism_hash"):
        hard_stale = True
        reasons.append("机构运动副、限位或耦合定义已变更")

    cur_kin = compute_kinematic_hash(study)
    if snap.get("kinematic_hash") and cur_kin != snap.get("kinematic_hash"):
        hard_stale = True
        reasons.append("算例驱动、工况范围或检测精度已修改")

    cur_in = compute_input_hash(study)
    if cur_in != snap.get("input_hash"):
        if not hard_stale:
            soft_stale = True
            reasons.append("工程规则或测量传感器已调整（可基于缓存帧增量重评）")

    if hard_stale:
        return "stale", reasons
    if soft_stale:
        return "partially_stale", reasons
    return "valid", reasons


def build_default_study(project_id: str, report: dict | None, *, locked: list[str] | None = None) -> DmuStudy:
    """Create a sensible initial Study from the current model's declared assembly & CHECKS."""
    now = round(time.time(), 3)
    study_id = f"study_{uuid4().hex[:10]}"
    assembly = (report or {}).get("assembly") or {}
    joints = assembly.get("joints") or []
    drv_indices = _select_default_dmu_drivers(assembly) if joints else []
    if not drv_indices and joints:
        drv_indices = [i for i, j in enumerate(joints) if j.get("kind") in ("revolute", "slider")]

    part_labels = {
        str(p["key"]): str(p.get("label") or p["key"])
        for p in ((report or {}).get("parts") or [])
        if isinstance(p, dict) and p.get("key")
    }
    grounded_set = set(assembly.get("grounded") or [])
    raw_labels = [str(joints[idx].get("label") or f"运动副 #{idx}") for idx in drv_indices[:6]]
    dup_labels = {lbl for lbl in raw_labels if raw_labels.count(lbl) > 1}

    def _display_joint_label(idx: int) -> str:
        j = joints[idx]
        lbl = str(j.get("label") or f"运动副 #{idx}")
        if lbl not in dup_labels:
            return lbl
        base = lbl.split("(")[0].split("（")[0].strip() or lbl
        mover = j.get("b") if j.get("b") not in grounded_set else j.get("a")
        m_lbl = part_labels.get(str(mover or ""), "")
        if m_lbl and len(m_lbl) <= 18:
            return f"J{idx}·{base}({m_lbl})"
        return f"J{idx}·{base}"

    drivers: list[DmuDriverSpec] = []
    cases: list[DmuLoadCase] = []
    for idx in drv_indices[:6]:
        j = joints[idx]
        unit = "deg" if j.get("kind") == "revolute" else "mm"
        lim = j.get("limits") or ((-90.0, 90.0) if unit == "deg" else (-25.0, 25.0))
        lo, hi = float(lim[0]), float(lim[1])
        lbl = _display_joint_label(idx)
        drivers.append(DmuDriverSpec(joint=idx, label=lbl, range=(lo, hi), law="linear", steps=37))
        cases.append(
            DmuLoadCase(
                id=f"case_j{idx}",
                name=f"{lbl} 全行程扫掠 ({lo:g}~{hi:g}{'°' if unit == 'deg' else 'mm'})",
                kind="single_sweep",
                drivers=[idx],
                ranges={str(idx): (lo, hi)},
            )
        )

    if len(drv_indices) >= 2:
        d0, d1 = drv_indices[0], drv_indices[1]
        j0, j1 = joints[d0], joints[d1]
        l0 = j0.get("limits") or (-45.0, 45.0)
        l1 = j1.get("limits") or (-45.0, 45.0)
        cases.append(
            DmuLoadCase(
                id=f"case_grid_{d0}_{d1}",
                name=f"组合工况：{_display_joint_label(d0)} × {_display_joint_label(d1)}",
                kind="multi_grid",
                drivers=[d0, d1],
                ranges={str(d0): (float(l0[0]), float(l0[1])), str(d1): (float(l1[0]), float(l1[1]))},
                grid_steps=7,
            )
        )

    rules: list[DmuRule] = [
        DmuRule(
            id="rule_no_clash",
            code="CLASH-001",
            name="全工况零非预期硬干涉",
            kind="no_clash",
            scope="global",
            min_val=0.0,
            unit="mm3",
            priority=100,
        )
    ]
    sensors: list[DmuSensor] = []
    # Harvest declared CHECKS min_gap / dynamic_gap / stroke / hardpoints_frozen into structured Rules & Sensors
    for r_idx, req in enumerate((report or {}).get("requirements") or [], start=1):
        if not isinstance(req, dict):
            continue
        rk = req.get("kind")
        rkeys = req.get("keys") or []
        if rk in ("min_gap", "dynamic_gap") and len(rkeys) == 2:
            mm_val = float(req.get("mm") or 0.5)
            sid = f"sens_gap_{r_idx}"
            sensors.append(
                DmuSensor(
                    id=sid,
                    name=str(req.get("label") or f"{rkeys[0]}↔{rkeys[1]} 动态间隙"),
                    kind="min_dynamic_gap",
                    part_a=str(rkeys[0]),
                    part_b=str(rkeys[1]),
                    unit="mm",
                )
            )
            rules.append(
                DmuRule(
                    id=f"rule_clr_{r_idx}",
                    code=f"CLR-{r_idx:03d}",
                    name=str(req.get("label") or f"{rkeys[0]}↔{rkeys[1]} 最小间隙 ≥ {mm_val:g} mm"),
                    kind="min_clearance",
                    scope="pair",
                    part_a=str(rkeys[0]),
                    part_b=str(rkeys[1]),
                    min_val=mm_val,
                    unit="mm",
                    priority=50,
                )
            )
        elif rk == "hardpoints_frozen" and rkeys:
            rules.append(
                DmuRule(
                    id=f"rule_hp_{r_idx}",
                    code=f"HP-{r_idx:03d}",
                    name=f"安装硬点保持 ({','.join(str(k) for k in rkeys[:3])})",
                    kind="hardpoints_frozen",
                    scope="global",
                    max_val=float(req.get("tolerance", 0.05)),
                    unit="mm",
                    priority=90,
                )
            )

    # Add a default moving-part displacement sensor if none declared yet
    parts_list = (report or {}).get("parts") or []
    grounded_set = set(assembly.get("grounded") or [])
    if not sensors and joints and len(parts_list) >= 2:
        first_j = joints[drv_indices[0]] if drv_indices else joints[0]
        target_part = first_j.get("b") if first_j.get("b") not in grounded_set else first_j.get("a")
        if target_part:
            sensors.append(
                DmuSensor(
                    id="sens_traj_1",
                    name=f"{target_part} 质心轨迹与行程",
                    kind="point_trajectory",
                    part_a=str(target_part),
                    unit="mm",
                )
            )

    return DmuStudy(
        id=study_id,
        project_id=project_id,
        name="默认全行程数字样机算例",
        description="自动从当前装配运动副与工程要求生成的基准 DMU 算例",
        drivers=drivers,
        cases=cases,
        sensors=sensors,
        rules=rules,
        design_locks=DmuDesignLocks(locked_parts=list(locked or [])),
        created_at=now,
        updated_at=now,
    )


def save_study(root: Path, study: DmuStudy) -> DmuStudy:
    sdir = studies_dir(root, study.project_id)
    sdir.mkdir(parents=True, exist_ok=True)
    study.updated_at = round(time.time(), 3)
    write_json(sdir / f"{study.id}.json", study.model_dump(mode="json"))
    return study


def load_study(root: Path, project_id: str, study_id: str) -> DmuStudy | None:
    if not _ID_RE.fullmatch(study_id):
        return None
    f = studies_dir(root, project_id) / f"{study_id}.json"
    if not f.is_file():
        return None
    return DmuStudy.model_validate(json.loads(f.read_bytes()))


def list_studies(
    root: Path,
    project_id: str,
    *,
    auto_create_report: dict | None = None,
    locked: list[str] | None = None,
) -> list[DmuStudy]:
    sdir = studies_dir(root, project_id)
    items: list[DmuStudy] = []
    if sdir.is_dir():
        for f in sorted(sdir.glob("*.json")):
            try:
                items.append(DmuStudy.model_validate(json.loads(f.read_bytes())))
            except Exception:
                continue
    if not items and auto_create_report is not None and (auto_create_report.get("parts") or []):
        default_st = build_default_study(project_id, auto_create_report, locked=locked)
        save_study(root, default_st)
        items.append(default_st)
    elif items and auto_create_report is not None:
        asm_joints = ((auto_create_report.get("assembly") or {}).get("joints") or [])
        has_movable = any(j.get("kind") in ("revolute", "slider") for j in asm_joints)
        if has_movable and any(not st.drivers and not st.cases for st in items):
            template = build_default_study(project_id, auto_create_report, locked=locked)
            if template.drivers or template.cases:
                for st in items:
                    if not st.drivers and not st.cases:
                        st.drivers = template.drivers
                        st.cases = template.cases
                        st.study_revision += 1
                        save_study(root, st)
    items.sort(key=lambda s: s.created_at)
    return items


def update_study(root: Path, project_id: str, study_id: str, patch: dict[str, Any]) -> DmuStudy:
    existing = load_study(root, project_id, study_id)
    if existing is None:
        raise ValueError(f"找不到算例: {study_id}")
    old_kin = compute_kinematic_hash(existing)
    old_rules = _canon_sha256([r.model_dump(mode="json") for r in existing.rules])
    old_drivers = _canon_sha256([d.model_dump(mode="json") for d in existing.drivers])

    merged = existing.model_dump(mode="json")
    for k, v in patch.items():
        if k in ("id", "project_id", "created_at", "study_revision", "driver_revision", "rule_revision"):
            continue
        merged[k] = v
    updated = DmuStudy.model_validate(merged)

    new_kin = compute_kinematic_hash(updated)
    new_rules = _canon_sha256([r.model_dump(mode="json") for r in updated.rules])
    new_drivers = _canon_sha256([d.model_dump(mode="json") for d in updated.drivers])

    if new_kin != old_kin or new_rules != old_rules or new_drivers != old_drivers:
        updated.study_revision = existing.study_revision + 1
    if new_drivers != old_drivers:
        updated.driver_revision = existing.driver_revision + 1
    if new_rules != old_rules:
        updated.rule_revision = existing.rule_revision + 1

    return save_study(root, updated)


def duplicate_study(root: Path, project_id: str, study_id: str, new_name: str | None = None) -> DmuStudy:
    src = load_study(root, project_id, study_id)
    if src is None:
        raise ValueError(f"找不到源算例: {study_id}")
    now = round(time.time(), 3)
    copy_doc = src.model_dump(mode="json")
    copy_doc["id"] = f"study_{uuid4().hex[:10]}"
    copy_doc["name"] = (new_name or f"{src.name} (副本)")[:80]
    copy_doc["study_revision"] = 1
    copy_doc["created_at"] = now
    copy_doc["updated_at"] = now
    return save_study(root, DmuStudy.model_validate(copy_doc))


def delete_study(root: Path, project_id: str, study_id: str) -> bool:
    if not _ID_RE.fullmatch(study_id):
        return False
    f = studies_dir(root, project_id) / f"{study_id}.json"
    if f.is_file():
        f.unlink()
        return True
    return False


def save_run_record(root: Path, project_id: str, run_doc: dict[str, Any]) -> dict[str, Any]:
    run_id = str(run_doc["id"])
    rdir = run_folder(root, project_id, run_id)
    rdir.mkdir(parents=True, exist_ok=True)
    write_json(rdir / "run.json", run_doc)
    return run_doc


def load_run_record(root: Path, project_id: str, run_id: str) -> dict[str, Any] | None:
    if not _ID_RE.fullmatch(run_id):
        return None
    f = run_folder(root, project_id, run_id) / "run.json"
    if not f.is_file():
        return None
    return json.loads(f.read_bytes())


def list_runs(
    root: Path,
    project_id: str,
    *,
    study_id: str | None = None,
    current_version: str | None = None,
    current_report: dict | None = None,
    studies_by_id: dict[str, DmuStudy] | None = None,
) -> list[dict[str, Any]]:
    rroot = runs_dir(root, project_id)
    if not rroot.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for child in sorted(rroot.iterdir()):
        f = child / "run.json"
        if not f.is_file():
            continue
        try:
            doc = json.loads(f.read_bytes())
        except Exception:
            continue
        sid = str(doc.get("study_id") or "")
        if study_id and sid != study_id:
            continue
        st = (studies_by_id or {}).get(sid) or load_study(root, project_id, sid)
        if st is not None:
            v_state, v_reasons = evaluate_run_validity(doc, st, current_version, current_report)
            doc["validity_status"] = v_state
            doc["stale_reasons"] = v_reasons
        out.append(doc)
    out.sort(key=lambda r: float(r.get("created_ts") or 0.0), reverse=True)
    return out


def summarize_run(doc: dict[str, Any]) -> dict[str, Any]:
    """Lightweight summary for run history lists without large curves/samples payloads."""
    return {
        "id": doc.get("id"),
        "seq_label": doc.get("seq_label"),
        "study_id": doc.get("study_id"),
        "study_name": doc.get("study_name"),
        "model_version_id": (doc.get("snapshot") or {}).get("model_version_id"),
        "study_revision": (doc.get("snapshot") or {}).get("study_revision"),
        "precision": (doc.get("snapshot") or {}).get("precision"),
        "analysis_mode": (doc.get("snapshot") or {}).get("analysis_mode"),
        "execution_status": doc.get("execution_status"),
        "validity_status": doc.get("validity_status"),
        "engineering_status": doc.get("engineering_status"),
        "stale_reasons": doc.get("stale_reasons") or [],
        "created_ts": doc.get("created_ts"),
        "duration_ms": doc.get("duration_ms"),
        "counts": doc.get("counts") or {},
    }


def active_version_for_project(project: dict) -> str:
    return ws.head(project) or ""
