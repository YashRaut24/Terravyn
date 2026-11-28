from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

app = FastAPI(title="Terravyn API")


@app.get("/health")
def health_check():
    return {"status": "ok"}