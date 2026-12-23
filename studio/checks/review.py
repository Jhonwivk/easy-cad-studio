"""Post-turn review service. Each immutable revision owns its evidence and meshes.
Runs independently of the design turn. Partial results never block adopting or editing.
"""

import json
import logging
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError

from studio.geometry.runner import SandboxRunner
from studio.projects import workspace as ws
from studio.projects.artifacts import mesh_path
from studio.projects.storage import write_json

Point3 = tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class Target(BaseModel):
    model_config = ConfigDict(extra="allow")
    mm: FiniteFloat = Field(ge=0)


class MinGap(Target):
    kind: Literal["min_gap"] = "min_gap"
    keys: tuple[str, str]


class Span(Target):
    kind: Literal["span"] = "span"
    keys: tuple[str]
    axis: Literal["X", "Y", "Z"]
    tolerance: FiniteFloat = Field(default=0, ge=0)


class Bore(Target):
    kind: Literal["bore"]
    keys: tuple[str]
    tolerance: FiniteFloat = Field(default=0, ge=0)
    near: Point3 | None = None
    axis: Point3 | None = None


class AxisDistance(Target):
    kind: Literal["axis_distance"]
    keys: tuple[str, str]
    tolerance: FiniteFloat = Field(default=0, ge=0)
    near_a: Point3 | None = None
    near_b: Point3 | None = None


class Frozen(BaseModel):
    model_config = ConfigDict(extra="allow")
    kind: Literal["frozen"]
    keys: tuple[str]


class HardpointsFrozen(BaseModel):
    model_config = ConfigDict(extra="allow")
    kind: Literal["hardpoints_frozen"]
    keys: list[str] = Field(min_length=1)
    tolerance: FiniteFloat = Field(default=0.05, ge=0)


def targets(raw):
    rows = []
    dynamic_skipped = 0
    if not isinstance(raw, list):
        return [], 1
    for item in raw:
        try:
            if not isinstance(item, dict):
                raise ValidationError.from_exception_data("Target", [])
            kind = item.get("kind")
            if kind in ("stroke", "dynamic_gap", "hard_stop"):
                # Evaluated by DMU swept verification; do not penalize as unread static target
                dynamic_skipped += 1
                continue
            if kind == "hardpoints_frozen":
                record = HardpointsFrozen.model_validate(item)
            elif kind == "bore":
                record = Bore.model_validate(item)
            elif kind == "axis_distance":
                record = AxisDistance.model_validate(item)
                if record.keys[0] == record.keys[1] and (record.near_a is None or record.near_b is None):
                    continue
            elif kind == "frozen":
                record = Frozen.model_validate(item)
            elif kind == "span" or "axis" in item:
                record = Span.model_validate(item)
            else:
                record = MinGap.model_validate(item)
                if len(set(record.keys)) != len(record.keys):
                    continue
            rows.append(record.model_dump(mode="json"))
        except ValidationError:
            continue
    return rows, max(0, len(raw) - len(rows) - dynamic_skipped)


_lock = Lock()
_running = set()
_slot = Lock()


def read(folder: Path):
    with _lock:
        if folder in _running:
            return {"status": "running"}
        file = folder / "inspection.json"
        if file.is_file():
            return json.loads(file.read_bytes())
    return None


_EXEMPT_KIND_LABELS = {
    "flexible": "柔性件接触",
    "press_fit": "过盈配合",
    "thread": "螺纹咬合",
    "accepted": "工程师确认允许",
}


def apply_exemptions(
    checks: dict | None,
    *,
    flexible_parts: list[str] | tuple[str, ...] = (),
    exempt_overlaps: list[dict] | tuple[dict, ...] = (),
) -> dict | None:
    """Apply project-level flexible-part & pair exemptions onto a checks snapshot without mutating disk evidence."""
    if not isinstance(checks, dict):
        return checks
    flex_set = {str(k) for k in flexible_parts if isinstance(k, str) and k}
    pair_map: dict[tuple[str, str], dict] = {}
    for item in exempt_overlaps or ():
        if not isinstance(item, dict):
            continue
        a, b = str(item.get("a") or ""), str(item.get("b") or "")
        if a and b and a != b:
            pair_map[tuple(sorted((a, b)))] = item
    if not flex_set and not pair_map:
        return checks

    out = dict(checks)
    raw_pairs = list(checks.get("pairs") or [])
    new_pairs = []
    expected = [dict(e) for e in (checks.get("expected_overlaps") or []) if isinstance(e, dict)]
    seen_exp = {tuple(sorted((str(e.get("a") or ""), str(e.get("b") or "")))) for e in expected}
    for pair in raw_pairs:
        if not isinstance(pair, dict) or pair.get("state") != "overlap":
            new_pairs.append(pair)
            continue
        a, b = str(pair.get("a") or ""), str(pair.get("b") or "")
        key = tuple(sorted((a, b)))
        if a in flex_set or b in flex_set:
            if key not in seen_exp:
                seen_exp.add(key)
                who = a if a in flex_set else b
                exp = dict(
                    pair,
                    state="expected_overlap",
                    source="user_flexible",
                    exemption_kind="flexible",
                    exempt_key=who,
                    reason="柔性件接触",
                )
                exp.pop("mesh", None)
                expected.append(exp)
            continue
        if key in pair_map:
            meta = pair_map[key]
            if key not in seen_exp:
                seen_exp.add(key)
                kind = str(meta.get("kind") or "accepted")
                reason = str(meta.get("reason") or "").strip() or _EXEMPT_KIND_LABELS.get(kind, "工程师确认允许")
                exp = dict(
                    pair,
                    state="expected_overlap",
                    source="user_exempt",
                    exemption_kind=kind,
                    reason=reason,
                )
                exp.pop("mesh", None)
                expected.append(exp)
            continue
        new_pairs.append(pair)
    out["pairs"] = new_pairs
    out["expected_overlaps"] = expected
    return out


def evaluate_hardpoints(rows: list[dict], baseline_report: dict | None, current_report: dict | None) -> list[dict]:
    """Fill hardpoints_frozen rows by comparing connector origins and joint anchors between revisions."""
    import numpy as np

    if not any(r.get("kind") == "hardpoints_frozen" for r in rows):
        return rows
    old_parts = {p["key"]: p for p in (baseline_report or {}).get("parts") or [] if isinstance(p, dict)}
    new_parts = {p["key"]: p for p in (current_report or {}).get("parts") or [] if isinstance(p, dict)}

    def anchors(report: dict | None, key: str) -> dict[str, list[float]]:
        out: dict[str, list[float]] = {}
        for i, j in enumerate(((report or {}).get("assembly") or {}).get("joints") or []):
            if key in (j.get("a"), j.get("b")) and j.get("origin") is not None:
                out[f"joint:{j.get('label') or i}"] = list(j["origin"])
        return out

    out_rows = []
    for row in rows:
        if row.get("kind") != "hardpoints_frozen":
            out_rows.append(row)
            continue
        row = dict(row)
        if baseline_report is None:
            out_rows.append(row)
            continue
        tol = float(row.get("tolerance", 0.05))
        worst = 0.0
        detail: list[dict] = []
        missing = False
        for key in row["keys"]:
            if key not in new_parts:
                missing = True
                continue
            base_pts = {f"connector:{n}": c.get("origin") for n, c in (old_parts.get(key, {}).get("connectors") or {}).items()}
            cur_pts = {f"connector:{n}": c.get("origin") for n, c in (new_parts[key].get("connectors") or {}).items()}
            base_pts.update(anchors(baseline_report, key))
            cur_pts.update(anchors(current_report, key))
            for name, p0 in base_pts.items():
                p1 = cur_pts.get(name)
                if p0 is None:
                    continue
                if p1 is None:
                    missing = True
                    detail.append({"part": key, "point": name, "shift_mm": None})
                    continue
                shift = float(np.linalg.norm(np.asarray(p1, float) - np.asarray(p0, float)))
                worst = max(worst, shift)
                if shift > tol:
                    detail.append({"part": key, "point": name, "shift_mm": round(shift, 5)})
        row["actual"] = "missing" if missing else round(worst, 5)
        row["met"] = (not missing) and worst <= tol
        row["shifted"] = detail[:20]
        out_rows.append(row)
    return out_rows


def schedule(
    root: Path,
    version: str,
    report: dict,
    issue=None,
    *,
    locked: list[str] | None = None,
    baseline_fingerprints: dict[str, dict] | None = None,
    flexible_parts: list[str] | None = None,
    exempt_overlaps: list[dict] | None = None,
    baseline_report: dict | None = None,
    min_gap_mm: float = 0.0,
):
    folder = root / version
    with _lock:
        if folder in _running:
            return
        _running.add(folder)
    ws.notify("state")
    extra = {
        "baseline_report": baseline_report,
        "interface_drifts": compute_interface_drifts(baseline_report, report) if baseline_report else [],
        "min_gap_mm": float(min_gap_mm or 0.0),
    }
    Thread(
        target=_review,
        args=(
            folder,
            report,
            issue,
            locked or [],
            baseline_fingerprints or {},
            flexible_parts or [],
            exempt_overlaps or [],
            extra,
        ),
        daemon=True,
    ).start()


def _legacy_brep_path(baseline_dir: Path, key: str) -> Path | None:
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,79}", key):
        return None
    for sub in ("picking-v2", "geometry"):
        cand = baseline_dir / sub / f"p-{key}.brep"
        if cand.is_file() and not cand.is_symlink():
            return cand
    return None


def compute_interface_drifts(
    baseline_report: dict | None,
    current_report: dict | None,
    *,
    pos_tol_mm: float = 0.05,
    ang_tol_deg: float = 0.25,
) -> list[dict]:
    """Detect unintended shifts in named Connectors or joint anchor hardpoints on modified parts."""
    if not baseline_report or not current_report:
        return []
    import math

    import numpy as np

    old_parts = {p["key"]: p for p in (baseline_report.get("parts") or []) if isinstance(p, dict) and p.get("key")}
    new_parts = {p["key"]: p for p in (current_report.get("parts") or []) if isinstance(p, dict) and p.get("key")}
    drifts: list[dict] = []

    # 1. Compare named Connectors on parts present in both revisions whose shape changed
    for key, np_part in new_parts.items():
        op_part = old_parts.get(key)
        if not op_part:
            continue
        if op_part.get("fingerprint") == np_part.get("fingerprint"):
            continue
        old_conns = op_part.get("connectors") or {}
        new_conns = np_part.get("connectors") or {}
        for cname, oc in old_conns.items():
            nc = new_conns.get(cname)
            if nc is None:
                drifts.append(
                    {
                        "part": key,
                        "interface": cname,
                        "kind": "connector_missing",
                        "shift_mm": None,
                        "angle_deg": None,
                        "detail": f"零件 {key} 修改后丢失了原装配连接器 {cname}",
                    }
                )
                continue
            o0 = np.asarray(oc.get("origin") or [0, 0, 0], dtype=np.float64)
            o1 = np.asarray(nc.get("origin") or [0, 0, 0], dtype=np.float64)
            shift = float(np.linalg.norm(o1 - o0))
            z0 = np.asarray(oc.get("z_axis") or [0, 0, 1], dtype=np.float64)
            z1 = np.asarray(nc.get("z_axis") or [0, 0, 1], dtype=np.float64)
            n0, n1 = float(np.linalg.norm(z0)), float(np.linalg.norm(z1))
            ang = (
                math.degrees(math.acos(max(-1.0, min(1.0, abs(float(np.dot(z0 / n0, z1 / n1)))))))
                if (n0 > 1e-9 and n1 > 1e-9)
                else 0.0
            )
            if shift > pos_tol_mm or ang > ang_tol_deg:
                drifts.append(
                    {
                        "part": key,
                        "interface": cname,
                        "kind": "connector_shifted",
                        "shift_mm": round(shift, 4),
                        "angle_deg": round(ang, 4),
                        "detail": f"连接器 {key}.{cname} 偏移 {shift:.3f} mm / {ang:.2f}°",
                    }
                )
    return drifts


def prepare_targets(
    report: dict,
    *,
    locked: list[str] | tuple[str, ...] = (),
    baseline_report: dict | None = None,
    baseline_dir: Path | None = None,
    locked_fingerprints: dict[str, dict] | None = None,
) -> tuple[list[dict], int, dict[str, dict]]:
    """Safely merge declared CHECKS with locked parts and extract baseline fingerprints."""
    raw_reqs = list(report.get("requirements") or [])
    existing_frozen = {
        r["keys"][0]
        for r in raw_reqs
        if isinstance(r, dict)
        and r.get("kind") == "frozen"
        and isinstance(r.get("keys"), (list, tuple))
        and len(r["keys"]) == 1
        and isinstance(r["keys"][0], str)
    }
    for key in locked:
        if isinstance(key, str) and key and key not in existing_frozen:
            raw_reqs.append({"kind": "frozen", "keys": [key]})
    rows, unread = targets(raw_reqs)
    fps = dict(locked_fingerprints or {})
    for p in (baseline_report or {}).get("parts", []):
        if p.get("fingerprint") and p["key"] not in fps:
            fps[p["key"]] = p["fingerprint"]
    if baseline_dir is not None:
        needed = [row["keys"][0] for row in rows if row.get("kind") == "frozen" and row["keys"][0] not in fps]
        if needed:
            from build123d import Compound

            from studio.geometry.measure import resolve
            from studio.geometry.mesh import part_fingerprint

            for key in needed:
                brep = _legacy_brep_path(baseline_dir, key)
                if brep is None:
                    try:
                        cand = mesh_path(baseline_dir.name, f"p-{key}.json").with_suffix(".brep")
                        if cand.is_file() and not cand.is_symlink():
                            brep = cand
                    except Exception:
                        brep = None
                if brep is None:
                    continue
                try:
                    (raw,) = resolve([(brep, "part", 0)])
                    fps[key] = part_fingerprint(Compound.cast(raw))
                except Exception:
                    continue
    return rows, unread, fps


def _review(
    folder,
    report,
    issue,
    locked=(),
    baseline_fingerprints=None,
    flexible_parts=(),
    exempt_overlaps=(),
    extra=None,
):
    token = uuid4().hex
    extra = extra or {}
    try:
        with _slot, TemporaryDirectory(dir=folder) as tmp:
            parts_checked = [p for p in report["parts"] if p.get("role", "solid") in ("solid", "flexible")]
            keys = [p["key"] for p in parts_checked]
            if not keys or any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,79}", k) for k in keys):
                raise ValueError("零件标识不可用")
            files = {k: mesh_path(folder.name, f"p-{k}.json").with_suffix(".brep") for k in keys}
            flex_set = {str(k) for k in (flexible_parts or ()) if isinstance(k, str)}
            part_roles = {
                p["key"]: ("flexible" if p["key"] in flex_set else p.get("role", "solid"))
                for p in parts_checked
            }
            allow_interference = [
                [p["key"], other]
                for p in parts_checked
                for other in (p.get("allow_interference_with") or [])
            ]
            for ex in exempt_overlaps or ():
                if isinstance(ex, dict) and ex.get("a") and ex.get("b"):
                    allow_interference.append([str(ex["a"]), str(ex["b"])])
            rows, unread, _ = prepare_targets(report, locked=locked)
            rows = evaluate_hardpoints(rows, extra.get("baseline_report"), report)
            spec = dict(
                targets=rows,
                min_gap_mm=float(extra.get("min_gap_mm") or report.get("min_gap_mm") or 0.0),
                interface_drifts=extra.get("interface_drifts") or [],
                focus=[issue["a"], issue["b"]] if issue else None,
                baseline_fingerprints=baseline_fingerprints or {},
                part_roles=part_roles,
                allow_interference=allow_interference,
                assembly=report.get("assembly"),
                mate_specs=report.get("mate_specs"),
            )
            out = Path(tmp) / "scan"
            result = SandboxRunner().run("", out, Event(), inspection=(files, spec))
            result.update(
                token=token,
                unread=unread,
                status="partial" if result["unknown"] or result["invalid"] else "done",
            )
            if issue:
                result["recheck"]["previous"] = issue.get("overlap")
            for pair in result["pairs"]:
                if name := pair.get("mesh"):
                    new = f"check-{token}-{name}"
                    (out / "geometry" / name).rename(folder / new)
                    pair["mesh"] = new
            if result.get("recheck"):
                result["recheck"].pop("mesh", None)
    except Exception as exc:
        logging.getLogger(__name__).exception("Inspection %s failed", token)
        message = "检查进程未完成" if isinstance(exc, RuntimeError) else "无法读取或计算几何"
        result = dict(status="error", error=f"{message}。原模型仍可使用，请重新检查。")
    try:
        write_json(folder / "inspection.json", dict(result, issue=issue))
    finally:
        with _lock:
            _running.discard(folder)
        ws.notify("state")
