import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import models  # noqa: F401 - registra as tabelas no metadata
from .config import settings
from .db import Base, SessionLocal, engine, migrate_add_columns
from .engine import EngineError, lakehouse, set_config_provider  # pyright: ignore[reportMissingImports]
from .routers import (
    admin,
    platform_admin,
    setup,
    assistant,
    auth,
    catalog,
    compute,
    dashboards,
    home,
    ingest,
    jobs,
    ml,
    notebooks,
    quality,
    sql,
)
from .services import storage
from .services.scheduler import scheduler  # pyright: ignore[reportMissingImports]
from .services.sql import PermissionDenied  # pyright: ignore[reportMissingImports]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(engine)
    added = migrate_add_columns()
    if added:
        logging.getLogger("lakeforge").info("Colunas adicionadas ao metastore: %s", ", ".join(added))
    set_config_provider(storage.engine_config)
    with SessionLocal() as db:
        storage.ensure_legacy_defaults(db)
        storage.apply_runtime_paths(db)
    lakehouse()
    if settings.seed_demo:
        from .seed import seed_if_empty  # pyright: ignore[reportMissingImports]

        seed_if_empty()
    if settings.scheduler_enabled:
        scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(
    title="Lakeforge API",
    version="0.1.0",
    description="Plataforma de dados unificada: lakehouse, notebooks, SQL, workflows, qualidade e governança.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)


@app.exception_handler(PermissionDenied)
async def _permission_denied(_req: Request, exc: PermissionDenied):
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(EngineError)
async def _engine_error(_req: Request, exc: EngineError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


for r in (setup, platform_admin, auth, home, catalog, ingest, sql, notebooks, jobs, compute, quality, dashboards, ml, admin, assistant):
    app.include_router(r.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "catalogs": len(lakehouse().catalogs())}


if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Rota não encontrada."})
        candidate = FRONTEND_DIST / path
        if path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
