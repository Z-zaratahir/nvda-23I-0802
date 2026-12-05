"""HTTP service on port 8000. Starting it also starts the agent."""
import json
import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from nvda import config, lifecycle, metrics
from nvda.agent import Agent
from nvda.client import MarketClient
from nvda.data import canonical_sha256, load_dataset
from nvda.journal import Journal
from nvda.registry import ModelUnavailable, Registry
from nvda.store import Store

log = logging.getLogger("nvda")


def bootstrap(models: Registry, settings: config.Settings) -> None:
    """First start only: train on the offline dataset. The gate still applies."""
    if models.pointer():
        return
    bars = load_dataset(settings.dataset_path)
    context = {"data_sha256": canonical_sha256(bars), "data_rows": len(bars),
               "data_last_date": bars[-1]["date"], "trigger": "bootstrap"}
    result = lifecycle.train_candidate(models, bars, context)
    log.warning("bootstrap training: %s %s", result["model_version"], result["outcome"])


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = config.load()  # replay without credentials stops here with a clear message
    models = Registry(settings.model_dir)
    store = Store(settings.state_dir / "agent.db")
    journal = Journal(settings.evidence_path, settings.roll_no)
    app.state.settings, app.state.models, app.state.store = settings, models, store
    try:
        bootstrap(models, settings)
    except Exception:  # stay alive and report not ready
        log.exception("bootstrap failed")
    stop, thread = threading.Event(), None
    if settings.mode == "replay":
        client = MarketClient(settings.api_url, settings.token)
        agent = Agent(settings, store, journal, models, client)
        thread = threading.Thread(target=agent.run, args=(stop,), daemon=True)
        thread.start()
    else:
        try:
            Agent(settings, store, journal, models).offline_check(
                load_dataset(settings.dataset_path))
        except Exception:
            log.exception("offline check failed")
    yield
    stop.set()
    if thread:
        thread.join(timeout=10)


app = FastAPI(title="nvda market intelligence", lifespan=lifespan)


@app.get("/health")
def health(request: Request) -> dict:
    return {"status": "ok", "roll_no": request.app.state.settings.roll_no}


@app.get("/ready")
def ready(request: Request) -> JSONResponse:
    try:
        _, manifest = request.app.state.models.serving()
        request.app.state.store.get("status")  # the state database must be readable
    except Exception as error:
        if not isinstance(error, ModelUnavailable):
            log.exception("readiness check failed")
        return JSONResponse({"ready": False, "model_version": None}, status_code=503)
    return JSONResponse({"ready": True, "model_version": manifest["model_version"]})


@app.get("/prediction/latest")
def latest(request: Request) -> JSONResponse:
    payload = request.app.state.store.latest_payload()
    if payload is None:
        return JSONResponse({"error_code": "NO_PREDICTION", "message": "no attempt yet"},
                            status_code=404)
    return JSONResponse(json.loads(payload))


@app.get("/agent/status")
def status(request: Request) -> dict:
    """state is the outcome of the last action; both are null before anything happened."""
    store, settings = request.app.state.store, request.app.state.settings
    current = store.get("status", {})
    events = store.events(settings.session_id)
    try:
        version = request.app.state.models.serving()[1]["model_version"]
    except ModelUnavailable:
        version = None
    drift_state = store.get("drift_state")
    return {
        "roll_no": settings.roll_no,
        "last_event_id": events[-1]["event_id"] if events else None,
        "state": current.get("state"),
        "last_action": current.get("last_action"),
        "model_version": version,
        "drift_detected": None if drift_state is None
        else any(e["active"] for e in drift_state.values()),
        "last_receipt_id": store.last_receipt_id(),
    }


@app.get("/metrics")
def prometheus(request: Request) -> Response:
    state = request.app.state
    body = metrics.render(state.store, state.models, state.settings.session_id)
    return Response(body, media_type="text/plain; version=0.0.4; charset=utf-8")
