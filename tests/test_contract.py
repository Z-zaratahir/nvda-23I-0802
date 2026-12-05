"""Evidence delivery, authentication failure and training on visible data."""
import json
import sys

import pytest
from test_agent import Rig

from nvda import train


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    return Rig(tmp_path)


def test_evidence_is_delivered_after_the_session_finishes(rig, monkeypatch):
    monkeypatch.setattr(rig.agent, "deliver_evidence", lambda: None)  # hold the outbox back
    events = 0
    while rig.server.release():
        rig.agent.cycle()
        events += 1
    rig.agent.cycle()
    assert rig.agent.finished and not rig.server.evidence
    queued = len(rig.agent.store.pending_evidence("s-1", 1000))
    assert queued > 0
    restarted = rig.new_agent()
    for _ in range(queued):
        restarted.cycle()
    assert not restarted.store.pending_evidence("s-1", 1000)
    sent = [v[2] for v in rig.server.evidence.values()]
    assert len(sent) == queued
    ids = [e["evidence_id"] for e in sent]
    assert len(set(ids)) == len(ids) and max(map(len, ids)) <= 128
    assert max(len(json.dumps(e).encode()) for e in sent) <= 64 * 1024
    assert sum(e["action"] == "DRIFT_CHECK" for e in sent) == len(rig.predictions()) > 0


def test_predictions_are_not_delayed_by_failing_evidence(rig, monkeypatch):
    def broken():
        raise AssertionError("evidence must come after the submission")

    monkeypatch.setattr(rig.agent, "deliver_evidence", broken)
    rig.server.release()
    with pytest.raises(AssertionError):
        rig.agent.cycle()
    assert len(rig.predictions()) == 1


def test_forbidden_submission_is_not_retried(rig):
    rig.server.release()
    rig.server.failures = [403]
    rig.agent.cycle()
    rig.agent.cycle()
    [attempt] = rig.lines("predictions.jsonl")  # one attempt, then no blind retry
    assert attempt["http_status"] == 403


def test_make_train_in_replay_uses_only_visible_history(rig, monkeypatch, capsys):
    rig.server.release()
    rig.agent.cycle()
    visible = rig.agent.store.history("s-1")
    for key, value in {"DATA_MODE": "replay", "SESSION_ID": "s-1", "STATE_DIR": str(rig.tmp),
                       "MODEL_DIR": str(rig.settings.model_dir),
                       "DATASET_PATH": "/does/not/exist"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sys, "argv", ["train"])
    assert train.main() == 0
    result = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert result["outcome"] in ("promoted", "rejected")
    manifest = rig.models.manifest(result["model_version"])
    assert manifest["data_last_date"] == visible[-1]["date"]
