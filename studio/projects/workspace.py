"""Single-user version state. Own the active project and serialize head changes."""

import asyncio
import json
import time
from contextlib import asynccontextmanager
from threading import Event, RLock
from uuid import uuid4

from fastapi import HTTPException

from studio.geometry.mesh import classify_change

from .storage import BASE, PROJECTS, initialize, write_json

ROOT = PROJECTS
lock = RLock()
data = {}
job = None
active_dmu: dict[str, dict] = {}
last_timeline = None
stop = Event()
stream_seq = 0
_subscribers: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = set()


def notify(kind: str = "state") -> int:
    """Wake all active SSE subscribers with the latest monotonic event sequence and kind."""
    global stream_seq
    with lock:
        stream_seq += 1
        seq = stream_seq
        targets = list(_subscribers)
    for loop, queue in targets:
        def _push(q=queue, item=(seq, kind)):
            if q.full():
                try:
                    prev_seq, prev_kind = q.get_nowait()
                    # Coalesce: if either was a full 'state' update, keep 'state'
                    merged_kind = "state" if (prev_kind == "state" or item[1] == "state") else item[1]
                    q.put_nowait((item[0], merged_kind))
                    return
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(item)
            except asyncio.QueueFull:
                pass

        try:
            loop.call_soon_threadsafe(_push)
        except RuntimeError:
            pass
    return seq


def subscribe(loop: asyncio.AbstractEventLoop) -> asyncio.Queue:
    queue: asyncio.Queue = asyncio.Queue(maxsize=1)
    with lock:
        _subscribers.add((loop, queue))
    return queue


def unsubscribe(loop: asyncio.AbstractEventLoop, queue: asyncio.Queue) -> None:
    with lock:
        _subscribers.discard((loop, queue))


def upsert_job_step(step: dict) -> None:
    """Insert or refresh an engineering action step in-place inside ws.job['steps']."""
    with lock:
        if not job:
            return
        steps: list[dict] = job.setdefault("steps", [])
        sid = step["id"]
        now = time.time()
        for existing in steps:
            if existing["id"] == sid:
                started = existing.get("_started_ts", existing.get("ts", now))
                existing.update({k: v for k, v in step.items() if v is not None})
                if existing.get("state") in ("done", "warn", "error") and existing.get("duration_ms") is None:
                    existing["duration_ms"] = max(1, int((now - started) * 1000))
                return
        entry = {
            "ts": round(now, 3),
            "_started_ts": now,
            "state": "running",
            "detail": "",
            "parts": [],
            "duration_ms": None,
            **{k: v for k, v in step.items() if v is not None},
        }
        steps.append(entry)
        if len(steps) > 48:
            del steps[:-48]


def upsert_job_thinking(entry: dict) -> None:
    """Insert or update a chronological thinking entry inside ws.job['thinking_entries']."""
    with lock:
        if not job:
            return
        entries: list[dict] = job.setdefault("thinking_entries", [])
        started_map: dict[str, float] = job.setdefault("_thinking_started", {})
        eid = str(entry.get("id") or f"think-{len(entries)}")
        now = time.time()
        target = None
        for existing in entries:
            if existing.get("id") == eid:
                target = existing
                break
        if target is not None:
            started = started_map.setdefault(eid, now)
            for k, v in entry.items():
                if v is not None:
                    target[k] = v
            if "seq" not in target:
                target["seq"] = len(entries)
            if target.get("duration_ms") is None and target.get("active") is False:
                target["duration_ms"] = max(1, int((now - started) * 1000))
        else:
            seq = entry.get("seq")
            if seq is None:
                seq = max((int(e.get("seq") or 0) for e in entries), default=0) + 1
            started_map[eid] = now
            item = {
                "id": eid,
                "text": "",
                "active": True,
                "seq": int(seq),
                **{k: v for k, v in entry.items() if v is not None},
            }
            item["id"] = eid
            item["seq"] = int(item.get("seq") or seq)
            if item.get("duration_ms") is None and item.get("active") is False:
                item["duration_ms"] = 1
            entries.append(item)
            if len(entries) > 64:
                del entries[:-64]
        entries.sort(key=lambda e: int(e.get("seq") or 0))
        non_empty = [str(e.get("text") or "").strip() for e in entries if str(e.get("text") or "").strip()]
        if non_empty:
            job["thinking"] = "\n\n".join(non_empty)
        job["thinking_active"] = any(bool(e.get("active")) for e in entries)
        total_ms = 0
        for e in entries:
            if e.get("duration_ms") is not None:
                total_ms += int(e["duration_ms"])
            elif e.get("active"):
                started = started_map.get(str(e.get("id") or ""))
                if started is not None:
                    total_ms += max(1, int((now - started) * 1000))
        if total_ms > 0:
            job["thinking_ms"] = max(int(job.get("thinking_ms") or 0), total_ms)


def finalize_job_thinking() -> None:
    """Mark all thinking entries in ws.job as inactive without discarding history."""
    with lock:
        if not job:
            return
        now = time.time()
        started_map: dict[str, float] = job.get("_thinking_started") or {}
        entries: list[dict] = job.get("thinking_entries") or []
        total_ms = 0
        for entry in entries:
            if entry.get("active"):
                entry["active"] = False
                if entry.get("duration_ms") is None:
                    started = started_map.get(str(entry.get("id") or ""))
                    if started is not None:
                        entry["duration_ms"] = max(1, int((now - started) * 1000))
            if entry.get("duration_ms") is not None:
                total_ms += int(entry["duration_ms"])
        job["thinking_active"] = False
        if total_ms > 0:
            job["thinking_ms"] = max(int(job.get("thinking_ms") or 0), total_ms)


def blank(name, *, custom_name: bool = False):
    return dict(
        name=name,
        custom_name=custom_name,
        versions=[],
        current=None,
        draft=None,
        messages=[],
        evolution=[],
    )


def persist():
    write_json(ROOT / "state.json", data)
    notify("state")


@asynccontextmanager
async def lifespan(_):
    global data
    initialize(ROOT, BASE / ".studio" if ROOT == PROJECTS else None)
    db = ROOT / "state.json"
    if db.exists():
        data = json.loads(db.read_bytes())
    else:
        ident = uuid4().hex
        data = {"active": ident, "projects": {ident: blank("新设计")}}
        persist()
    stop.clear()
    yield
    stop.set()


def current():
    return data["projects"][data["active"]]


def head(project):
    draft = project["draft"]
    return draft["id"] if draft else project["current"]


def check(req):
    if job or req.project != data["active"] or req.version != head(current()):
        raise HTTPException(409, "当前版本已变更或正在计算，请刷新再试")


def model_tree(report, name):
    if report.get("roots"):
        return report["roots"]
    leaves = [dict(key=p["key"], children=[]) for p in report["parts"]]
    return leaves if len(leaves) < 2 else [dict(key="@root", label=name, children=leaves)]


def previous_id(project):
    draft = project["draft"]
    return draft.get("parent") if draft else None


def valid_project_versions(project) -> set[str]:
    """Return all valid readable revision IDs belonging to the active project (including live preview)."""
    ids: set[str] = set()
    if project.get("current"):
        ids.add(project["current"])
    if project.get("draft") and project["draft"].get("id"):
        ids.add(project["draft"]["id"])
        if project["draft"].get("parent"):
            ids.add(project["draft"]["parent"])
    for v in project.get("versions") or []:
        if v.get("id"):
            ids.add(v["id"])
    for c in project.get("candidates") or []:
        if c.get("id"):
            ids.add(c["id"])
        if c.get("parent"):
            ids.add(c["parent"])
    for step in project.get("evolution") or []:
        if isinstance(step, dict) and step.get("revision"):
            ids.add(step["revision"])
    if job and job.get("preview") and job["preview"].get("id"):
        ids.add(job["preview"]["id"])
    return ids


def apply_appearance(ident: str, report: dict | None) -> dict | None:
    """Overlay per-revision appearance.json overrides onto report['parts'] without mutating missing fields."""
    if not ident or not report or not isinstance(report, dict):
        return report
    path = ROOT / ident / "appearance.json"
    if not path.is_file():
        return report
    try:
        overrides = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return report
    if not isinstance(overrides, dict) or not overrides:
        return report
    parts = report.get("parts")
    if not isinstance(parts, list):
        return report
    updated_parts = []
    changed = False
    for part in parts:
        if isinstance(part, dict) and part.get("key") in overrides:
            ov = overrides[part["key"]]
            if isinstance(ov, dict):
                patched = dict(part)
                if ov.get("material"):
                    patched["material"] = ov["material"]
                if ov.get("color"):
                    patched["color"] = ov["color"]
                updated_parts.append(patched)
                changed = True
                continue
        updated_parts.append(part)
    if not changed:
        return report
    out = dict(report)
    out["parts"] = updated_parts
    return out


def apply_assembly_override(ident: str, report: dict | None) -> dict | None:
    """Overlay user-confirmed DMU relations from dmu/assembly_override.json without mutating geometry/report.json."""
    if not ident or not report or not isinstance(report, dict):
        return report
    path = ROOT / ident / "dmu" / "assembly_override.json"
    if not path.is_file():
        return report
    try:
        assembly = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return report
    if not isinstance(assembly, dict):
        return report
    orig_asm = report.get("assembly")
    has_native = bool(
        isinstance(orig_asm, dict) and (orig_asm.get("joints") or orig_asm.get("constraints"))
    )
    out = dict(report)
    out["assembly"] = {**assembly, "overridden": True, "has_native_assembly": has_native}
    return out


def read_dmu_report(ident: str | None) -> dict | None:
    if not ident:
        return None
    with lock:
        running = active_dmu.get(ident)
        if running is not None:
            return {
                "status": "running",
                "version": ident,
                "progress": dict(running.get("progress") or {}),
            }
    path = ROOT / ident / "dmu" / "dmu_report.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None


def read_report(ident):
    if not ident:
        return None
    report = json.loads((ROOT / ident / "geometry/report.json").read_bytes())
    report = apply_appearance(ident, report)
    return apply_assembly_override(ident, report)


def _resolve_project(project_or_id: dict | str | None) -> dict | None:
    if isinstance(project_or_id, dict):
        return project_or_id
    if isinstance(project_or_id, str):
        return (data.get("projects") or {}).get(project_or_id)
    return None


def _report_stats(revision: str, report: dict | None) -> tuple[int, list[str]]:
    rep = report
    if rep is None and revision:
        try:
            if (ROOT / revision / "geometry/report.json").is_file():
                rep = read_report(revision)
        except (OSError, ValueError):
            rep = None
    parts = (rep or {}).get("parts") if isinstance(rep, dict) else None
    if not isinstance(parts, list):
        return 0, []
    labels = [
        str(p.get("label") or p.get("key"))
        for p in parts[:12]
        if isinstance(p, dict) and (p.get("label") or p.get("key"))
    ]
    return len(parts), labels


def append_evolution_step(
    project_id: dict | str | None,
    *,
    revision: str,
    title: str,
    kind: str,
    report: dict | None = None,
    parent_revision: str | None = None,
) -> dict | None:
    """Append a deduplicated modeling evolution step to project['evolution']."""
    with lock:
        project = _resolve_project(project_id)
        if project is None or not revision:
            return None
        evo: list[dict] = project.setdefault("evolution", [])
        for existing in evo:
            if isinstance(existing, dict) and existing.get("revision") == revision:
                return existing
        seq = max((int(s.get("seq") or 0) for s in evo if isinstance(s, dict)), default=0) + 1
        parts_count, labels = _report_stats(revision, report)
        step = {
            "id": f"evo-{seq}-{revision[:8]}",
            "seq": seq,
            "revision": revision,
            "title": (title or "").strip()[:80] or f"步骤 {seq}",
            "kind": kind,
            "parts_count": parts_count,
            "labels": labels,
            "timestamp": round(time.time(), 3),
            "parent_revision": parent_revision,
        }
        evo.append(step)
        return step


def project_evolution(project: dict) -> list[dict]:
    """Return recorded project['evolution'], or synthesize chronologically from versions + candidates."""
    existing = project.get("evolution")
    if isinstance(existing, list) and existing:
        return [dict(step) for step in existing if isinstance(step, dict)]
    steps: list[dict] = []
    seen: set[str] = set()
    seq = 0
    now = round(time.time(), 3)
    prev_rev: str | None = None
    for idx, rev_info in enumerate(project.get("versions") or []):
        if not isinstance(rev_info, dict):
            continue
        rev = rev_info.get("id")
        if not rev or rev in seen:
            continue
        seen.add(rev)
        seq += 1
        parts_count, labels = _report_stats(rev, None)
        kind = "import" if idx == 0 and (rev_info.get("name") == "原始 STEP" or (ROOT / rev / "inputs.json").is_file()) else "accepted"
        steps.append(
            {
                "id": f"evo-{seq}-{rev[:8]}",
                "seq": seq,
                "revision": rev,
                "title": (rev_info.get("name") or "").strip()[:80] or f"版本 {seq}",
                "kind": kind,
                "parts_count": parts_count,
                "labels": labels,
                "timestamp": now,
                "parent_revision": prev_rev,
            }
        )
        prev_rev = rev
    cand_items = list(project.get("candidates") or [])
    draft = project.get("draft")
    if isinstance(draft, dict) and draft.get("id") and all(c.get("id") != draft["id"] for c in cand_items if isinstance(c, dict)):
        cand_items.append(draft)
    for cand in cand_items:
        if not isinstance(cand, dict):
            continue
        rev = cand.get("id")
        if not rev or rev in seen:
            continue
        seen.add(rev)
        seq += 1
        parts_count, labels = _report_stats(rev, None)
        steps.append(
            {
                "id": f"evo-{seq}-{rev[:8]}",
                "seq": seq,
                "revision": rev,
                "title": (cand.get("name") or "").strip()[:80] or f"候选 {seq}",
                "kind": "candidate",
                "parts_count": parts_count,
                "labels": labels,
                "timestamp": now,
                "parent_revision": cand.get("parent") or prev_rev,
            }
        )
    return steps


def input_revision(ident):
    file = ROOT / ident / "inputs.json" if ident else None
    return json.loads(file.read_bytes())["input_revision"] if file and file.is_file() else None


def summarize_revision_diff(prev_report: dict | None, next_report: dict | None) -> dict:
    before = {p["key"]: p for p in (prev_report or {}).get("parts", [])}
    after = {p["key"]: p for p in (next_report or {}).get("parts", [])}
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed, moved = [], []
    unchanged = 0
    for key in sorted(set(before) & set(after)):
        state = classify_change(before[key].get("fingerprint"), after[key].get("fingerprint"))
        if state == "unchanged":
            unchanged += 1
        elif state == "moved":
            moved.append(key)
        else:
            changed.append(key)
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "moved": moved,
        "unchanged_count": unchanged,
    }


def record_ledger(
    project: dict,
    *,
    decision: str,
    draft: dict,
    prev_report: dict | None,
    next_report: dict | None,
) -> dict:
    entry = {
        "version": draft["id"],
        "decision": decision,
        "intent": draft.get("name", ""),
        "diff": summarize_revision_diff(prev_report, next_report),
    }
    ledger = project.setdefault("ledger", [])
    ledger.append(entry)
    if len(ledger) > 24:
        del ledger[:-24]
    return entry
