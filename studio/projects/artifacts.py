"""Resolve immutable mesh and topology assets, including archived STEP versions."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, RLock

from fastapi import HTTPException

from studio.geometry.runner import SandboxRunner

from . import workspace as ws

index_lock = RLock()


def mesh_path(ident: str, name: str) -> Path:
    folder = ws.ROOT / ident
    original = folder / "geometry" / name
    snapshot = folder / "geometry/model.step"
    report = folder / "geometry/report.json"
    if not name.startswith("p-") or not report.exists() or not snapshot.is_file() or snapshot.is_symlink():
        return original
    doc = ws.read_report(ident)
    if all(p.get("topology") == 2 for p in doc["parts"]):
        return original

    # Re-index legacy STEP documents once. Keep the adopted meshes, source and STEP untouched.
    cached = folder / "picking-v2"
    with index_lock:
        if not cached.exists():
            with TemporaryDirectory(dir=folder) as temp:
                out = Path(temp) / "index"
                counts = SandboxRunner().run("", out, Event(), snapshot=snapshot)
                expected = {p["key"]: p["solids"] for p in doc["parts"]}
                if counts != expected:
                    raise HTTPException(409, "STEP 与保存的零件清单不一致")
                (out / "geometry").rename(cached)
    return cached / name
