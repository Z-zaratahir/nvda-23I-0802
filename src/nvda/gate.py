"""Quality gate. Criteria are constants and are not configurable at run time."""
import io

import joblib
import numpy as np

from nvda import features, model

GATE_WINDOW = 60
BASELINE_TOLERANCE = 0.005
PROBABILITY_BOUNDS = (0.05, 0.95)


def window(bars: list[dict], size: int = GATE_WINDOW) -> np.ndarray:
    """Indices of the newest `size` matured labels."""
    last = len(bars) - 1  # the final bar has no label yet
    first = last - size
    if first < features.MIN_ROWS:
        raise model.InsufficientData("not enough rows for the gate window")
    return np.arange(first, last)


def evaluate(candidate, incumbent, bars: list[dict], incumbent_trained_through: str | None = None):
    """Judge a candidate on matured labels it was not trained on. Returns a record dict."""
    rows = window(bars)
    x, y = features.build(bars)[rows], features.labels(bars)
    base = np.array([features.baseline(y, t) for t in rows])
    p = model.predict(candidate, x)
    buffer = io.BytesIO()
    joblib.dump(candidate, buffer)
    buffer.seek(0)
    low, high = PROBABILITY_BOUNDS
    record = {
        "window_first": bars[rows[0]]["date"],
        "window_last": bars[rows[-1]]["date"],
        "candidate": model.score(y[rows], p, base),
        "incumbent": None,
        "criteria": {"max_brier_over_baseline": BASELINE_TOLERANCE, "bounds": [low, high],
                     "not_worse_than_incumbent": True},
    }
    cand = record["candidate"]
    checks = {
        "near_baseline": cand["brier"] <= cand["baseline_brier"] + BASELINE_TOLERANCE,
        "probabilities_in_bounds": bool(
            np.isfinite(p).all() and p.min() >= low and p.max() <= high
        ),
        "reload_identical": bool(np.array_equal(model.predict(joblib.load(buffer), x), p)),
    }
    if incumbent is not None:
        record["incumbent"] = model.score(y[rows], model.predict(incumbent, x), base)
        checks["not_worse_than_incumbent"] = cand["brier"] <= record["incumbent"]["brier"]
        record["incumbent_saw_window"] = bool(
            incumbent_trained_through and incumbent_trained_through > record["window_first"]
        )
    record["checks"] = checks
    record["passed"] = all(checks.values())
    return record
