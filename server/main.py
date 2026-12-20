from contextlib import asynccontextmanager
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from .auth_routes import router as auth_router
from .db import (
    close_mongo_client,
    ensure_indexes,
    get_default_database,
    get_mongo_client,
    purge_expired_analyses,
    recover_stale_analyses,
)
from .queue import AnalysisQueueWorker, get_worker_mode
from .rate_limit import MongoSlidingWindowRateLimiter
from .routes import AnalysisEventBroker, execute_analysis, router as analyses_router
from .web_tools import set_shared_search_cache_db

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")


def parse_cors_origins(raw: str | None = None) -> list[str]:
    """Parse comma-separated CORS origins from env, stripping trailing slashes."""
    value = os.getenv("CORS_ORIGINS", "") if raw is None else raw
    return [
        origin.strip().rstrip("/")
        for origin in value.split(",")
        if origin.strip()
    ]


@asynccontextmanager
async def lifespan(app: FastAPI):
    db_client = get_mongo_client()
    db_client.admin.command("ping")
    database = get_default_database()
    ensure_indexes(database)
    purge_expired_analyses(database)
    recover_stale_analyses(database)
    broker = AnalysisEventBroker(db=database)
    app.state.database = database
    app.state.event_broker = broker
    app.state.rate_limiter = MongoSlidingWindowRateLimiter(database)
    set_shared_search_cache_db(database)

    worker: AnalysisQueueWorker | None = None
    if get_worker_mode() == "embedded":
        def run_job(analysis_id: str) -> str:
            result = execute_analysis(analysis_id, database, broker)
            return result.status if result is not None else "failed"

        def notify_max_attempts(analysis_id: str) -> None:
            broker.publish(
                analysis_id,
                "error",
                {
                    "id": analysis_id,
                    "status": "failed",
                    "error_code": "MAX_ATTEMPTS_EXCEEDED",
                    "error": "Analysis interrupted too many times and could not be resumed.",
                },
                db=database,
            )

        worker = AnalysisQueueWorker(
            database,
            run_job,
            on_max_attempts_exceeded=notify_max_attempts,
        )
        worker.start()

    try:
        yield
    finally:
        if worker is not None:
            worker.stop()
        set_shared_search_cache_db(None)
        close_mongo_client()


def should_enable_hsts(request: Request) -> bool:
    """Return True when responses should include Strict-Transport-Security."""
    raw = os.getenv("SECURITY_HSTS_ENABLED", "").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False

    forwarded_proto = request.headers.get("x-forwarded-proto", "").strip()
    if forwarded_proto:
        first_proto = forwarded_proto.split(",")[0].strip().lower()
        return first_proto == "https"
    return request.url.scheme.lower() == "https"


DOCS_PATHS = {"/docs", "/redoc", "/openapi.json"}
API_CSP_POLICY = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"

app = FastAPI(title="Terravyn API", lifespan=lifespan)

app.add_middleware(GZipMiddleware, minimum_size=1024)

cors_origins = [origin for origin in parse_cors_origins() if origin != "*"]
if cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Attach baseline HTTP security headers to all API responses."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault(
        "Referrer-Policy",
        "strict-origin-when-cross-origin",
    )
    response.headers.setdefault(
        "Permissions-Policy",
        "camera=(), microphone=(), geolocation=()",
    )
    if request.url.path not in DOCS_PATHS:
        response.headers.setdefault("Content-Security-Policy", API_CSP_POLICY)
    if should_enable_hsts(request):
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains",
        )
    return response

app.include_router(auth_router)
app.include_router(analyses_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}