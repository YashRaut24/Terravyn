from contextlib import asynccontextmanager
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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
from .rate_limit import SlidingWindowRateLimiter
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
    app.state.rate_limiter = SlidingWindowRateLimiter()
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


app = FastAPI(title="Terravyn API", lifespan=lifespan)

cors_origins = parse_cors_origins()
if cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

app.include_router(auth_router)
app.include_router(analyses_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}