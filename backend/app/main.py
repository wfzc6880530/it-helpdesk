from fastapi import FastAPI
from sqlalchemy import text
from app.database import engine

app = FastAPI(title="IT Helpdesk API", version="0.1.0")

@app.get("/api/v1/health")
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok", "database": "ok"}
    except Exception:
        return {"status": "degraded", "database": "unavailable"}
