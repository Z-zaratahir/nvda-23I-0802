"""HTTP service. Skeleton: liveness and readiness only; no model is loaded yet."""
import os

from fastapi import FastAPI
from fastapi.responses import JSONResponse

app = FastAPI(title="nvda market intelligence")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "roll_no": os.environ.get("ROLL_NO", "")}


@app.get("/ready")
def ready() -> JSONResponse:
    return JSONResponse({"ready": False, "model_version": None}, status_code=503)
