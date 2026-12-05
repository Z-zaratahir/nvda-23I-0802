import shutil

import numpy as np
import pytest

from nvda import features, gate, lifecycle, model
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


def two_promoted(registry, bars):
    return [lifecycle.train_candidate(registry, bars, {}, fit=constant_fit(0.5))["model_version"]
            for _ in range(2)]


@pytest.mark.parametrize("damage", ["manifest", "folder", "not_an_object"])
def test_fallback_when_serving_manifest_or_folder_is_lost(registry, bars, damage):
    first, second = two_promoted(registry, bars)
    if damage == "not_an_object":
        (registry.root / second / "manifest.json").write_text("[]")
    elif damage == "manifest":
        (registry.root / second / "manifest.json").write_text("{broken")
    else:
        shutil.rmtree(registry.root / second)
    assert registry.serving()[1]["model_version"] == first


@pytest.mark.parametrize("content", ["", "{broken", "[]", "{}"])
def test_damaged_pointer_is_rebuilt(registry, bars, content):
    _, second = two_promoted(registry, bars)
    (registry.root / "current.json").write_text(content)
    assert registry.serving()[1]["model_version"] == second


def test_damaged_pointer_without_any_model_means_unavailable(registry):
    (registry.root / "current.json").write_text("")
    with pytest.raises(ModelUnavailable):
        registry.serving()


def test_worse_than_incumbent_alone_is_rejected(registry, bars):
    y = features.labels(bars)[gate.window(bars)]
    better = 0.55 if y.mean() > 0.5 else 0.45
    lifecycle.train_candidate(registry, bars, {}, fit=constant_fit(better))
    result = lifecycle.train_candidate(registry, bars, {}, fit=constant_fit(0.5))
    checks = result["gate"]["checks"]
    assert not checks["not_worse_than_incumbent"] and result["outcome"] == "rejected"
