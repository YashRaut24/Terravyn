from pathlib import Path
from contextlib import asynccontextmanager

from .db import client, database
from dotenv import load_dotenv
from fastapi import FastAPI

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

@asynccontextmanager
async def lifespan(app: FastAPI):
    client.admin.command("ping")
    app.state.database = database
    try:
        yield
    finally:
        client.close()

app = FastAPI(title="Terravyn API", lifespan=lifespan)



@app.get("/health")
def health_check():
    return {"status": "ok"}