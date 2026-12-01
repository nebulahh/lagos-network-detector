"""FastAPI application factory and lifecycle."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.database import init_db, reset_engine
from app.logging_config import configure_logging
from app.routers import admin, check, meta, reports, telegram
from app.schemas import HealthResponse

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()

    await init_db()
    logger.info("database ready")

    if settings.reporter_hash_secret == "change-me-in-production":
        logger.warning("REPORTER_HASH_SECRET is using the development default; set it in production")
    if not settings.admin_api_key:
        logger.warning("ADMIN_API_KEY is empty; admin endpoints are open. Set it for public deployments")

    if settings.demo_mode:
        from scripts.seed import seed_demo_data

        created = await seed_demo_data()
        if created:
            logger.info("demo seed created reports=%d", created)

    scheduler = None
    if settings.scheduler_enabled:
        from app.jobs.scheduler import start_scheduler

        scheduler = start_scheduler(settings)

    polling = None
    if settings.telegram_mode == "polling" and settings.telegram_bot_token:
        from app.bot.telegram_bot import start_polling

        polling = start_polling()

    try:
        yield
    finally:
        if polling is not None:
            from app.bot.telegram_bot import stop_polling

            await stop_polling()
        if scheduler is not None:
            from app.jobs.scheduler import shutdown_scheduler

            shutdown_scheduler()
        await reset_engine()
        logger.info("shutdown complete")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)

    app = FastAPI(
        title=settings.app_name,
        description="Crowdsourced Lagos mobile-network coverage and outage checker.",
        version=settings.app_version,
        lifespan=lifespan,
        docs_url="/api/docs" if settings.debug else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.debug else None,
    )

    app.add_middleware(GZipMiddleware, minimum_size=700)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(self), camera=(), microphone=()"
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; base-uri 'self'; frame-ancestors 'none'; "
            "form-action 'self'",
        )
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    app.include_router(reports.router, prefix="/api/v1")
    app.include_router(check.router, prefix="/api/v1")
    app.include_router(meta.router, prefix="/api/v1")
    app.include_router(admin.router, prefix="/api/v1")
    app.include_router(telegram.router, prefix="/api/v1")

    @app.get("/health", response_model=HealthResponse, tags=["meta"])
    async def health() -> HealthResponse:
        current = get_settings()
        return HealthResponse(
            status="ok",
            version=current.app_version,
            demo_mode=current.demo_mode,
        )

    @app.get("/check.html", include_in_schema=False)
    async def old_check_page(request: Request):
        query = request.url.query
        destination = "/coverage.html" + ("?" + query if query else "")
        return RedirectResponse(destination, status_code=307)

    if STATIC_DIR.exists():
        app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
    else:  # pragma: no cover - defensive for a broken checkout
        logger.error("Static directory missing at %s", STATIC_DIR)

    return app


app = create_app()


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)
