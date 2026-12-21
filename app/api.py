import logging
from contextlib import asynccontextmanager
from time import monotonic
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.agents.live import register
from app.console import PAGE
from app.core.config import Settings
from app.database.store import Store
from app.jobs import Jobs, mount
from app.orchestrator.planner import Task
from app.orchestrator.registry import AgentRegistry, UnknownAgent
from app.orchestrator.supervisor import Supervisor
from app.schemas.agent import AgentRequest

log = logging.getLogger("risetra")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    registry = AgentRegistry()
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s")
    log.setLevel(settings.log_level)

    @asynccontextmanager
    async def lifespan(app):
        app.state.store = Store(settings.db_file)
        app.state.jobs = Jobs(supervisor, app.state.store)
        try:
            yield
        finally:
            await app.state.jobs.close()
            app.state.store.engine.dispose()

    app = FastAPI(title="Risetra AI · Orkestrator", version="0.5.0", lifespan=lifespan)

    register(registry, settings)
    supervisor = Supervisor(registry, settings)
    mount(app)

    app.post("/documents/{session_id}")(supervisor.documents.upload)

    @app.get("/console", response_class=HTMLResponse, include_in_schema=False)
    def console():
        return HTMLResponse(
            PAGE,
            headers={
                "Cache-Control": "no-store",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
            },
        )

    @app.post("/orchestrate", summary="Susun atau jalankan alur agen")
    async def orchestrate(payload: Task):
        return await app.state.jobs.direct(payload)

    @app.middleware("http")
    async def log_request(request: Request, call_next):
        rid = uuid4().hex
        start = monotonic()
        try:
            response = await call_next(request)
        except Exception as exc:
            log.error("request=%s error=%s", rid, type(exc).__name__)
            response = JSONResponse({"detail": "Kesalahan internal"}, status_code=500)
        response.headers["X-Request-ID"] = rid
        response.headers["Cache-Control"] = "no-store"
        log.info(
            "request=%s status=%s ms=%.1f",
            rid,
            response.status_code,
            (monotonic() - start) * 1000,
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse(
            {
                "detail": "Format permintaan tidak sesuai kontrak",
                "fields": [e["loc"] for e in exc.errors()],
            },
            status_code=422,
        )

    @app.exception_handler(UnknownAgent)
    async def missing(request, exc):
        return JSONResponse({"detail": "Agen tidak terdaftar"}, status_code=404)

    @app.exception_handler(SQLAlchemyError)
    async def db_error(request, exc):
        log.error("Database error=%s", type(exc).__name__)
        return JSONResponse({"detail": "Database tidak tersedia"}, status_code=503)

    @app.get("/info")
    def index():
        return {
            "app": "Risetra AI",
            "stage": "Orkestrator",
            "docs": "/docs",
            "console": "/console",
            "health": "/health",
        }

    @app.get("/health")
    def health():
        app.state.store.ping()
        return {
            "database": "ok",
            "registered": len(registry.manifests),
            "ready": sum(registry.ready(key) for key in registry.manifests),
        }

    @app.get("/status", summary="Status diagnostik sistem dan konfigurasi AI non-rahasia")
    def status():
        return {
            "active_jobs": len(app.state.jobs.active),
            "max_jobs": 12,
            "max_parallel": 3,
            "ai_provider": "openai_compatible" if settings.gemini_base_url else "gemini_native",
            "ai_model": settings.gemini_model,
            "fallback_model": settings.gemini_fallback_model,
            "ai_key_configured": bool(settings.gemini_api_key),
            "read_idle_timeout": settings.gemini_read_timeout,
            "agent_timeout": settings.gemini_agent_timeout,
        }

    @app.get("/agents")
    def agents():
        return [
            {**item.model_dump(), "ready": registry.ready(item.id)}
            for item in registry.manifests.values()
        ]

    @app.post("/contracts/check", summary="Validasi format tanpa menjalankan agen")
    def check(payload: AgentRequest):
        registry.get(payload.agent_id)
        app.state.store.record(payload)
        return {
            "valid": True,
            "trace_id": payload.trace_id,
            "agent_id": payload.agent_id,
            "executed": False,
        }

    return app
