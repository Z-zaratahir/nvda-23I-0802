"""The agent against the local mock. Bars are artificial; no network is used."""
import json

import pytest
from conftest import synthetic_bars
from fastapi.testclient import TestClient

from nvda import config, drift, lifecycle, mock
from nvda.agent import Agent
from nvda.client import MarketClient, Reply
from nvda.journal import Journal
from nvda.registry import Registry
from nvda.store import Store

ROLL = "00X-0001"


class Rig:
    def __init__(self, tmp_path, token="fake-token", train=True, warmup=420):
        bars = synthetic_bars(warmup)
        self.server = mock.Session(bars, mock.synthetic_continuation(bars, 6), "s-1",
                                   "fake-token", ROLL)
        self.http = TestClient(mock.create_app(self.server))
        self.settings = config.load({
            "ROLL_NO": ROLL, "DATA_MODE": "replay", "MARKET_API_URL": "http://mock",
            "MARKET_API_TOKEN": token, "SESSION_ID": "s-1", "STATE_DIR": str(tmp_path),
            "EVIDENCE_PATH": str(tmp_path / "evidence"), "MODEL_DIR": str(tmp_path / "models")})
        self.models = Registry(self.settings.model_dir)
        if train:
            assert lifecycle.train_candidate(self.models, bars, {})["outcome"] == "promoted"
        self.tmp = tmp_path
        self.agent = self.new_agent()

    def new_agent(self):
        """A fresh process over the same persistent state."""
        client = MarketClient("http://mock", self.settings.token, http=self.http)
        return Agent(self.settings, Store(self.tmp / "agent.db"),
                     Journal(self.settings.evidence_path, ROLL), self.models, client,
                     background=False)

    def lines(self, name):
        path = self.settings.evidence_path / name
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

    def predictions(self):
        return [v[2] for v in self.server.predictions.values()]


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    return Rig(tmp_path)


def test_one_decision_per_event_with_receipt_and_traces(rig):
    rig.server.release()
    rig.agent.cycle()
    rig.agent.cycle()
    rig.new_agent().cycle()  # restart must not decide again
    [sent] = rig.predictions()
    assert sent["status"] == "PREDICTED" and sent["trained_through"] <= sent["as_of"]
    assert sent["direction"] == ("UP" if sent["probability_up"] > 0.5 else "DOWN")
    [attempt] = rig.lines("predictions.jsonl")
    assert attempt["http_status"] == 201 and attempt["payload"] == sent
    assert "fake-token" not in json.dumps(rig.lines("agent_events.jsonl") + [attempt])
    actions = [e["action"] for e in rig.lines("agent_events.jsonl")]
    for action in ("FETCH", "VALIDATE", "DRIFT_CHECK", "PREDICT", "SUBMIT"):
        assert actions.count(action) == 1
    assert "DRIFT_CHECK" in {v[2]["action"] for v in rig.server.evidence.values()}
    assert rig.lines("agent_receipts.jsonl")[0]["http_status"] == 201


def test_full_replay_settles_labels_and_stops_predicting(rig):
    while rig.server.release():
        rig.agent.cycle()
    events = len(rig.predictions())
    rig.agent.cycle()
    rig.agent.cycle()
    assert events == 5 and len(rig.predictions()) == events and rig.agent.finished
    stored = rig.agent.store.events("s-1")
    assert all(e["state"] == "accepted" and e["outcome"] in (0, 1) for e in stored)


@pytest.mark.parametrize("status", [429, 503])
def test_transient_failure_retries_the_identical_payload_after_restart(rig, status):
    rig.server.release()
    rig.server.failures = [status]
    rig.agent.cycle()
    first = rig.agent.store.events("s-1")[0]
    assert first["state"] == "pending"
    rig.new_agent().cycle()
    attempts = rig.lines("predictions.jsonl")
    assert [a["attempt_no"] for a in attempts] == [1, 2]
    assert attempts[0]["payload"] == attempts[1]["payload"] == rig.predictions()[0]
    assert attempts[0]["receipt"] is None and attempts[1]["http_status"] == 201
    assert rig.agent.store.get("submission_failures") == 1


def test_lost_reply_recovers_the_original_receipt(rig):
    rig.server.release()
    real = rig.agent.client.post
    def lose_reply(path, payload):
        reply = real(path, payload)
        return Reply(None, error="ReadTimeout") if path == "/v1/predictions" else reply
    rig.agent.client.post = lose_reply
    rig.agent.cycle()
    rig.new_agent().cycle()
    assert [a["http_status"] for a in rig.lines("predictions.jsonl")] == [None, 200]
    assert rig.agent.store.events("s-1")[0]["state"] == "accepted"


@pytest.mark.parametrize("status", [409, 422])
def test_permanent_errors_are_not_retried(rig, status):
    rig.server.release()
    rig.server.failures = [status]
    rig.agent.cycle()
    rig.agent.cycle()
    assert len(rig.lines("predictions.jsonl")) == 1
    assert rig.agent.store.events("s-1")[0]["state"] == "rejected"


def test_bad_credentials_are_not_retried(tmp_path, monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    rig = Rig(tmp_path, token="fake-wrong")
    rig.server.release()
    rig.agent.cycle()
    assert rig.predictions() == [] and rig.lines("predictions.jsonl") == []


@pytest.mark.parametrize("damage", [{"close": None}, {"volume": -1}, {"high": 0.01}])
def test_invalid_data_abstains_and_a_repair_replaces_it(rig, damage):
    rig.server.release()
    rig.server.corrupt = damage
    rig.agent.cycle()
    [sent] = rig.predictions()
    assert (sent["status"], sent["reason_code"]) == ("ABSTAINED", "INVALID_DATA")
    assert sent["probability_up"] is None and sent["direction"] is None
    assert rig.agent.store.get("validation_failures") == 1
    assert sent["as_of"] not in [b["date"] for b in rig.agent.store.history("s-1")]
    assert len(list((rig.settings.evidence_path / "snapshots").iterdir())) == 1
    rig.server.release()  # next snapshot carries the repaired earlier bar
    rig.agent.cycle()
    assert rig.predictions()[1]["status"] == "PREDICTED"
    assert sent["as_of"] in [b["date"] for b in rig.agent.store.history("s-1")]


def test_duplicate_date_abstains(rig):
    rig.server.release()
    rig.server.corrupt = {"date": rig.server.bars[-2]["date"]}
    rig.agent.cycle()
    assert rig.predictions()[0]["reason_code"] == "INVALID_DATA"


def test_mismatched_snapshot_is_discarded(rig):
    rig.server.release()
    real = rig.agent.client.bars
    def stale(limit):
        reply = real(limit)
        return Reply(200, {**reply.body, "event_id": "evt-9999"}, reply.raw)
    rig.agent.client.bars = stale
    rig.agent.cycle()
    assert rig.predictions() == [] and rig.agent.store.events("s-1") == []


def test_missing_model_and_short_history_abstain(tmp_path, monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    rig = Rig(tmp_path / "a", train=False)
    rig.server.release()
    rig.agent.cycle()
    assert rig.predictions()[0]["reason_code"] == "MODEL_UNAVAILABLE"
    short = Rig(tmp_path / "b", train=False, warmup=5)
    short.server.release()
    short.agent.cycle()
    assert short.predictions()[0]["reason_code"] == "INSUFFICIENT_DATA"


def test_new_alert_retrains_once_and_records_the_gate(rig, monkeypatch):
    monkeypatch.setitem(drift.THRESHOLDS, "volume_shift", -1.0)  # forced alert, test only
    for _ in range(3):
        rig.server.release()
        rig.agent.cycle()
    actions = [e["action"] for e in rig.lines("agent_events.jsonl")]
    assert actions.count("RETRAIN_REQUESTED") == 1 and actions.count("QUALITY_CHECK") == 1
    assert actions.count("PROMOTE") + actions.count("REJECT") == 1
    assert rig.predictions()[1]["drift_detected"] is True


def test_blocked_retraining_is_recorded_and_kept(tmp_path, monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    monkeypatch.setitem(drift.THRESHOLDS, "volume_shift", -1.0)
    rig = Rig(tmp_path, train=False, warmup=280)
    for _ in range(2):
        rig.server.release()
        rig.agent.cycle()
    outcomes = [e["outcome"] for e in rig.lines("agent_events.jsonl") if e["action"] == "TRAIN"]
    assert outcomes == ["BLOCKED_INSUFFICIENT_DATA"]
    assert rig.agent.store.get("retrain_pending")["blocked"] is True


def test_replay_requires_credentials_and_offline_does_not():
    with pytest.raises(config.ConfigError, match="MARKET_API_TOKEN"):
        config.load({"DATA_MODE": "replay", "ROLL_NO": ROLL})
    assert config.load({}).mode == "offline"
    assert "fake-token" not in repr(config.load({"MARKET_API_TOKEN": "fake-token"}))


def test_evidence_waits_for_retry_after_then_delivers(rig):
    rig.server.release()
    rig.agent.deliver_evidence()
    rig.agent.cycle()
    delivered = len(rig.server.evidence)
    rig.server.release()
    rig.server.failures = [429]
    rig.agent.trace("DRIFT_CHECK", "NOT_DETECTED", {}, "evt-0001")
    rig.agent.deliver_evidence()
    rig.agent.deliver_evidence()  # still inside Retry-After: no request
    assert len(rig.server.evidence) == delivered
    rig.agent._evidence_after = 0
    rig.agent.deliver_evidence()
    assert len(rig.server.evidence) == delivered + 1


def test_label_waits_for_the_named_target_date(rig):
    rig.server.release()
    rig.agent.cycle()
    [event] = rig.agent.store.events("s-1")
    target = json.loads(event["payload"])["target_date"]
    rig.server.release()
    rig.server.release()
    history = [b for b in rig.server.bars if b["date"] != target]  # target session missing
    rig.agent.settle(history)
    assert rig.agent.store.events("s-1")[0]["outcome"] is None
    rig.agent.settle(rig.server.bars)
    assert rig.agent.store.events("s-1")[0]["outcome"] in (0, 1)


def test_newer_retrain_request_survives_the_older_run(rig):
    old = {"event_id": "evt-0001"}
    rig.agent.store.set("retrain_pending", {"event_id": "evt-0002"})
    rig.agent._close_request(old, None)
    assert rig.agent.store.get("retrain_pending") == {"event_id": "evt-0002"}


def test_late_transient_failure_still_recovers_the_receipt(rig):
    rig.server.release()
    real = rig.agent.client.post
    def lose_reply(path, payload):
        reply = real(path, payload)
        return Reply(None, error="ReadTimeout") if path == "/v1/predictions" else reply
    rig.agent.client.post = lose_reply
    rig.agent.cycle()
    rig.agent.store.update_event("s-1", "evt-0001", deadline="2000-01-01T00:00:00Z")
    rig.server.release()  # the server has moved on
    rig.new_agent().cycle()
    assert rig.agent.store.event("s-1", "evt-0001")["state"] == "accepted"


def test_unreadable_bars_near_the_deadline_become_an_abstention(rig):
    rig.server.window = 5
    rig.server.release()
    rig.agent.client.bars = lambda limit: Reply(200, None, b"<html>", error=None)
    rig.agent.cycle()
    [sent] = rig.predictions()
    assert (sent["reason_code"], sent["data_sha256"]) == ("INVALID_DATA", None)


def test_unreadable_bars_with_time_left_are_polled_again(rig):
    rig.server.release()
    rig.agent.client.bars = lambda limit: Reply(503, None, b"", error="http_503")
    rig.agent.cycle()
    assert rig.predictions() == []


@pytest.mark.parametrize("value", [float("inf"), float("nan"), -1, "soon", 10**400])
def test_odd_server_wait_values_cannot_stop_polling(rig, value):
    real = rig.agent.client.session
    def odd():
        reply = real()
        return Reply(200, {**reply.body, "poll_seconds": value}, reply.raw)
    rig.agent.client.session = odd
    assert 0 < rig.agent.cycle() <= 300


def test_promotion_record_names_trigger_and_previous_model(rig, monkeypatch):
    monkeypatch.setitem(drift.THRESHOLDS, "volume_shift", -1.0)
    for _ in range(3):
        rig.server.release()
        rig.agent.cycle()
    records = {e["action"]: e for e in rig.lines("agent_events.jsonl")}
    assert records["RETRAIN_REQUESTED"]["details"]["trigger_evidence_id"]
    assert records["TRAIN"]["details"]["trigger_evidence_id"]
    decision = records.get("PROMOTE") or records["REJECT"]
    assert len(decision["details"]["previous_sha256"]) == 64


@pytest.mark.parametrize("value", ["inf", "nan", "0"])
def test_unusable_poll_setting_is_refused(value):
    with pytest.raises(config.ConfigError):
        config.load({"POLL_SECONDS": value})


def test_blocked_retraining_resumes_after_restart_when_data_is_enough(tmp_path, monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    monkeypatch.setitem(drift.THRESHOLDS, "volume_shift", -1.0)
    rig = Rig(tmp_path, train=False, warmup=328)  # training needs 333 rows
    for _ in range(2):
        rig.server.release()
        rig.agent.cycle()
    assert rig.agent.store.get("retrain_pending")["blocked"] is True
    restarted = rig.new_agent()
    for _ in range(3):
        rig.server.release()
        restarted.cycle()
    outcomes = [e["outcome"] for e in rig.lines("agent_events.jsonl") if e["action"] == "TRAIN"]
    assert outcomes[0] == "BLOCKED_INSUFFICIENT_DATA" and "COMPLETED" in outcomes
    assert rig.agent.store.get("retrain_pending") is None


def test_crash_after_the_alert_still_leaves_a_retrain_request(rig, monkeypatch):
    monkeypatch.setitem(drift.THRESHOLDS, "volume_shift", -1.0)
    rig.server.release()
    rig.agent.cycle()
    rig.server.release()
    def crash(*args, **kwargs):
        raise RuntimeError("simulated crash")
    monkeypatch.setattr(rig.agent, "_request_retrain", crash)
    with pytest.raises(RuntimeError):
        rig.agent.cycle()
    assert rig.agent.store.get("retrain_pending")["alerts"] == ["volume_shift"]
