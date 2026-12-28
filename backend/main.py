import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.routes.router import legacy_api_router, v1_router
from backend.config.observability import capture_exception, init_sentry
from backend.services.job_queue import AnalysisQueueWorker, get_worker_mode
from backend.middleware.rate_limit import MongoSlidingWindowRateLimiter, get_client_ip
from backend.models.analyses import purge_expired_analyses, recover_stale_analyses
from backend.config.database import (
    close_mongo_client,
    ensure_indexes,
    get_default_database,
    get_mongo_client,
)
from backend.services.analysis_runner import execute_analysis
from backend.services.event_broker import AnalysisEventBroker
from backend.services.web_tools import set_shared_search_cache_db

BACKEND_DIR = Path(__file__).resolve().parent
ROOT_DIR = BACKEND_DIR.parent
load_dotenv(BACKEND_DIR / ".env")
load_dotenv(ROOT_DIR / ".env")

logger = logging.getLogger(__name__)
access_logger = logging.getLogger("terravyn.access")
_request_id_var: ContextVar[str] = ContextVar("terravyn_request_id", default="")
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")

HTTP_ERROR_CODES: dict[int, str] = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "UNPROCESSABLE_CONTENT",
    429: "RATE_LIMITED",
    502: "BAD_GATEWAY",
    503: "SERVICE_UNAVAILABLE",
}


def get_request_id(request: Request | None = None) -> str:
    """Return the active correlation request ID from request state or context."""
    if request is not None:
        state_id = getattr(request.state, "request_id", "")
        if isinstance(state_id, str) and state_id:
            return state_id
    return _request_id_var.get() or uuid4().hex


def _resolve_incoming_request_id(raw: str | None) -> str:
    if raw:
        candidate = raw.strip()
        if _SAFE_REQUEST_ID_RE.match(candidate):
            return candidate
    return uuid4().hex


def parse_cors_origins(raw: str | None = None) -> list[str]:
    """Parse comma-separated CORS origins from env, stripping trailing slashes."""
    value = os.getenv("CORS_ORIGINS", "") if raw is None else raw
    return [origin.strip().rstrip("/") for origin in value.split(",") if origin.strip()]


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_sentry(service="api")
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


@app.middleware("http")
async def request_id_and_access_log(request: Request, call_next):
    """Inject X-Request-ID correlation header and emit structured JSON access logs."""
    request_id = _resolve_incoming_request_id(request.headers.get("x-request-id"))
    request.state.request_id = request_id
    token = _request_id_var.set(request_id)
    started = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        access_logger.info(
            json.dumps(
                {
                    "event": "http_request",
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                    "client_ip": get_client_ip(request),
                },
                sort_keys=True,
            )
        )
        _request_id_var.reset(token)


def _error_response(
    *,
    request: Request,
    status_code: int,
    error_code: str,
    detail: object,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    request_id = get_request_id(request)
    response_headers = dict(headers) if headers else {}
    response_headers["X-Request-ID"] = request_id
    return JSONResponse(
        status_code=status_code,
        content={
            "error_code": error_code,
            "detail": detail,
            "request_id": request_id,
        },
        headers=response_headers,
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(
    request: Request,
    exc: StarletteHTTPException,
) -> JSONResponse:
    error_code = HTTP_ERROR_CODES.get(exc.status_code, f"HTTP_{exc.status_code}")
    return _error_response(
        request=request,
        status_code=exc.status_code,
        error_code=error_code,
        detail=exc.detail,
        headers=dict(exc.headers) if exc.headers else None,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    return _error_response(
        request=request,
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        error_code="VALIDATION_ERROR",
        detail=jsonable_encoder(exc.errors()),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    request_id = get_request_id(request)
    capture_exception(exc, request_id=request_id)
    logger.exception(
        "Unhandled exception on %s %s (request_id=%s)",
        request.method,
        request.url.path,
        request_id,
    )
    return _error_response(
        request=request,
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        error_code="INTERNAL_SERVER_ERROR",
        detail="An internal server error occurred.",
    )


app.include_router(v1_router)
app.include_router(legacy_api_router)


def _check_mongodb_readiness(target_app: FastAPI) -> bool:
    db = getattr(target_app.state, "database", None)
    try:
        if db is not None and callable(getattr(db, "command", None)):
            db.command("ping")
            return True
        if db is not None and hasattr(db, "client"):
            db.client.admin.command("ping")
            return True
        get_mongo_client().admin.command("ping")
        return True
    except Exception:
        logger.exception("MongoDB readiness ping failed")
        return False


def _readiness_response(target_app: FastAPI) -> JSONResponse:
    mongo_ok = _check_mongodb_readiness(target_app)
    body = {
        "status": "ok" if mongo_ok else "degraded",
        "checks": {"mongodb": "ok" if mongo_ok else "unavailable"},
    }
    return JSONResponse(
        status_code=(status.HTTP_200_OK if mongo_ok else status.HTTP_503_SERVICE_UNAVAILABLE),
        content=body,
    )


@app.get("/health/live")
def health_live():
    return {"status": "ok"}


@app.get("/health/ready")
def health_ready(request: Request) -> JSONResponse:
    return _readiness_response(request.app)


@app.get("/health")
def health_check(request: Request) -> JSONResponse:
    return _readiness_response(request.app)
