import numpy as np
import pytest

from nvda import gate, lifecycle, model
from nvda.registry import ModelUnavailable, Registry


class Constant:
    """Picklable stand-in with a fixed probability."""

    def __init__(self, p):
        self.p = p

    def predict_proba(self, x):
        return np.tile([1 - self.p, self.p], (len(x), 1))


def constant_fit(p):
    def fit(bars, end):
        return Constant(p), {"trained_through": bars[end]["date"], "train_rows": end,
                             "params": {"features": []}}
    return fit


@pytest.fixture
def registry(tmp_path, monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    return Registry(tmp_path)


def test_good_candidate_is_promoted_and_serves(registry, bars):
    result = lifecycle.train_candidate(registry, bars, {}, fit=constant_fit(0.5))
    assert result["outcome"] == "promoted"
    assert registry.serving()[1]["model_version"] == result["model_version"]


def test_bad_candidate_is_rejected_and_incumbent_keeps_serving(registry, bars):
    first = lifecycle.train_candidate(registry, bars, {}, fit=constant_fit(0.5))
    second = lifecycle.train_candidate(registry, bars, {}, fit=constant_fit(0.9))
    assert second["outcome"] == "rejected" and not second["gate"]["checks"]["near_baseline"]
    assert registry.serving()[1]["model_version"] == first["model_version"]
    with pytest.raises(ValueError):
        registry.promote(second["model_version"], second["gate"])


def test_out_of_bounds_probability_fails(bars):
    assert not gate.evaluate(Constant(0.99), None, bars)["checks"]["probabilities_in_bounds"]


def test_rollback_and_fallback_when_the_serving_file_is_damaged(registry, bars):
    first = lifecycle.train_candidate(registry, bars, {}, fit=constant_fit(0.5))
    second = lifecycle.train_candidate(registry, bars, {}, fit=constant_fit(0.5))
    assert second["outcome"] == "promoted"
    (registry.root / second["model_version"] / "model.joblib").write_bytes(b"damaged")
    assert registry.serving()[1]["model_version"] == first["model_version"]
    with pytest.raises(ModelUnavailable):
        registry.rollback("nothing older")


def test_real_model_reloads_identically(registry, bars):
    result = lifecycle.train_candidate(registry, bars, {})
    assert result["gate"]["checks"]["reload_identical"]


def test_too_little_data_is_reported(registry, bars):
    with pytest.raises(model.InsufficientData):
        lifecycle.train_candidate(registry, bars[:200], {})
