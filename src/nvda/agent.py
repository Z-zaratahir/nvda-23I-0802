"""Deterministic operating policy over explicit tools. Every tool call is traced.

One cycle: observe the session, handle at most one event (fetch, validate, drift check, predict or
abstain, submit), settle matured labels, start retraining on a new alert, deliver evidence.
"""
import json
import logging
import math
import threading
import time
from datetime import datetime, timezone

from nvda import drift, features, lifecycle, model
from nvda.config import Settings
from nvda.data import canonical_sha256, validate_bars
from nvda.journal import Journal, now
from nvda.registry import ModelUnavailable, Registry
from nvda.store import Store

log = logging.getLogger("nvda.agent")

SYMBOL = "NVDA"
BASIS_BREAK = 0.60
PERMANENT = (409, 413, 422)
AUTH = (401, 403)
EVIDENCE_PER_CYCLE = 10
PROBATION_LABELS = 20
PROBATION_MARGIN = 0.01
MAX_WAIT = 300.0
ABSTAIN_MARGIN = 15.0
CENTRAL_ACTIONS = {"VALIDATE", "DRIFT_CHECK", "RETRAIN_REQUESTED", "TRAIN", "QUALITY_CHECK",
                   "PROMOTE", "REJECT", "ABSTAIN", "ERROR"}


def _seconds_left(deadline: str | None) -> float:
    if not deadline:
        return float("inf")
    try:
        end = datetime.fromisoformat(deadline.replace("Z", "+00:00"))
        return (end - datetime.now(timezone.utc)).total_seconds()
    except (ValueError, TypeError, AttributeError):
        return float("inf")  # unreadable deadline: the server decides


class Agent:
    def __init__(self, settings: Settings, store: Store, journal: Journal, registry: Registry,
                 client=None, *, background: bool = True):
        self.s, self.store, self.journal, self.registry = settings, store, journal, registry
        self.client = client
        self.background = background
        self._training: threading.Thread | None = None
        self._auth_blocked: set = set()
        self._retry_at: dict = {}
        self._evidence_after = 0.0
        self._evidence_blocked = False
        self._request_lock = threading.Lock()
        self._model_lock = threading.Lock()  # promotion and rollback never overlap
        self.finished = False

    # ---- tracing -------------------------------------------------------------------------
    def trace(self, action: str, outcome: str, details: dict, event_id: str | None = None,
              model_version: str | None = None, *, central: bool | None = None) -> str | None:
        session = self.s.session_id or "offline"
        self.journal.agent_event(session, event_id, action, outcome, model_version, details)
        self.store.set("status", {**self.store.get("status", {}), "last_action": action,
                                  "state": outcome})
        if central is None:
            central = action in CENTRAL_ACTIONS and not (action == "VALIDATE" and outcome == "PASS")
        evidence_id = None
        if central and self.s.mode == "replay" and event_id is not None:
            number = self.store.increment("evidence_sequence")
            evidence_id = f"{event_id}-{action}-{number}"[-128:]
            envelope = {
                "schema_version": "1.0", "roll_no": self.s.roll_no, "session_id": session,
                "event_id": event_id, "evidence_id": evidence_id, "timestamp_utc": now(),
                "action": action, "outcome": outcome, "model_version": model_version,
                "details": details,
            }
            text = json.dumps(envelope)
            if len(text.encode()) > 60_000:
                envelope["details"] = {"truncated": True, "note": "see local agent_events.jsonl"}
                text = json.dumps(envelope)
            self.store.queue_evidence(session, evidence_id, text)
        return evidence_id

    def _serving(self):
        try:
            return self.registry.serving()
        except ModelUnavailable:
            return None, None

    # ---- main cycle ----------------------------------------------------------------------
    def cycle(self) -> float:
        """Run one poll. Returns the seconds to wait before the next one."""
        wait = self.s.poll_seconds
        if self.finished:
            self.retry_pending()
            self.deliver_evidence()
            return wait
        reply = self.client.session()
        session = reply.body
        if reply.status != 200 or not isinstance(session, dict):
            self.trace("ERROR", "SESSION_UNAVAILABLE", {"error": reply.error,
                       "http_status": reply.status}, central=False)
            self.retry_pending()
            return min(max(wait, reply.retry_after or 0), MAX_WAIT)
        if session.get("session_id") != self.s.session_id or session.get("symbol") != SYMBOL:
            self.trace("ERROR", "SESSION_MISMATCH", {
                "received_symbol": str(session.get("symbol"))[:40],
                "received_session": str(session.get("session_id"))[:128]}, central=False)
            return wait
        server_wait = session.get("poll_seconds")
        if (isinstance(server_wait, (int, float)) and not isinstance(server_wait, bool)
                and 0 < server_wait < float("inf")):
            wait = float(min(server_wait, MAX_WAIT))
        phase = session.get("phase")
        self.store.set("status", {**self.store.get("status", {}), "phase": phase})
        if phase == "OPEN" and isinstance(session.get("event_id"), str):
            self.handle_event(session, wait)
        elif phase == "WAITING" and not self.store.history(self.s.session_id):
            self._warm_up()
        elif phase == "FINISHED":
            self._finish()
        self.retry_pending()
        self.retrain_if_pending()
        self.check_probation()
        self.deliver_evidence()
        pending = [t for t in self._retry_at.values() if t > time.monotonic()]
        return min([wait, *[max(t - time.monotonic(), 0.5) for t in pending]])

    def retry_pending(self) -> None:
        """Resend stored payloads. A late identical retry can only recover a receipt."""
        for event in self.store.events(self.s.session_id, "pending"):
            self.submit(event["event_id"])

    def _warm_up(self) -> None:
        reply = self.client.bars(self.s.bars_limit)
        bars = reply.body.get("bars") if isinstance(reply.body, dict) else None
        report = validate_bars(bars)
        if (reply.status == 200 and report.valid
                and reply.body.get("session_id") == self.s.session_id):
            self.store.merge_history(self.s.session_id, report.valid,
                                     report.valid[0]["date"], report.valid[-1]["date"])
            self.trace("FETCH", "WARM_UP", {"rows": len(report.valid),
                       "issues": len(report.issues)})

    # ---- one event -------------------------------------------------------------------------
    def handle_event(self, session: dict, wait: float) -> None:
        sid, event_id = self.s.session_id, session["event_id"]
        if self.store.event(sid, event_id):
            return  # already decided; retry_pending resends if needed
        started = time.monotonic()
        reply = self.client.bars(self.s.bars_limit)
        body = reply.body
        if reply.status != 200 or not isinstance(body, dict):
            self.trace("FETCH", "FAILED", {"error": reply.error, "http_status": reply.status},
                       event_id, central=False)
            if _seconds_left(session.get("deadline_utc")) > max(2 * wait, ABSTAIN_MARGIN):
                return  # there is still time to receive a usable snapshot
            snapshot = self.journal.snapshot(sid, event_id, reply.raw)
            bars = None
        elif (body.get("session_id"), body.get("event_id"), body.get("as_of")) != (
                sid, event_id, session.get("as_of")):
            self.trace("FETCH", "DISCARDED_MISMATCH", {
                "received_event": str(body.get("event_id"))[:128],
                "received_as_of": str(body.get("as_of"))[:32]}, event_id, central=False)
            return
        else:
            snapshot = self.journal.snapshot(sid, event_id, reply.raw)
            bars = body.get("bars")
            self.trace("FETCH", "OK", {"rows": len(bars) if isinstance(bars, list) else None,
                       "snapshot": snapshot}, event_id)

        payload, probability, baseline = self.decide(session, bars, snapshot)
        text = json.dumps(payload, separators=(",", ":"))
        self.store.add_event(sid, event_id, payload["as_of"], session.get("deadline_utc"),
                             payload["status"], probability, text, baseline)
        self.submit(event_id)
        self.store.observe_latency(time.monotonic() - started)

    def decide(self, session: dict, bars, snapshot: str):
        sid, event_id, as_of = self.s.session_id, session["event_id"], session.get("as_of")
        report = validate_bars(bars)
        rows = bars if isinstance(bars, list) else []
        data_sha = canonical_sha256(rows) if rows else None
        problems = []
        if not rows:
            problems.append("no_bars")
        if data_sha is None:
            problems.append("snapshot_not_serializable")
        bad = {i.index for i in report.issues}
        if any(i >= len(rows) - features.MIN_ROWS for i in bad):
            problems.append("invalid_row_in_feature_window")
        if any(b["date"] > str(as_of) for b in report.valid):
            problems.append("bar_after_as_of")
        if not report.valid or report.valid[-1]["date"] != as_of:
            problems.append("no_valid_bar_for_as_of")
        first_time = self.store.get("decided_event") != [sid, event_id]
        if report.issues and first_time:
            self.store.increment("validation_failures", len(bad))
        self.trace("VALIDATE", "FAIL" if report.issues or problems else "PASS", {
            "invalid_rows": len(bad), "problems": problems, "snapshot": snapshot,
            "issues": [{"index": i.index, "date": i.date, "reason": i.reason}
                       for i in report.issues[:20]],
        }, event_id)

        usable = [b for b in report.valid if b["date"] <= str(as_of)]
        if usable and "bar_after_as_of" not in problems:
            self.store.merge_history(sid, usable, usable[0]["date"], str(as_of))
        history = self.store.history(sid, str(as_of))
        self.settle(history)

        statistics = drift.data_statistics(history) if not problems else None
        z = self._performance_z()
        over = drift.exceeded(statistics, z)
        # an unusable snapshot says nothing about the distribution: alert state is left as it is
        state = self.store.get("drift_state", {})
        new = []
        if not problems and first_time:
            state, new = drift.update(state, over)
            if new:  # saved first: a crash here must not swallow the alert
                self._save_request(event_id, new, as_of, None)
            self.store.set("drift_state", state)
        self.store.set("decided_event", [sid, event_id])
        flag = drift.detected(state)
        _, manifest = self._serving()
        version = manifest["model_version"] if manifest else None
        check_id = self.trace("DRIFT_CHECK", "DETECTED" if flag else
                   ("SKIPPED_INVALID_DATA" if problems else "NOT_DETECTED"), {
            "statistics": statistics, "thresholds": drift.THRESHOLDS, "calibration_z": z,
            "calibration_limit": drift.PERFORMANCE_Z, "window": drift.WINDOW,
            "reference": drift.REFERENCE, "exceeded": over, "new_alerts": new,
            "persistence": drift.PERSISTENCE,
        }, event_id, version)
        if new:
            self._request_retrain(event_id, new, as_of, check_id)

        reason, probability = None, None
        baseline = None
        if problems:
            reason = "INVALID_DATA"
        elif len(history) < features.MIN_ROWS:
            reason = "INSUFFICIENT_DATA"
        elif abs(history[-1]["close"] / history[-2]["close"] - 1) > BASIS_BREAK:
            reason = "DRIFT_UNSAFE"
        pipeline, manifest = self._serving()
        if manifest and manifest["trained_through"] > str(as_of):
            pipeline = manifest = None  # trained on data not visible at this date
        if reason is None and manifest is None:
            reason = "MODEL_UNAVAILABLE"
        if reason is None:
            baseline = features.baseline(features.labels(history), len(history) - 1)
            x = features.build(history[-features.MIN_ROWS:])[-1:]
            probability = float(model.predict(pipeline, x)[0])
            if not (math.isfinite(probability) and 0 <= probability <= 1):
                reason, probability = "MODEL_UNAVAILABLE", None

        version = manifest["model_version"] if manifest else None
        payload = {
            "schema_version": "1.0", "roll_no": self.s.roll_no, "session_id": sid,
            "event_id": event_id, "symbol": SYMBOL, "as_of": as_of,
            "target_date": session.get("next_session"),
            "status": "ABSTAINED" if reason else "PREDICTED",
            "direction": None if reason else ("UP" if probability > 0.5 else "DOWN"),
            "probability_up": probability, "model_version": version,
            "model_sha256": manifest["model_sha256"] if manifest else None,
            "trained_through": manifest["trained_through"] if manifest else None,
            "data_sha256": data_sha, "drift_detected": flag, "reason_code": reason or "OK",
        }
        self.trace("ABSTAIN" if reason else "PREDICT", reason or "OK", {
            "probability_up": probability, "baseline_probability": baseline,
            "history_rows": len(history),
        }, event_id, version)
        return payload, probability, baseline

    # ---- submission ------------------------------------------------------------------------
    def submit(self, event_id: str) -> None:
        """One attempt with the stored payload. Retries happen on later cycles."""
        sid = self.s.session_id
        event = self.store.event(sid, event_id)
        if event["state"] != "pending" or event_id in self._auth_blocked:
            return
        if time.monotonic() < self._retry_at.get(event_id, 0):
            return
        attempt = event["attempts"] + 1
        self.store.update_event(sid, event_id, attempts=attempt)  # recorded before sending
        reply = self.client.post("/v1/predictions", event["payload"])
        accepted = (reply.status in (200, 201) and isinstance(reply.body, dict)
                    and bool(reply.body.get("receipt_id")))
        self.journal.prediction_attempt(
            sid, event_id, attempt, json.loads(event["payload"]), reply.status,
            reply.body if accepted else None, None if accepted else (reply.error or "no_receipt"))
        details = {"attempt": attempt, "http_status": reply.status, "error": reply.error}
        if accepted:
            self.store.update_event(sid, event_id, state="accepted",
                                    receipt=json.dumps(reply.body))
            self._retry_at.pop(event_id, None)
            self.trace("SUBMIT", "ACCEPTED",
                       {**details, "receipt_id": reply.body["receipt_id"]}, event_id)
            return
        self.store.increment("submission_failures")
        if reply.status in PERMANENT:
            self.store.update_event(sid, event_id, state="rejected")
            self.trace("ERROR", "SUBMISSION_REJECTED", details, event_id)
        elif reply.status in AUTH:
            self._auth_blocked.add(event_id)
            self.trace("ERROR", "AUTHENTICATION_OR_IDENTITY", details, event_id, central=False)
        else:
            late = _seconds_left(event["deadline"]) <= 0
            delay = reply.retry_after or (min(2.0 ** min(attempt, 6), 60.0) if late else 1.0)
            self._retry_at[event_id] = time.monotonic() + max(delay, 1.0)
            self.trace("ERROR" if late else "SUBMIT",
                       "DEADLINE_PASSED_AWAITING_SERVER" if late else "RETRY_SCHEDULED",
                       details, event_id)

    def _finish(self) -> None:
        reply = self.client.bars(self.s.bars_limit)
        bars = reply.body.get("bars") if isinstance(reply.body, dict) else None
        report = validate_bars(bars)
        if (reply.status != 200 or not report.valid
                or reply.body.get("session_id") != self.s.session_id):
            return  # try again next cycle
        self.store.merge_history(self.s.session_id, report.valid,
                                 report.valid[0]["date"], report.valid[-1]["date"])
        self.settle(self.store.history(self.s.session_id))
        self.finished = True
        self.trace("FETCH", "FINISHED", {"rows": len(report.valid),
                   "settled": len(self._matured())})

    # ---- delayed labels ----------------------------------------------------------------------
    def settle(self, history: list[dict]) -> None:
        """An event matures only when both its as_of and its target_date bars are valid."""
        close = {b["date"]: b["close"] for b in history}
        for event in self.store.events(self.s.session_id):
            target = json.loads(event["payload"]).get("target_date")
            if event["as_of"] not in close or target not in close:
                continue
            outcome = int(close[target] > close[event["as_of"]])
            if outcome != event["outcome"]:  # recomputed if a later snapshot repairs a bar
                self.store.update_event(self.s.session_id, event["event_id"], outcome=outcome)

    def _matured(self) -> list[dict]:
        return [e for e in self.store.events(self.s.session_id)
                if e["outcome"] is not None and e["probability"] is not None]

    def _performance_z(self) -> float | None:
        matured = self._matured()
        return drift.performance_z([e["outcome"] for e in matured],
                                   [e["probability"] for e in matured])

    # ---- retraining ----------------------------------------------------------------------------
    def _save_request(self, event_id: str, alerts: list[str], as_of: str,
                      trigger_id: str | None) -> None:
        request = {"event_id": event_id, "alerts": alerts, "as_of": as_of, "blocked": False,
                   "trigger_evidence_id": trigger_id}
        with self._request_lock:
            self.store.set("retrain_pending", request)

    def _request_retrain(self, event_id: str, alerts: list[str], as_of: str,
                         trigger_id: str | None) -> None:
        self._save_request(event_id, alerts, as_of, trigger_id)
        self.trace("RETRAIN_REQUESTED", "QUEUED", {
            "alerts": alerts, "label_cutoff": as_of, "trigger_evidence_id": trigger_id}, event_id)

    def _close_request(self, request: dict, replacement: dict | None) -> None:
        with self._request_lock:
            current = self.store.get("retrain_pending")
            if current and current["event_id"] == request["event_id"]:
                self.store.set("retrain_pending", replacement)

    def retrain_if_pending(self) -> None:
        request = self.store.get("retrain_pending")
        if not request or (self._training and self._training.is_alive()):
            return
        history = self.store.history(self.s.session_id)
        if request.get("blocked") and len(history) <= request.get("rows", 0):
            return  # nothing new since the blocked attempt
        if not self.background:
            self._train(request, history)
            return
        self._training = threading.Thread(target=self._train, args=(request, history),
                                          daemon=True)
        self._training.start()

    def _train(self, request: dict, history: list[dict]) -> None:
        event_id = request["event_id"]
        context = {"data_sha256": canonical_sha256(history), "data_rows": len(history),
                   "data_last_date": history[-1]["date"] if history else None,
                   "trigger": f"drift:{event_id}"}
        lineage = {"trigger_evidence_id": request.get("trigger_evidence_id")}
        before = self.store.get("probation")
        try:
            with self._model_lock:
                result = self._train_on_probation(history, context, event_id)
        except model.InsufficientData as error:
            self.store.set("probation", before)
            self._close_request(request, {**request, "blocked": True, "rows": len(history)})
            self.trace("TRAIN", "BLOCKED_INSUFFICIENT_DATA",
                       {"reason": str(error), **context, **lineage}, event_id)
            return
        except Exception as error:
            log.exception("training failed")
            if (self.registry.pointer() or {}).get("version") == (before or {}).get("version"):
                self.store.set("probation", before)
            self._close_request(request, None)
            self.store.increment("retrains_failed")
            self.trace("TRAIN", "FAILED", {"error": type(error).__name__, **context, **lineage},
                       event_id)
            return
        self._close_request(request, None)
        outcome, version, gate = result["outcome"], result["model_version"], result["gate"]
        self.store.increment(f"retrains_{outcome}")
        self.trace("TRAIN", "COMPLETED", {"alerts": request["alerts"],
                   "mlflow_run_id": result["mlflow_run_id"], **context, **lineage},
                   event_id, version)
        self.trace("QUALITY_CHECK", "PASS" if gate["passed"] else "FAIL", {
            "candidate": gate["candidate"], "incumbent": gate["incumbent"],
            "criteria": gate["criteria"], "checks": gate["checks"],
        }, event_id, version)
        serving = self._serving()[1]
        self.trace("PROMOTE" if outcome == "promoted" else "REJECT", outcome.upper(), {
            "previous_version": result["previous_version"],
            "previous_sha256": result["previous_sha256"], "candidate_version": version,
            "candidate_sha256": result["model_sha256"],
            "serving_version": serving["model_version"] if serving else None,
            "serving_sha256": serving["model_sha256"] if serving else None,
        }, event_id, version)

    # ---- probation -------------------------------------------------------------------------------
    def _train_on_probation(self, history: list[dict], context: dict, event_id: str) -> dict:
        """Run one attempt with the fallback recorded first, so a crash cannot lose it.

        The fallback is the last model that finished probation, even after repeated promotions.
        """
        open_trial = self.store.get("probation")
        serving = self._serving()[1]
        if not serving:
            return lifecycle.train_candidate(self.registry, history, context)
        intent = {"version": None, "previous": serving["model_version"],
                  "after": history[-1]["date"], "event_id": event_id}
        if open_trial:
            intent = dict(open_trial)
        self.store.set("probation", intent)
        result = lifecycle.train_candidate(self.registry, history, context)
        if result["outcome"] == "promoted":
            self.store.set("probation", {**intent, "version": result["model_version"],
                           "after": history[-1]["date"], "event_id": event_id})
        else:
            self.store.set("probation", open_trial)
        return result

    def check_probation(self) -> None:
        """Shadow-score the last proven model; restore it if the promoted one does clearly worse."""
        if not self._model_lock.acquire(blocking=False):
            return  # a promotion is in progress; look again next cycle
        try:
            self._judge_probation()
        finally:
            self._model_lock.release()

    def _judge_probation(self) -> None:
        trial = self.store.get("probation")
        if not trial:
            return
        pointer = self.registry.pointer()
        if not pointer or pointer["version"] == trial["previous"]:
            self.store.set("probation", None)
            return
        if pointer["version"] != trial["version"]:  # promoted just before a crash, or manually
            trial = {**trial, "version": pointer["version"]}
            self.store.set("probation", trial)
        history = self.store.history(self.s.session_id)
        position = {b["date"]: i for i, b in enumerate(history)}
        events = [e for e in self._matured()
                  if e["as_of"] >= trial["after"] and e["as_of"] in position
                  and position[e["as_of"]] >= features.MIN_ROWS - 1]
        if len(events) < PROBATION_LABELS:
            return
        events = events[:PROBATION_LABELS]
        x = features.build(history)[[position[e["as_of"]] for e in events]]
        try:
            promoted = model.predict(self.registry.load(trial["version"])[0], x)
            shadow = model.predict(self.registry.load(trial["previous"])[0], x)
        except ModelUnavailable as error:
            self.store.set("probation", None)
            self.trace("ERROR", "PROBATION_UNAVAILABLE", {"error": str(error)}, trial["event_id"])
            return
        outcomes = [e["outcome"] for e in events]
        new = float(((promoted - outcomes) ** 2).mean())
        old = float(((shadow - outcomes) ** 2).mean())
        details = {"labels": len(events), "promoted_brier": new, "previous_brier": old,
                   "margin": PROBATION_MARGIN, "promoted_version": trial["version"],
                   "previous_version": trial["previous"]}
        if new > old + PROBATION_MARGIN:
            restored = self.registry.rollback(
                "worse than the previous model during probation", to=trial["previous"])
            sha = self.registry.manifest(restored)["model_sha256"]
            self.trace("PROMOTE", "ROLLED_BACK", {**details, "serving_version": restored,
                       "serving_sha256": sha}, trial["event_id"], restored)
        else:
            self.trace("QUALITY_CHECK", "PROBATION_PASSED", details, trial["event_id"],
                       trial["version"])
        self.store.set("probation", None)  # only after the action: a crash repeats the check

    # ---- evidence --------------------------------------------------------------------------------
    def deliver_evidence(self) -> None:
        if self._evidence_blocked or time.monotonic() < self._evidence_after:
            return
        for item in self.store.pending_evidence(self.s.session_id, EVIDENCE_PER_CYCLE):
            reply = self.client.post("/v1/agent-events", item["payload"])
            accepted = (reply.status in (200, 201) and isinstance(reply.body, dict)
                        and bool(reply.body.get("receipt_id")))
            self.journal.evidence_attempt(
                json.loads(item["payload"]), reply.status, reply.body if accepted else None,
                None if accepted else (reply.error or "no_receipt"))
            if accepted:
                state = "delivered"
            elif reply.status in PERMANENT:
                state = "rejected"
            else:
                state = "pending"
            self.store.update_evidence(
                self.s.session_id, item["evidence_id"], state,
                json.dumps(reply.body) if accepted else None)
            if reply.status in AUTH:
                self._evidence_blocked = True
            if state == "pending":
                self._evidence_after = time.monotonic() + (reply.retry_after or 0)
                return  # server is busy or unreachable: stop until the next cycle

    # ---- offline ---------------------------------------------------------------------------------
    def offline_check(self, bars: list[dict]) -> None:
        """No network: trace validation, drift and a prediction for the last local row."""
        self.trace("VALIDATE", "PASS", {"rows": len(bars)})
        statistics = drift.data_statistics(bars)
        over = drift.exceeded(statistics, None)
        self.trace("DRIFT_CHECK", "EXCEEDED" if over else "NOT_DETECTED",
                   {"statistics": statistics, "thresholds": drift.THRESHOLDS, "exceeded": over})
        pipeline, manifest = self._serving()
        if manifest is None:
            self.trace("ABSTAIN", "MODEL_UNAVAILABLE", {})
            return
        p = float(model.predict(pipeline, features.build(bars)[-1:])[0])
        self.trace("PREDICT", "OK", {"as_of": bars[-1]["date"], "probability_up": p},
                   model_version=manifest["model_version"])

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                wait = self.cycle()
            except Exception:
                log.exception("agent cycle failed")
                wait = self.s.poll_seconds
            stop.wait(wait)
