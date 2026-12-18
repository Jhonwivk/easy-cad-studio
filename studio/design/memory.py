"""Persistent modeling experience memory store.

Stores user-confirmed engineering problem/solution pairs under an explicit root
directory (`root / "memories.json"`) with atomic writes and generic lexical +
tag search. Never hardcodes product/industry rules or auto-saves without
explicit confirmation.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path
from threading import RLock
from uuid import uuid4

_STORE_LOCK = RLock()
_TOKEN_RE = re.compile(r"[a-z0-9_.-]+|[\u4e00-\u9fff]+")


def _store_path(root: Path) -> Path:
    return Path(root) / "memories.json"


def _read_items(root: Path) -> list[dict]:
    path = _store_path(root)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return []
    items = raw.get("items") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    return [dict(item) for item in items if isinstance(item, dict) and item.get("id")]


def _write_items(root: Path, items: list[dict]) -> None:
    path = _store_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent,
        mode="w",
        encoding="utf-8",
        prefix=".memories-",
        suffix=".tmp",
        delete=False,
    ) as f:
        tmp_name = f.name
        try:
            json.dump({"version": 1, "items": items}, f, ensure_ascii=False, allow_nan=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    os.replace(tmp_name, path)


def _clean_tags(tags: list[str] | str | None) -> list[str]:
    if tags is None:
        return []
    raw_list = tags.split(",") if isinstance(tags, str) else list(tags)
    out: list[str] = []
    seen: set[str] = set()
    for tag in raw_list:
        clean = str(tag).strip()
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            out.append(clean[:40])
        if len(out) >= 12:
            break
    return out


def _tokenize(text: str) -> tuple[list[str], list[str]]:
    lowered = text.strip().lower()
    if not lowered:
        return [], []
    words: list[str] = []
    bigrams: list[str] = []
    seen_w: set[str] = set()
    seen_b: set[str] = set()
    for tok in _TOKEN_RE.findall(lowered):
        if tok not in seen_w:
            seen_w.add(tok)
            words.append(tok)
        if "\u4e00" <= tok[0] <= "\u9fff" and len(tok) >= 2:
            for i in range(len(tok) - 1):
                bg = tok[i : i + 2]
                if bg not in seen_b:
                    seen_b.add(bg)
                    bigrams.append(bg)
    return words, bigrams


def list_memories(root: Path, *, limit: int = 50) -> list[dict]:
    """Return confirmed memories sorted by most recently updated."""
    cap = max(1, min(int(limit), 200))
    with _STORE_LOCK:
        items = _read_items(root)
    items.sort(key=lambda item: float(item.get("updated_at") or item.get("created_at") or 0), reverse=True)
    return items[:cap]


def search_memories(root: Path, query: str = "", *, limit: int = 20) -> list[dict]:
    """Search confirmed memories by generic keyword + tag relevance."""
    cap = max(1, min(int(limit), 200))
    clean_query = (query or "").strip()
    if not clean_query:
        return list_memories(root, limit=cap)

    q_lower = clean_query.lower()
    words, bigrams = _tokenize(clean_query)
    with _STORE_LOCK:
        items = _read_items(root)

    scored: list[tuple[float, float, dict]] = []
    for item in items:
        title = str(item.get("title") or "").lower()
        problem = str(item.get("problem") or "").lower()
        solution = str(item.get("solution") or "").lower()
        tags = [str(t).lower() for t in (item.get("tags") or [])]
        tag_blob = " ".join(tags)

        score = 0.0
        if q_lower in title:
            score += 10.0
        if any(q_lower == t or q_lower in t for t in tags):
            score += 8.0
        if q_lower in problem:
            score += 6.0
        if q_lower in solution:
            score += 6.0

        for w in words:
            if w in title:
                score += 4.0
            if any(w in t for t in tags):
                score += 4.0
            if w in problem:
                score += 2.5
            if w in solution:
                score += 2.5

        for bg in bigrams:
            if bg in title:
                score += 1.5
            if bg in tag_blob:
                score += 1.5
            if bg in problem:
                score += 1.0
            if bg in solution:
                score += 1.0

        if score > 0:
            ts = float(item.get("updated_at") or item.get("created_at") or 0)
            scored.append((score, ts, item))

    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [row[2] for row in scored[:cap]]


def save_memory(
    root: Path,
    *,
    title: str,
    problem: str,
    solution: str,
    tags: list[str] | None = None,
    project_id: str | None = None,
    project_name: str | None = None,
    source_version: str | None = None,
) -> dict:
    """Persist a new confirmed memory item atomically under root / 'memories.json'."""
    clean_title = (title or "").strip()
    clean_problem = (problem or "").strip()
    clean_solution = (solution or "").strip()
    if not clean_title or not clean_problem or not clean_solution:
        raise ValueError("记忆条目必须包含标题、问题描述和解决方案")

    now = round(time.time(), 3)
    entry = {
        "id": uuid4().hex[:16],
        "title": clean_title[:160],
        "problem": clean_problem[:2000],
        "solution": clean_solution[:2000],
        "tags": _clean_tags(tags),
        "project_id": project_id,
        "project_name": project_name,
        "source_version": source_version,
        "created_at": now,
        "updated_at": now,
    }
    with _STORE_LOCK:
        items = _read_items(root)
        items.append(entry)
        _write_items(root, items)
    return dict(entry)


def delete_memory(root: Path, memory_id: str) -> bool:
    """Delete a confirmed memory item by ID. Returns True if removed."""
    target = (memory_id or "").strip()
    if not target:
        return False
    with _STORE_LOCK:
        items = _read_items(root)
        kept = [item for item in items if item.get("id") != target]
        if len(kept) == len(items):
            return False
        _write_items(root, kept)
    return True
