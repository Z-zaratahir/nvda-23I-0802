"""One declared attempt to improve the data drift detector. Development rows only.

Declared before running:
  A  current detector: frozen thresholds, volume compared with the 252-session reference.
  B  volume compared with the 60 sessions before the window; thresholds calibrated on a no-drift
     block bootstrap so that each statistic alarms in about 3.3% of 40-event runs.
Targets (D015): control <= 10%; volatility x2 and mean -1%/day >= 70%; volume x2 >= 60%.
Calibration and evaluation use different random seeds. Synthetic series are labelled synthetic.
"""
import json
import sys
from pathlib import Path

import numpy as np

from nvda import drift
from nvda.data import load_dataset

HOLDOUT, EVENTS, RUNS, BLOCK = 252, 40, 600, 20
W, REF = drift.WINDOW, drift.REFERENCE
NAMES = tuple(drift.THRESHOLDS)


def series(r, v, rng, scenario):
    """Block bootstrap of joint (return, log volume) days; drift starts at the first event."""
    length = REF + W + EVENTS + 1
    starts = rng.integers(0, len(r), length // BLOCK + 1)
    index = ((starts[:, None] + np.arange(BLOCK)) % len(r)).ravel()[:length]
    a, b = r[index].copy(), v[index].copy()
    onset = length - EVENTS
    if scenario == "volatility_x2":
        a[onset:] *= 2
    elif scenario == "mean_minus_1pct":
        a[onset:] -= 0.01
    elif scenario == "volume_x2":
        b[onset:] += np.log(2)
    return a, b


def statistics(a, b, volume_reference):
    out = np.empty((EVENTS, 3))
    for k in range(EVENTS):
        t = len(a) - EVENTS + k + 1
        new_r, old_r = a[t - W : t], a[t - W - REF : t - W]
        new_v, old_v = b[t - W : t], b[t - W - volume_reference : t - W]
        sd = old_r.std()
        mad = np.median(np.abs(old_v - np.median(old_v))) * 1.4826
        out[k] = (
            abs(np.log(new_r.std() / sd)),
            abs(new_r.mean() - old_r.mean()) / (sd / np.sqrt(W)),
            abs(np.median(new_v) - np.median(old_v)) / max(mad, 1e-9),
        )
    return out


def sample(r, v, seed, scenario, volume_reference):
    rng = np.random.default_rng(seed)
    return [statistics(*series(r, v, rng, scenario), volume_reference) for _ in range(RUNS)]


def evaluate(runs, thresholds):
    delays = []
    for s in runs:
        over = (s > thresholds).any(axis=1)
        hits = np.flatnonzero(over[1:] & over[:-1])  # two consecutive events
        if len(hits):
            delays.append(int(hits[0]) + 2)
    return {"alarm_rate": len(delays) / len(runs),
            "median_delay_events": float(np.median(delays)) if delays else None}


def main() -> None:
    bars = load_dataset(Path("data/nvda.csv"))[:-HOLDOUT]
    r = np.diff(np.log([x["close"] for x in bars]))
    v = np.log([x["volume"] for x in bars][1:])
    frozen = np.array([drift.THRESHOLDS[n] for n in NAMES])
    null = sample(r, v, 101, "control", 60)
    persisted = np.array([np.minimum(s[1:], s[:-1]).max(axis=0) for s in null])
    calibrated = np.quantile(persisted, 1 - 0.033, axis=0)
    report = {"development_rows": len(bars), "runs_per_cell": RUNS, "events": EVENTS,
              "targets": {"control_max": 0.10, "volatility_x2_min": 0.70,
                          "mean_minus_1pct_min": 0.70, "volume_x2_min": 0.60}}
    for name, thresholds, reference in (("A_current", frozen, REF),
                                        ("B_candidate", calibrated, 60)):
        report[name] = {"thresholds": dict(zip(NAMES, thresholds.round(3).tolist(), strict=True)),
                        "volume_reference": reference}
        for scenario in ("control", "volatility_x2", "mean_minus_1pct", "volume_x2"):
            label = scenario if scenario == "control" else "synthetic_" + scenario
            report[name][label] = evaluate(sample(r, v, 202, scenario, reference), thresholds)
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
