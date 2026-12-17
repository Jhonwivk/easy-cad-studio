"""Local project storage. Seed once from a legacy workspace without changing it."""

import json
import os
import shutil
import tempfile
from pathlib import Path
from tempfile import TemporaryDirectory

BASE = Path(__file__).resolve().parents[2]
PROJECTS = Path.home() / "Library" / "Application Support" / "EasyCAD Studio" / "projects"


def initialize(destination: Path, previous: Path | None = None):
    if destination.resolve().is_relative_to(BASE):
        raise RuntimeError("用户工程必须存放在应用目录以外")
    if destination.exists():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    if previous and (previous / "state.json").is_file():
        with TemporaryDirectory(dir=destination.parent) as temp:
            copy = Path(temp) / "projects"
            shutil.copytree(previous, copy, symlinks=True)
            copy.rename(destination)
    else:
        destination.mkdir(mode=0o700)


def write_json(path: Path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        json.dump(data, f, ensure_ascii=False, allow_nan=False)
    os.replace(f.name, path)
