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


def blank(name):
    return dict(name=name, versions=[], current=None, draft=None, messages=[])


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
    if job and job.get("preview") and job["preview"].get("id"):
        ids.add(job["preview"]["id"])
    return ids


def read_report(ident):
    return json.loads((ROOT / ident / "geometry/report.json").read_bytes()) if ident else None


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
