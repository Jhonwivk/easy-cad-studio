"""Compose the local single-user workbench. Domain operations live in studio.api routers."""

from fastapi import FastAPI, Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from studio.api import design, dmu, dmu_workspace, geometry, projects
from studio.projects.storage import BASE
from studio.projects.workspace import lifespan

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=2000, compresslevel=3)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def local(request: Request, call_next):
    origin = request.headers.get("origin")
    if (origin and origin != f"{request.url.scheme}://{request.headers['host']}") or (
        request.method != "GET" and request.headers.get("x-easycad") != "1"
    ):
        return Response(status_code=403)
    response = await call_next(request)
    if request.url.path in ("/api/state", "/"):
        response.headers["Cache-Control"] = "no-store"
    return response


for router in (design.router, dmu.router, dmu_workspace.router, geometry.router, projects.router):
    app.include_router(router)
app.mount("/", StaticFiles(directory=BASE / "dist", html=True, check_dir=False), name="web")
