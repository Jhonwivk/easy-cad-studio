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
    model_config = ConfigDict(extra="forbid")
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
    model_config = ConfigDict(extra="forbid")
    kind: Literal["frozen"]
    keys: tuple[str]


def targets(raw):
    rows = []
    if not isinstance(raw, list):
        return [], 1
    for item in raw:
        try:
            if not isinstance(item, dict):
                raise ValidationError.from_exception_data("Target", [])
            kind = item.get("kind")
            if kind == "bore":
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
    return rows, len(raw) - len(rows)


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
):
    folder = root / version
    with _lock:
        if folder in _running:
            return
        _running.add(folder)
    ws.notify("state")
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


def prepare_targets(
    report: dict,
    *,
    locked: list[str] | tuple[str, ...] = (),
    baseline_report: dict | None = None,
    baseline_dir: Path | None = None,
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
    fps = {
        p["key"]: p["fingerprint"]
        for p in (baseline_report or {}).get("parts", [])
        if p.get("fingerprint")
    }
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
):
    token = uuid4().hex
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
            spec = dict(
                targets=rows,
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
