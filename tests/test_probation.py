import numpy as np
import pytest
from test_agent import Rig
from test_promotion import Constant

from nvda import features, mock


def trial(rig, p_new, p_old):
    """Two stored models and 20 matured events on artificial bars."""
    history = rig.server.bars
    rig.agent.store.merge_history("s-1", history, history[0]["date"], history[-1]["date"])
    versions = []
    for p in (p_old, p_new):
        manifest = rig.models.save(Constant(p), {"trained_through": history[0]["date"]})
        rig.models.promote(manifest["model_version"], {"passed": True})
        versions.append(manifest["model_version"])
    y = features.labels(history)
    for n, i in enumerate(range(len(history) - 21, len(history) - 1)):
        rig.agent.store.add_event("s-1", f"evt-{n:04d}", history[i]["date"], None, "PREDICTED",
                                  p_new, "{}", 0.5)
        rig.agent.store.update_event("s-1", f"evt-{n:04d}", outcome=int(y[i]))
    rig.agent.store.set("probation", {"version": versions[1], "previous": versions[0],
                                      "after": history[0]["date"], "event_id": "evt-0000"})
    return versions


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    return Rig(tmp_path, train=False)


def test_worse_promoted_model_is_rolled_back(rig):
    old, _ = trial(rig, p_new=0.95, p_old=0.5)
    rig.agent.check_probation()
    assert rig.models.serving()[1]["model_version"] == old
    outcomes = [e["outcome"] for e in rig.lines("agent_events.jsonl")]
    assert "ROLLED_BACK" in outcomes and rig.agent.store.get("probation") is None


def test_equal_promoted_model_stays(rig):
    _, new = trial(rig, p_new=0.5, p_old=0.5)
    rig.agent.check_probation()
    assert rig.models.serving()[1]["model_version"] == new


def test_synthetic_drift_changes_only_later_bars():
    base = [{"date": "2020-01-01", "close": 100.0}]
    plain = mock.synthetic_continuation(base, 10)
    shifted = mock.synthetic_continuation(base, 10, drift_after=5)
    assert plain[:5] == shifted[:5]
    assert np.mean([b["volume"] for b in shifted[5:]]) > 4 * np.mean(
        [b["volume"] for b in plain[5:]])


def test_second_promotion_keeps_the_last_proven_model_as_fallback(rig):
    proven, first = trial(rig, p_new=0.5, p_old=0.5)
    history = rig.server.bars
    result = rig.agent._train_on_probation(history, {}, "evt-0100")
    assert result["outcome"] == "promoted"
    state = rig.agent.store.get("probation")
    assert (state["previous"], state["version"]) == (proven, result["model_version"])


def test_promotion_interrupted_before_recording_is_recovered(rig):
    old, new = trial(rig, p_new=0.95, p_old=0.5)
    rig.agent.store.set("probation", {**rig.agent.store.get("probation"), "version": None})
    rig.new_agent().check_probation()  # a restarted process
    assert rig.models.serving()[1]["model_version"] == old


def test_too_few_labels_keeps_the_trial_open(rig):
    trial(rig, p_new=0.95, p_old=0.5)
    state = rig.agent.store.get("probation")
    rig.agent.store.set("probation", {**state, "after": rig.server.bars[-5]["date"]})
    rig.agent.check_probation()
    assert rig.agent.store.get("probation") is not None
