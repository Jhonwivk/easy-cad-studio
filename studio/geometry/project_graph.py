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

CACHE_SCHEMA_VERSION = "part-cache-v1"
_SAFE_SLUG = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,79}$")
_MAX_FILE_BYTES = 2_000_000


def is_modular_workspace(work: Path) -> bool:
    asm = work / "assembly.py"
    return asm.is_file() and not asm.is_symlink()


def _safe_read_text(path: Path) -> str:
    if path.is_symlink():
        raise ValueError(f"设计文件不能为符号链接: {path.name}")
    if path.stat().st_size > _MAX_FILE_BYTES:
        raise ValueError(f"源码文件过大: {path.name}")
    return path.read_text(encoding="utf-8")


def collect_project_files(work: Path) -> dict[str, str]:
    """Read modular project files (`assembly.py`, optional `skeleton.py`, `parts/*.py`) safely."""
    files: dict[str, str] = {}
    asm = work / "assembly.py"
    if asm.is_file():
        files["assembly.py"] = _safe_read_text(asm)
    skel = work / "skeleton.py"
    if skel.is_file():
        files["skeleton.py"] = _safe_read_text(skel)
    parts_dir = work / "parts"
    if parts_dir.is_dir() and not parts_dir.is_symlink():
        for entry in sorted(parts_dir.iterdir()):
            if entry.suffix != ".py" or not entry.is_file():
                continue
            slug = entry.stem
            if not _SAFE_SLUG.fullmatch(slug):
                continue
            files[f"parts/{slug}.py"] = _safe_read_text(entry)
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
    """Fast mtime_ns signature for debounced live-preview watching across modular or single files."""
    items: list[tuple[str, int]] = []
    for name in ("assembly.py", "skeleton.py", "model.py"):
        p = work / name
        if p.is_file() and not p.is_symlink():
            try:
                items.append((name, p.stat().st_mtime_ns))
            except OSError:
                pass
    parts_dir = work / "parts"
    if parts_dir.is_dir() and not parts_dir.is_symlink():
        for entry in sorted(parts_dir.iterdir()):
            if entry.suffix == ".py" and entry.is_file() and not entry.is_symlink():
                try:
                    items.append((f"parts/{entry.name}", entry.stat().st_mtime_ns))
                except OSError:
                    pass
    return tuple(items)


def compute_part_cache_keys(project_files: dict[str, str]) -> dict[str, str]:
    """Compute dependency-aware cache hash for every `parts/<slug>.py` (invalidated by `skeleton.py`)."""
    skeleton_src = project_files.get("skeleton.py", "")
    keys: dict[str, str] = {}
    for rel, src in project_files.items():
        if not rel.startswith("parts/") or not rel.endswith(".py"):
            continue
        slug = rel[len("parts/") : -3]
        if not _SAFE_SLUG.fullmatch(slug):
            continue
        digest = hashlib.sha256(
            f"{CACHE_SCHEMA_VERSION}\0{skeleton_src}\0{src}".encode("utf-8")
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


def save_modular_sources(dest_folder: Path, project_files: dict[str, str]) -> None:
    """Persist modular sources alongside a revision with path-traversal protection."""
    root = dest_folder.resolve()
    for rel, content in project_files.items():
        if not isinstance(rel, str) or not rel or rel.startswith("/") or ".." in Path(rel).parts:
            raise ValueError(f"非法工程相对路径: {rel}")
        target = (root / rel).resolve()
        if not target.is_relative_to(root):
            raise ValueError(f"工程路径越界: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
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
