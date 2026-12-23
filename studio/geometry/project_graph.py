"""Modular multi-file CAD project discovery, dependency hashing, and per-part sandbox cache.

Supports both legacy single-file `model.py` and modular complex assemblies:
  - `skeleton.py` (optional shared hardpoints & parameters)
  - `parts/<slug>.py` (independent local-frame PartDef modules)
  - `assembly.py` (instancing, mirroring, and Mate Connector assembly)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from uuid import uuid4

CACHE_SCHEMA_VERSION = "part-cache-v2"
_SAFE_SLUG = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,79}$")
_SAFE_SEG = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,79}$")
_MAX_FILE_BYTES = 2_000_000
_RESERVED_TOP_NAMES = {
    "studio",
    "studio.py",
    "worker.py",
    "context.json",
    "inputs.json",
    "appearance.json",
    "project_files.json",
    "design.json",
    "inspect.json",
    "part_cache",
    "geometry",
}


def _iter_user_project_paths(work: Path) -> list[tuple[str, Path]]:
    """Discover all non-hidden user .py and .json modules in `work` (up to 4 directory levels)."""
    if not work.is_dir() or work.is_symlink():
        return []
    found: list[tuple[str, Path]] = []

    def _walk(cur: Path, rel_parts: tuple[str, ...]) -> None:
        if len(rel_parts) > 4:
            return
        try:
            entries = sorted(cur.iterdir(), key=lambda p: p.name)
        except OSError:
            return
        for entry in entries:
            name = entry.name
            if name.startswith(".") or name == "__pycache__" or entry.is_symlink():
                continue
            if not rel_parts and name in _RESERVED_TOP_NAMES:
                continue
            if not _SAFE_SEG.fullmatch(name):
                continue
            next_parts = (*rel_parts, name)
            if entry.is_dir():
                _walk(entry, next_parts)
            elif entry.is_file() and entry.suffix.lower() in (".py", ".json"):
                rel = "/".join(next_parts)
                found.append((rel, entry))

    _walk(work, ())
    return found


def is_modular_workspace(work: Path) -> bool:
    """True when `assembly.py` exists OR auxiliary `.py`/`.json` modules exist alongside `model.py`."""
    asm = work / "assembly.py"
    if asm.is_file() and not asm.is_symlink():
        return True
    for rel, _ in _iter_user_project_paths(work):
        if rel != "model.py":
            return True
    return False


def _safe_read_text(path: Path) -> str:
    if path.is_symlink():
        raise ValueError(f"设计文件不能为符号链接: {path.name}")
    if path.stat().st_size > _MAX_FILE_BYTES:
        raise ValueError(f"源码文件过大: {path.name}")
    return path.read_text(encoding="utf-8")


def collect_project_files(work: Path) -> dict[str, str]:
    """Read all user Python/JSON project files (`model.py`, `assembly.py`, `parts/*.py`, custom modules)."""
    files: dict[str, str] = {}
    for rel, path in _iter_user_project_paths(work):
        files[rel] = _safe_read_text(path)
    return files


def project_fingerprint(work: Path) -> str:
    """Deterministic SHA-256 fingerprint across all active project sources (modular or single-file)."""
    h = hashlib.sha256()
    if is_modular_workspace(work):
        files = collect_project_files(work)
        h.update(b"modular\0")
        for rel in sorted(files):
            h.update(rel.encode("utf-8") + b"\0" + files[rel].encode("utf-8") + b"\0")
        return h.hexdigest()
    model = work / "model.py"
    if model.is_file() and not model.is_symlink():
        h.update(b"single\0")
        h.update(_safe_read_text(model).encode("utf-8"))
        return h.hexdigest()
    return ""


def project_mtime_signature(work: Path) -> tuple[tuple[str, int], ...]:
    """Fast mtime_ns signature for debounced live-preview watching across all user project files."""
    items: list[tuple[str, int]] = []
    for rel, path in _iter_user_project_paths(work):
        try:
            items.append((rel, path.stat().st_mtime_ns))
        except OSError:
            pass
    return tuple(items)


def compute_part_cache_keys(project_files: dict[str, str]) -> dict[str, str]:
    """Compute dependency-aware cache hash for every `parts/<slug>.py` (invalidated by shared helpers)."""
    shared_h = hashlib.sha256()
    for rel in sorted(project_files):
        if rel in ("assembly.py", "model.py") or rel.startswith("parts/"):
            continue
        shared_h.update(rel.encode("utf-8") + b"\0" + project_files[rel].encode("utf-8") + b"\0")
    shared_sig = shared_h.hexdigest()
    keys: dict[str, str] = {}
    for rel, src in project_files.items():
        if not rel.startswith("parts/") or not rel.endswith(".py") or "/" in rel[len("parts/") :]:
            continue
        slug = rel[len("parts/") : -3]
        if not _SAFE_SLUG.fullmatch(slug):
            continue
        digest = hashlib.sha256(
            f"{CACHE_SCHEMA_VERSION}\0{shared_sig}\0{src}".encode("utf-8")
        ).hexdigest()[:24]
        keys[slug] = digest
    return keys


def stage_part_cache(cache_dir: Path | None, cache_keys: dict[str, str], run_folder: Path) -> dict[str, bool]:
    """Copy hit cached PartDef artifacts into `run_folder/part_cache/` (read-only inside sandbox)."""
    hits: dict[str, bool] = {}
    if cache_dir is None or not cache_dir.is_dir():
        return {slug: False for slug in cache_keys}
    dest = run_folder / "part_cache"
    for slug, digest in cache_keys.items():
        brep = cache_dir / f"{digest}.brep"
        meta = cache_dir / f"{digest}.meta.json"
        if brep.is_file() and meta.is_file():
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(brep, dest / f"{slug}.brep")
            shutil.copyfile(meta, dest / f"{slug}.meta.json")
            hits[slug] = True
        else:
            hits[slug] = False
    return hits


def _atomic_copy(src: Path, dst: Path) -> None:
    tmp = dst.with_name(f".{dst.name}.{uuid4().hex[:8]}.tmp")
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def harvest_part_cache(work_geo: Path, cache_keys: dict[str, str], cache_dir: Path | None) -> int:
    """Atomically persist validated PartDef B-Reps/metadata from sandbox `geometry/.cache/` into host cache."""
    if cache_dir is None:
        return 0
    src_dir = work_geo / ".cache"
    if src_dir.is_symlink() or not src_dir.is_dir():
        return 0
    cache_dir.mkdir(parents=True, exist_ok=True)
    saved = 0
    for slug, digest in cache_keys.items():
        brep = src_dir / f"{slug}.brep"
        meta = src_dir / f"{slug}.meta.json"
        if (
            brep.is_file()
            and not brep.is_symlink()
            and brep.stat().st_nlink == 1
            and meta.is_file()
            and not meta.is_symlink()
            and meta.stat().st_nlink == 1
        ):
            try:
                parsed = json.loads(meta.read_bytes())
                if not isinstance(parsed, dict):
                    continue
            except Exception:
                continue
            _atomic_copy(brep, cache_dir / f"{digest}.brep")
            _atomic_copy(meta, cache_dir / f"{digest}.meta.json")
            saved += 1
    return saved


def save_modular_sources(dest_folder: Path, project_files: dict[str, str], *, write_manifest: bool = True) -> None:
    """Persist modular sources alongside a revision with path-traversal and reserved-name protection."""
    root = dest_folder.resolve()
    for rel, content in project_files.items():
        if not isinstance(rel, str) or not rel or rel.startswith("/"):
            raise ValueError(f"非法工程相对路径: {rel}")
        parts_rel = Path(rel).parts
        if ".." in parts_rel or not parts_rel or parts_rel[0] in _RESERVED_TOP_NAMES:
            raise ValueError(f"非法或受保护的工程相对路径: {rel}")
        if any(seg.startswith(".") or not _SAFE_SEG.fullmatch(seg) for seg in parts_rel):
            raise ValueError(f"非法工程路径段: {rel}")
        target = (root / rel).resolve()
        if not target.is_relative_to(root):
            raise ValueError(f"工程路径越界: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    if write_manifest:
        manifest = {"mode": "modular", "files": sorted(project_files)}
        (root / "project_files.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def restore_modular_sources(rev_folder: Path, work: Path) -> bool:
    """Restore saved modular project files from a revision folder into a fresh agent workspace."""
    manifest_path = rev_folder / "project_files.json"
    if not manifest_path.is_file():
        return False
    try:
        manifest = json.loads(manifest_path.read_bytes())
    except Exception:
        return False
    files = manifest.get("files") or []
    restored = False
    for rel in files:
        if not isinstance(rel, str) or ".." in rel or rel.startswith("/"):
            continue
        src = rev_folder / rel
        if src.is_file() and not src.is_symlink():
            dst = work / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            restored = True
    return restored
