from pathlib import Path
from contextlib import asynccontextmanager

from .db import client, database, ensure_indexes
from .routes import AnalysisEventBroker, router as analyses_router
from dotenv import load_dotenv
from fastapi import FastAPI

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

@asynccontextmanager
async def lifespan(app: FastAPI):
    client.admin.command("ping")
    ensure_indexes(database)
    app.state.database = database
    app.state.event_broker = AnalysisEventBroker()
    try:
        yield
    finally:
        client.close()

app = FastAPI(title="Terravyn API", lifespan=lifespan)
app.include_router(analyses_router)



@app.get("/health")
def health_check():
    return {"status": "ok"}