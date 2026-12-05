"""Second detector attempt, requested by the user. Development rows only; synthetic series.

Declared before running:
  Variants: window 10/20/30; volatility from standard deviation or mean absolute return; volume
  shift of the median or the mean; persistence 2/3/5 events.
  Calibration (seed 301): equal per-statistic quantile for an 8% no-drift alarm rate in 40 events.
  Selection (seed 302): control <= 10%, then the highest mean detection over the three scenarios.
  Confirmation (seed 303, unused above): adopt only if the winner has a lower control alarm rate
  than the current detector AND mean detection at least as high.
This is a second look at the same development rows, so the figures are somewhat optimistic.
"""
import itertools
import json
import sys
from pathlib import Path

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view as windows

from nvda.data import load_dataset

HOLDOUT, EVENTS, RUNS, BLOCK, REF, LONG = 252, 40, 1000, 20, 252, 30
SCENARIOS = ("control", "volatility_x2", "mean_minus_1pct", "volume_x2")
CURRENT = {"window": 20, "volatility": "std", "volume": "median", "persistence": 2,
           "thresholds": [1.057, 2.445, 2.654]}


def sample(r, v, seed, scenario):
    rng = np.random.default_rng(seed)
    length = REF + LONG + EVENTS
    starts = rng.integers(0, len(r), (RUNS, length // BLOCK + 1))
    index = ((starts[..., None] + np.arange(BLOCK)) % len(r)).reshape(RUNS, -1)[:, :length]
    a, b = r[index], v[index]
    if scenario == "volatility_x2":
        a[:, -EVENTS:] *= 2
    elif scenario == "mean_minus_1pct":
        a[:, -EVENTS:] -= 0.01
    elif scenario == "volume_x2":
        b[:, -EVENTS:] += np.log(2)
    return a, b


def statistics(a, b, w, volatility, volume):
    """Shape (runs, EVENTS, 3): the window ending at each event against the 252 before it."""
    span = w + REF
    ra = windows(a, span, axis=1)[:, -EVENTS:]
    vo = windows(b, span, axis=1)[:, -EVENTS:]
    old_r, new_r, old_v, new_v = ra[..., :REF], ra[..., REF:], vo[..., :REF], vo[..., REF:]
    sd = old_r.std(axis=-1)
    if volatility == "std":
        vol = np.abs(np.log(new_r.std(axis=-1) / sd))
    else:
        vol = np.abs(np.log(np.abs(new_r).mean(axis=-1) / np.abs(old_r).mean(axis=-1)))
    mean = np.abs(new_r.mean(axis=-1) - old_r.mean(axis=-1)) / (sd / np.sqrt(w))
    centre = np.median(old_v, axis=-1)
    mad = np.median(np.abs(old_v - centre[..., None]), axis=-1) * 1.4826
    if volume == "median":
        shift = np.abs(np.median(new_v, axis=-1) - centre) / mad
    else:
        shift = np.abs(new_v.mean(axis=-1) - old_v.mean(axis=-1)) / old_v.std(axis=-1)
    return np.stack([vol, mean, shift], axis=-1)


def persisted(s, k):
    """Largest value of each statistic that was held for k consecutive events, per run."""
    return windows(s, k, axis=1).min(axis=-1).max(axis=1)


def alarm_rate(s, thresholds, k):
    return float((persisted(s, k) > thresholds).any(axis=1).mean())


def calibrate(s, k, target=0.08):
    held = persisted(s, k)
    low, high = 0.5, 1.0
    for _ in range(30):
        q = (low + high) / 2
        if (held > np.quantile(held, q, axis=0)).any(axis=1).mean() > target:
            low = q
        else:
            high = q
    return np.quantile(held, high, axis=0)


def main() -> None:
    bars = load_dataset(Path("data/nvda.csv"))[:-HOLDOUT]
    r = np.diff(np.log([x["close"] for x in bars]))
    v = np.log([x["volume"] for x in bars][1:])
    data = {(seed, sc): sample(r, v, seed, sc)
            for seed, sc in itertools.product((301, 302, 303), SCENARIOS)}
    cache = {}

    def stats(seed, sc, c):
        key = (seed, sc, c["window"], c["volatility"], c["volume"])
        if key not in cache:
            cache[key] = statistics(*data[seed, sc], *key[2:])
        return cache[key]

    def score(c, seed):
        rates = {sc if sc == "control" else "synthetic_" + sc:
                 alarm_rate(stats(seed, sc, c), c["thresholds"], c["persistence"])
                 for sc in SCENARIOS}
        rates["mean_detection"] = float(np.mean([x for n, x in rates.items() if n != "control"]))
        return rates

    candidates = []
    for w, volatility, volume, k in itertools.product(
            (10, 20, 30), ("std", "meanabs"), ("median", "mean"), (2, 3, 5)):
        c = {"window": w, "volatility": volatility, "volume": volume, "persistence": k}
        c["thresholds"] = calibrate(stats(301, "control", c), k).round(3).tolist()
        c["selection"] = score(c, 302)
        candidates.append(c)
    eligible = [c for c in candidates if c["selection"]["control"] <= 0.10]
    winner = max(eligible, key=lambda c: c["selection"]["mean_detection"])
    now, new = score(CURRENT, 303), score(winner, 303)
    adopt = new["control"] < now["control"] and new["mean_detection"] >= now["mean_detection"]
    report = {"development_rows": len(bars), "runs_per_cell": RUNS, "events": EVENTS,
              "variants": len(candidates), "eligible": len(eligible),
              "current": {**CURRENT, "confirmation": now},
              "winner": {**winner, "confirmation": new}, "adopt": adopt}
    out = Path(sys.argv[1])
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
