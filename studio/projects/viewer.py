"""Local STEP viewer. Only file viewing and on-demand geometry measurement are exposed."""

import json
import re
import shutil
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


def read_step(path: Path, ident: str):
    CACHE.mkdir(parents=True, exist_ok=True)
    target = CACHE / ident
    with guard:
        if not target.exists():
            with TemporaryDirectory(dir=CACHE) as temp:
                dest = Path(temp) / "read"
                try:
                    SandboxRunner().run("", dest, Event(), snapshot=path, viewer=True)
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


@app.post("/api/view/open")
async def load(request: Request):
    with TemporaryDirectory() as temp:
        path = Path(temp) / "source.step"
        with path.open("wb") as file:
            async for block in request.stream():
                if file.tell() + len(block) > 160 * 1024 * 1024:
                    raise HTTPException(413, "当前支持 160 MB 以内的 STEP 文件")
                file.write(block)
        with path.open("rb") as file:
            if b"ISO-10303-21" not in file.read(4096).upper():
                raise HTTPException(422, "请打开有效的 STEP 或 STP 文件")
        return await run_in_threadpool(read_step, path, uuid4().hex)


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
    picks: list[Reference] = Field(min_length=1, max_length=500)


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
