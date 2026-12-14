from contextlib import asynccontextmanager
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .auth_routes import router as auth_router
from .db import client, database, ensure_indexes, recover_stale_analyses
from .rate_limit import SlidingWindowRateLimiter
from .routes import AnalysisEventBroker, router as analyses_router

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
    client.admin.command("ping")
    ensure_indexes(database)
    recover_stale_analyses(database)
    app.state.database = database
    app.state.event_broker = AnalysisEventBroker()
    app.state.rate_limiter = SlidingWindowRateLimiter()
    try:
        yield
    finally:
        client.close()


app = FastAPI(title="Terravyn API", lifespan=lifespan)

cors_origins = parse_cors_origins()
if cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

app.include_router(auth_router)
app.include_router(analyses_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}