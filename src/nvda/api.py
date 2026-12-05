"""HTTP service. Loads the serving model; trains an initial one if none exists."""
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from nvda import lifecycle
from nvda.data import canonical_sha256, load_dataset
from nvda.registry import ModelUnavailable, Registry

log = logging.getLogger("nvda")


def registry() -> Registry:
    return Registry(Path(os.environ.get("MODEL_DIR", "state/models")))


def bootstrap(models: Registry) -> None:
    """First start only: train on the offline dataset. The gate still applies."""
    if models.pointer():
        return
    bars = load_dataset(Path(os.environ.get("DATASET_PATH", "data/nvda.csv")))
    context = {"data_sha256": canonical_sha256(bars), "data_rows": len(bars),
               "trigger": "bootstrap"}
    result = lifecycle.train_candidate(models, bars, context)
    log.warning("bootstrap training: %s %s", result["model_version"], result["outcome"])


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        bootstrap(registry())
    except Exception:  # stay alive and report not ready
        log.exception("bootstrap failed")
    yield


app = FastAPI(title="nvda market intelligence", lifespan=lifespan)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "roll_no": os.environ.get("ROLL_NO", "")}


@app.get("/ready")
def ready() -> JSONResponse:
    try:
        _, manifest = registry().serving()
    except ModelUnavailable:
        return JSONResponse({"ready": False, "model_version": None}, status_code=503)
    return JSONResponse({"ready": True, "model_version": manifest["model_version"]})
