"""Drift statistics. Constants are frozen; see DECISIONS.md for how they were chosen.

Data drift compares the last WINDOW sessions with the REFERENCE sessions before them.
Performance drift is a calibration-in-the-large z score on matured predictions.
"""
import numpy as np

WINDOW = 20
REFERENCE = 252
THRESHOLDS = {"volatility_log_ratio": 1.057, "return_mean_z": 2.445, "volume_shift": 2.654}
PERFORMANCE_WINDOW = 40
PERFORMANCE_Z = 2.5
PERSISTENCE = 2  # consecutive events above threshold before an alert is actionable
COOLDOWN = 20  # events before an unchanged condition may alert again


def data_statistics(bars: list[dict]) -> dict | None:
    if len(bars) < WINDOW + REFERENCE + 1:
        return None
    tail = bars[-(WINDOW + REFERENCE + 1):]
    r = np.diff(np.log([b["close"] for b in tail]))
    v = np.log(np.maximum([b["volume"] for b in tail[1:]], 1.0))
    old_r, new_r, old_v, new_v = r[:-WINDOW], r[-WINDOW:], v[:-WINDOW], v[-WINDOW:]
    sd = max(float(old_r.std()), 1e-9)
    mad = max(float(np.median(np.abs(old_v - np.median(old_v))) * 1.4826), 1e-9)
    return {
        "volatility_log_ratio": float(abs(np.log(max(float(new_r.std()), 1e-9) / sd))),
        "return_mean_z": float(abs(new_r.mean() - old_r.mean()) / (sd / np.sqrt(WINDOW))),
        "volume_shift": float(abs(np.median(new_v) - np.median(old_v)) / mad),
    }


def performance_z(outcomes: list[int], probabilities: list[float]) -> float | None:
    if len(outcomes) < PERFORMANCE_WINDOW:
        return None
    y = np.array(outcomes[-PERFORMANCE_WINDOW:], dtype=float)
    p = np.clip(probabilities[-PERFORMANCE_WINDOW:], 0.01, 0.99)
    return float((y - p).sum() / np.sqrt((p * (1 - p)).sum()))


def exceeded(statistics: dict | None, z: float | None) -> list[str]:
    names = [k for k, v in (statistics or {}).items() if v > THRESHOLDS[k]]
    if z is not None and abs(z) > PERFORMANCE_Z:
        names.append("calibration_z")
    return names


def update(state: dict | None, over: list[str]) -> tuple[dict, list[str]]:
    """Advance alert state by one event. Returns (state, newly actionable names)."""
    state = dict(state or {})
    new = []
    for name in (*THRESHOLDS, "calibration_z"):
        entry = dict(state.get(name, {"run": 0, "active": False, "age": 0}))
        entry["run"] = entry["run"] + 1 if name in over else 0
        if entry["active"]:
            entry["age"] += 1
            if entry["run"] == 0 or entry["age"] >= COOLDOWN:
                entry.update(active=False, age=0)
        if not entry["active"] and entry["run"] >= PERSISTENCE:
            entry.update(active=True, age=0)
            new.append(name)
        state[name] = entry
    return state, new


def detected(state: dict) -> bool:
    return any(entry["active"] for entry in state.values())
