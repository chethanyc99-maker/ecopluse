"""EcoPulse FastAPI entry point with lifespan DB setup, CORS, and error handling."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError

from .config import PROJECT_ROOT, get_settings
from .database import SessionLocal, init_db
from .routers import assistant, incidents, ml, monitoring
from .seed import seed_initial_users


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize SQLite schema, upload folder, and seed default roles on startup."""
    settings = get_settings()
    settings.upload_path.mkdir(parents=True, exist_ok=True)
    settings.ml_artifact_path.mkdir(parents=True, exist_ok=True)
    init_db()
    db = SessionLocal()
    try:
        seed_initial_users(db)
    finally:
        db.close()
    yield


settings = get_settings()

app = FastAPI(
    title="EcoPulse Environmental Risk Intelligence API",
    description=(
        "AI-powered environmental monitoring, explainable risk scoring, "
        "hyperlocal hazard mapping, and early warning platform."
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=settings.resolved_cors_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(SQLAlchemyError)
async def sqlalchemy_exception_handler(_request: Request, _exc: SQLAlchemyError) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={"detail": "A database error occurred while processing the request."},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, _exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={"detail": "An unexpected internal server error occurred."},
    )


_frontend_dist = PROJECT_ROOT / "frontend" / "dist"


@app.get("/")
def root():
    if settings.serve_frontend and (_frontend_dist / "index.html").is_file():
        return FileResponse(_frontend_dist / "index.html")
    return {
        "name": "EcoPulse API",
        "tagline": "Know the Air. Protect Tomorrow.",
        "docs": "/api/docs",
        "health": "/api/health",
    }


app.include_router(monitoring.router, prefix="/api")
app.include_router(incidents.router, prefix="/api")
app.include_router(ml.router, prefix="/api")
app.include_router(assistant.router, prefix="/api")

if settings.serve_frontend and (_frontend_dist / "index.html").is_file():
    _assets_dir = _frontend_dist / "assets"
    if _assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(_assets_dir)), name="frontend-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa_fallback(full_path: str) -> FileResponse:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found.")
        candidate = (_frontend_dist / full_path).resolve()
        if (
            full_path
            and _frontend_dist.resolve() in candidate.parents
            and candidate.is_file()
        ):
            return FileResponse(candidate)
        return FileResponse(_frontend_dist / "index.html")
