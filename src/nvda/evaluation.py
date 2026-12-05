"""Walk-forward evaluation: python -m nvda.evaluation {development|holdout} out.json

The final HOLDOUT rows are excluded from development and scored once, after the design is frozen.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from nvda import features, model
from nvda.data import canonical_sha256, load_dataset

HOLDOUT = 252
STEP = 21
DEV_START = 500


def walk_forward(bars: list[dict], start: int, stop: int) -> tuple:
    """Refit every STEP sessions on the past only; returns (rows, probabilities, baselines)."""
    x, y = features.build(bars), features.labels(bars)
    rows, p, base = [], [], []
    for first in range(start, stop, STEP):
        pipeline, _ = model.fit(bars, end=first)
        block = np.arange(first, min(first + STEP, stop))
        rows += list(block)
        p += list(model.predict(pipeline, x[block]))
        base += [features.baseline(y, t) for t in block]
    return np.array(rows), np.array(p), np.array(base)


def main() -> int:
    mode, out = sys.argv[1], Path(sys.argv[2])
    if mode == "holdout" and out.exists():
        raise SystemExit("holdout result already recorded; it is scored once")
    bars = load_dataset(Path("data/nvda.csv"))
    split = len(bars) - HOLDOUT
    if mode == "development":
        bars = bars[:split]
        start, stop = DEV_START, len(bars) - 1
    elif mode == "holdout":
        start, stop = split, len(bars) - 1
    else:
        raise SystemExit("mode must be development or holdout")
    y = features.labels(bars)
    rows, p, base = walk_forward(bars, start, stop)
    yy = y[rows]
    gain = (base - yy) ** 2 - (p - yy) ** 2
    rng = np.random.default_rng(7)
    n, block = len(gain), 10
    means = []
    for _ in range(2000):
        starts = rng.integers(0, n, n // block + 1)[:, None]
        means.append(gain[((starts + np.arange(block)) % n).ravel()[:n]].mean())
    report = {
        "mode": mode,
        "run_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_sha256": canonical_sha256(bars),
        "first_scored": bars[rows[0]]["date"],
        "last_scored": bars[rows[-1]]["date"],
        "recipe": {"C": model.C, "window": model.TRAIN_WINDOW, "refit_every": STEP},
        **model.score(yy, p, base),
        "coverage": float(len(rows) / (stop - start)),
        "baseline_minus_model_brier_ci95": [float(np.quantile(means, q)) for q in (0.025, 0.975)],
        "probability_range": [float(p.min()), float(p.max())],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
