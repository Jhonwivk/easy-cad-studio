"""Local STEP viewer. Only file viewing and on-demand geometry measurement are exposed."""

import json
import re
import shutil
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from studio.geometry.measure import enclosed_area, minimum_distance
from studio.geometry.runner import SandboxRunner

from .storage import BASE, PROJECTS

CACHE = PROJECTS / "views" / "v6"
guard = Lock()
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=2000, compresslevel=3)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.middleware("http")
async def local(request: Request, call_next):
    origin = request.headers.get("origin")
    if (origin and origin != f"{request.url.scheme}://{request.headers['host']}") or (
        request.method != "GET" and request.headers.get("x-easycad") != "1"
    ):
        return Response(status_code=403)
    response = await call_next(request)
    if request.url.path == "/":
        response.headers["Cache-Control"] = "no-store"
    return response


def read_step(path: Path, ident: str, *, package_dir: Path | None = None):
    CACHE.mkdir(parents=True, exist_ok=True)
    target = CACHE / ident
    with guard:
        if not target.exists():
            with TemporaryDirectory(dir=CACHE) as temp:
                dest = Path(temp) / "read"
                try:
                    SandboxRunner().run(
                        "",
                        dest,
                        Event(),
                        snapshot=path,
                        viewer=True,
                        package_dir=package_dir,
                    )
                except (RuntimeError, ValueError) as exc:
                    raise HTTPException(422, "STEP 读取失败，请检查文件是否包含有效几何") from exc
                shutil.copyfile(path, dest / "geometry" / "model.step")
                (dest / "geometry").rename(target)
    data = json.loads((target / "report.json").read_bytes())
    return dict(id=ident, **data)


@app.get("/api/view/example")
def example():
    folder = BASE / "examples"
    source = folder / json.loads((folder / "index.json").read_bytes())["default"]
    doc = read_step(source, "example")
    # Optional presentation data for the bundled file never changes the tree.
    sidecar = source.with_suffix(".json")
    display = json.loads(sidecar.read_bytes()) if sidecar.exists() else {}
    doc["name"] = display.get("label", source.name)
    if len(doc["roots"]) == 1:
        doc["roots"][0]["label"] = doc["name"]
    for part in doc["parts"]:
        style = display.get("members", {}).get(part["label"], {})
        for field in ("label", "color"):
            if field in style:
                part[field] = style[field]
    return doc


_EXT_STEP_REF = re.compile(r"['\"]([^'\"]+\.(?:step|stp))['\"]", re.IGNORECASE)


def _scan_missing_step_refs(entry_path: Path, available_names: set[str]) -> list[str]:
    """Find external STEP file references mentioned in AP214/AP242 DOCUMENT_FILE entries that are absent."""
    try:
        raw = entry_path.read_bytes()[:4_000_000].decode("latin-1", errors="ignore")
    except OSError:
        return []
    missing: list[str] = []
    seen: set[str] = set()
    entry_name = entry_path.name.lower()
    for match in _EXT_STEP_REF.finditer(raw):
        ref = Path(match.group(1)).name
        ref_low = ref.lower()
        if ref_low == entry_name or ref_low in available_names or ref_low in seen:
            continue
        seen.add(ref_low)
        missing.append(ref)
    return missing


def read_step_package(zip_path: Path, ident: str):
    """Safely extract a multi-file STEP .zip package, select entry assembly, and parse via read_step."""
    with TemporaryDirectory(prefix="easycad-pkg-") as temp:
        extract_root = Path(temp).resolve()
        step_files: list[Path] = []
        total_bytes = 0
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    rel = Path(info.filename)
                    if rel.is_absolute() or ".." in rel.parts or rel.name.startswith(".") or "__MACOSX" in rel.parts:
                        continue
                    dest = (extract_root / rel).resolve()
                    if not dest.is_relative_to(extract_root):
                        continue
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src, dest.open("wb") as out:
                        while chunk := src.read(65536):
                            total_bytes += len(chunk)
                            if total_bytes > 240 * 1024 * 1024:
                                raise HTTPException(413, "解压后的 STEP 装配包超过 240 MB 限制")
                            out.write(chunk)
                    if dest.suffix.lower() in (".step", ".stp"):
                        with dest.open("rb") as fh:
                            if b"ISO-10303-21" in fh.read(4096).upper():
                                step_files.append(dest)
        except (zipfile.BadZipFile, OSError) as exc:
            raise HTTPException(422, "无法解压 ZIP 装配包，请检查文件是否损坏或路径冲突") from exc

        if not step_files:
            raise HTTPException(422, "ZIP 装配包内未找到有效的 STEP / STP 文件")

        # Prefer shallowest directory depth, then largest file size as top-level assembly candidate
        step_files.sort(key=lambda p: (len(p.relative_to(extract_root).parts), -p.stat().st_size, p.name))
        entry = step_files[0]
        avail_names = {p.name.lower() for p in step_files}
        missing = _scan_missing_step_refs(entry, avail_names)

        doc = read_step(entry, ident, package_dir=entry.parent)
        doc["package_info"] = {
            "entry_file": str(entry.relative_to(extract_root)),
            "step_files": [str(p.relative_to(extract_root)) for p in step_files],
            "missing_references": missing,
        }
        if missing:
            placeholders = [
                {
                    "key": f"@missing-{i + 1}",
                    "label": f"缺件占位 · {ref}",
                    "children": [],
                    "missing": True,
                }
                for i, ref in enumerate(missing)
            ]
            roots = doc.get("roots") or []
            if len(roots) == 1 and isinstance(roots[0], dict) and roots[0].get("children"):
                roots[0]["children"] = [*roots[0]["children"], *placeholders]
            else:
                doc["roots"] = [*roots, *placeholders]
        return doc


@app.post("/api/view/open")
async def load(request: Request):
    with TemporaryDirectory() as temp:
        path = Path(temp) / "source.upload"
        with path.open("wb") as file:
            async for block in request.stream():
                if file.tell() + len(block) > 160 * 1024 * 1024:
                    raise HTTPException(413, "当前支持 160 MB 以内的 STEP 或 ZIP 装配包")
                file.write(block)
        with path.open("rb") as file:
            head = file.read(4096)
        if head.startswith(b"PK\x03\x04"):
            return await run_in_threadpool(read_step_package, path, uuid4().hex)
        if b"ISO-10303-21" not in head.upper():
            raise HTTPException(422, "请打开有效的 STEP / STP 文件或 ZIP 装配包")
        step_path = Path(temp) / "source.step"
        path.rename(step_path)
        return await run_in_threadpool(read_step, step_path, uuid4().hex)


class Reference(BaseModel):
    key: str = Field(pattern="^part[0-9]+$")
    vertex: int | None = Field(default=None, ge=0)
    edge: int | None = Field(default=None, ge=0)
    face: int | None = Field(default=None, ge=0)
    solid: int | None = Field(default=None, ge=0)

    def resolve(self, folder: Path):
        selected = [(k, v) for k, v in self.model_dump(exclude={"key"}, exclude_none=True).items()]
        if len(selected) > 1:
            raise HTTPException(422, "请重新选择测量对象")
        return (folder / f"p-{self.key}.brep", *(selected or [("part", 0)])[0])


class Measurement(BaseModel):
    version: str = Field(pattern=r"^(example|[0-9a-f]{32})$")
    operation: Literal["distance", "enclosed"]
    picks: list[Reference] = Field(min_length=1, max_length=2000)


@app.post("/api/geometry/measure")
def measure(request: Measurement):
    refs = [ref.resolve(CACHE / request.version) for ref in request.picks]
    if request.operation == "distance" and len(refs) != 2:
        raise HTTPException(422, "需要选择两个对象")
    try:
        if request.operation == "enclosed":
            return enclosed_area(refs)
        return minimum_distance(refs)
    except (IndexError, RuntimeError, ValueError) as exc:
        message = (
            "需要一条闭合平面曲线或一组共面且闭合的边"
            if request.operation == "enclosed"
            else "不能测量所选对象，请重新选择"
        )
        raise HTTPException(422, message) from exc


@app.get("/geometry/{ident}/{name}")
def geometry(ident: str, name: str):
    if not re.fullmatch(r"example|[a-f0-9]{32}", ident) or not re.fullmatch(r"p-part\d+\.json", name):
        raise HTTPException(404)
    path = CACHE / ident / name
    if not path.is_file() or path.is_symlink():
        raise HTTPException(404)
    return FileResponse(path, headers={"Cache-Control": "private, max-age=86400, immutable"})


app.mount("/", StaticFiles(directory=BASE / "dist", html=True, check_dir=False), name="web")


def source_for_step(report):
    """Editable build123d starting point retaining the exact original STEP occurrences."""
    source = """from build123d import Location, import_step

# Assembly-space geometry of the unchanged input STEP, in instance order.
def occurrences(node, parent):
    if node.children:
        for child in node.children:
            yield from occurrences(child, parent * node.location)
    elif node.faces():
        yield node.moved(parent)

original = list(occurrences(import_step("input.step"), Location()))

"""
    for i, part in enumerate(report["parts"]):
        role_arg = ", role='reference'" if part.get("role") == "reference" else ""
        source += f"show({part['key']!r}, original[{i}], {part['label']!r}, {part['color']!r}{role_arg})\n"
    return source
