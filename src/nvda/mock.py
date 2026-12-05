"""Local stand-in for the instructor API, for development only.

Warm-up bars come from the local CSV. Replay bars are SYNTHETIC (a seeded random walk) and are not
market data. Control routes under /_control exist only here.
"""
import hashlib
import json
import os
import random
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from nvda.data import load_dataset

REQUIRED = ("schema_version", "roll_no", "session_id", "event_id", "symbol", "as_of",
            "target_date", "status", "direction", "probability_up", "model_version",
            "model_sha256", "trained_through", "data_sha256", "drift_detected", "reason_code")
REASONS = ("INVALID_DATA", "INSUFFICIENT_DATA", "MODEL_UNAVAILABLE", "DRIFT_UNSAFE")


def synthetic_continuation(bars: list[dict], count: int, seed: int = 11,
                           volatility: float = 0.02, drift_after: int | None = None
                           ) -> list[dict]:
    """With drift_after, later bars carry SYNTHETIC drift: 6x volatility, 8x volume."""
    rng, out = random.Random(seed), []
    day, close = date.fromisoformat(bars[-1]["date"]), bars[-1]["close"]
    for number in range(count):
        drifted = drift_after is not None and number >= drift_after
        scale = volatility * (6 if drifted else 1)
        day += timedelta(days=1)
        while day.weekday() > 4:
            day += timedelta(days=1)
        opening = round(close * (1 + rng.gauss(0, scale / 4)), 4)
        close = round(opening * (1 + max(-0.4, min(0.4, rng.gauss(0, scale)))), 4)
        out.append({"date": day.isoformat(), "open": opening,
                    "high": round(max(opening, close) * 1.01, 4),
                    "low": round(min(opening, close) * 0.99, 4), "close": close,
                    "volume": int(abs(rng.gauss(1.5e7, 3e6))) * (8 if drifted else 1)})
    return out


def _error(status: int, code: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error_code": code, "message": code.lower()}, status, headers=headers)


class Session:
    def __init__(self, warmup, future, session_id, token, roll_no, window=90):
        self.bars, self.future = list(warmup), list(future)
        self.session_id, self.token, self.roll_no, self.window = session_id, token, roll_no, window
        self.phase, self.event, self.deadline = "WAITING", 0, None
        self.predictions, self.evidence = {}, {}
        self.failures: list[int] = []  # statuses to inject on the next POSTs
        self.corrupt: dict = {}  # changes applied to the latest bar of the current snapshot
        self.lock = threading.RLock()
        self.polled = threading.Event()  # set by the first authorised session request

    @property
    def event_id(self):
        return f"evt-{self.event:04d}" if self.event else None

    def release(self) -> bool:
        with self.lock:
            self.corrupt = {}
            if len(self.future) < 2:  # keep one bar back as the final target day
                self.bars += self.future
                self.future = []
                self.phase, self.deadline = "FINISHED", None
                return False
            self.bars.append(self.future.pop(0))
            self.event += 1
            self.phase = "OPEN"
            end = datetime.now(timezone.utc) + timedelta(seconds=self.window)
            self.deadline = end.strftime("%Y-%m-%dT%H:%M:%SZ")
            return True

    def state(self) -> dict:
        open_like = self.phase in ("OPEN", "CLOSED")
        return {
            "session_id": self.session_id, "symbol": "NVDA", "mode": "REPLAY",
            "phase": self.phase,
            "as_of": self.bars[-1]["date"] if self.phase != "WAITING" else None,
            "next_session": self.future[0]["date"] if open_like else None,
            "event_id": self.event_id if open_like else None,
            "deadline_utc": self.deadline, "poll_seconds": 1,
        }

    def snapshot(self, limit: int) -> dict:
        rows = [dict(b) for b in self.bars[-limit:]]
        if self.corrupt:
            rows[-1].update(self.corrupt)
        state = self.state()
        return {"session_id": self.session_id, "event_id": state["event_id"],
                "as_of": state["as_of"], "bars": rows}


def check_prediction(s: Session, p: dict) -> str | None:
    if any(key not in p for key in REQUIRED):
        return "MISSING_FIELD"
    if p["schema_version"] != "1.0" or p["symbol"] != "NVDA":
        return "BAD_SCHEMA"
    if p["status"] == "PREDICTED":
        prob = p["probability_up"]
        if not isinstance(prob, float) or not 0 <= prob <= 1:
            return "BAD_PROBABILITY"
        if p["direction"] != ("UP" if prob > 0.5 else "DOWN") or p["reason_code"] != "OK":
            return "BAD_DIRECTION"
        if not p["model_version"] or len(p["model_sha256"] or "") != 64:
            return "BAD_MODEL"
        if (p["trained_through"] or "9999") > p["as_of"]:
            return "TRAINED_IN_FUTURE"
    elif p["status"] == "ABSTAINED":
        if p["direction"] is not None or p["probability_up"] is not None:
            return "BAD_ABSTENTION"
        if p["reason_code"] not in REASONS:
            return "BAD_REASON"
    else:
        return "BAD_STATUS"
    if p["data_sha256"] is None and p["reason_code"] != "INVALID_DATA":
        return "MISSING_DATA_HASH"
    return None


def create_app(session: Session) -> FastAPI:
    app = FastAPI(title="mock instructor api")

    def authorised(request: Request) -> bool:
        return request.headers.get("authorization") == f"Bearer {session.token}"

    def accept(store: dict, key, payload: dict):
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        if key in store:
            old_digest, receipt = store[key][:2]
            return JSONResponse(receipt, 200) if old_digest == digest else _error(409, "CONFLICT")
        receipt = {"receipt_id": hashlib.sha256(f"{key}".encode()).hexdigest()[:32],
                   "accepted_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "status": "ACCEPTED"}
        store[key] = (digest, receipt, payload)
        return JSONResponse(receipt, 201)

    def injected():
        if session.failures:
            status = session.failures.pop(0)
            return _error(status, "INJECTED", {"Retry-After": "1"})
        return None

    @app.get("/v1/session")
    def get_session(request: Request):
        if not authorised(request):
            return _error(401, "UNAUTHORIZED")
        session.polled.set()
        return session.state()

    @app.get("/v1/bars")
    def get_bars(request: Request, limit: int = 750):
        if not authorised(request):
            return _error(401, "UNAUTHORIZED")
        return session.snapshot(max(1, min(limit, 1500)))

    @app.post("/v1/predictions")
    async def predictions(request: Request):
        if not authorised(request):
            return _error(401, "UNAUTHORIZED")
        if failure := injected():
            return failure
        p = await request.json()
        with session.lock:
            if p.get("roll_no") != session.roll_no or p.get("session_id") != session.session_id:
                return _error(403, "IDENTITY_MISMATCH")
            if problem := check_prediction(session, p):
                return _error(422, problem)
            key = (p["session_id"], p["event_id"])
            if key not in session.predictions:
                if p["event_id"] != session.event_id or session.phase != "OPEN":
                    return _error(409, "CLOSED_OR_STALE")
                if (p["as_of"], p["target_date"]) != (session.bars[-1]["date"],
                                                     session.future[0]["date"]):
                    return _error(422, "BAD_DATES")
            return accept(session.predictions, key, p)

    @app.post("/v1/agent-events")
    async def agent_events(request: Request):
        if not authorised(request):
            return _error(401, "UNAUTHORIZED")
        if failure := injected():
            return failure
        raw = await request.body()
        if len(raw) > 65536:
            return _error(413, "TOO_LARGE")
        p = json.loads(raw)
        keys = ("schema_version", "roll_no", "session_id", "event_id", "evidence_id",
                "timestamp_utc", "action", "outcome", "model_version", "details")
        if any(k not in p for k in keys) or not isinstance(p["details"], dict):
            return _error(422, "BAD_SCHEMA")
        if p["roll_no"] != session.roll_no or p["session_id"] != session.session_id:
            return _error(403, "IDENTITY_MISMATCH")
        return accept(session.evidence, (p["session_id"], p["evidence_id"]), p)

    @app.get("/_control/summary")
    def summary():
        return {"phase": session.phase, "event": session.event_id,
                "predictions": [v[2] for v in session.predictions.values()],
                "evidence_count": len(session.evidence)}

    return app


def from_environment() -> FastAPI:
    """uvicorn --factory nvda.mock:from_environment : releases one event every few seconds."""
    bars = load_dataset(Path(os.environ.get("DATASET_PATH", "data/nvda.csv")))
    after = os.environ.get("MOCK_DRIFT_AFTER")
    future = synthetic_continuation(bars, int(os.environ.get("MOCK_EVENTS", "8")) + 1,
                                    drift_after=int(after) if after else None)
    session = Session(
        bars, future,
        os.environ.get("SESSION_ID", "mock-01"), os.environ.get("MARKET_API_TOKEN", "fake-token"),
        os.environ.get("ROLL_NO", "00X-0000"))
    pace = float(os.environ.get("MOCK_PACE_SECONDS", "8"))

    def drive():
        session.polled.wait()  # like the instructor, release only once a client listens
        time.sleep(pace)
        while session.release():
            time.sleep(pace)

    threading.Thread(target=drive, daemon=True).start()
    return create_app(session)
