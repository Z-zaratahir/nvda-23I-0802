"""The classifier, its training window and scoring metrics."""
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from nvda import features

# frozen recipe
C = 0.01
TRAIN_WINDOW = 500
MIN_TRAIN = 252


def fit(bars: list[dict], end: int, window: int = TRAIN_WINDOW, c: float = C) -> tuple:
    """Fit on labelled rows before `end`.

    Labels of rows < end use closes up to bars[end], which must therefore be visible.
    Returns (pipeline, info); info["trained_through"] is the latest observation used.
    """
    if not 0 < end < len(bars):
        raise ValueError("end must leave the closing bar of the last label inside the data")
    x, y = features.build(bars), features.labels(bars)
    usable = np.flatnonzero(~np.isnan(x[:end]).any(axis=1) & ~np.isnan(y[:end]))[-window:]
    if len(usable) < MIN_TRAIN:
        raise InsufficientData(f"{len(usable)} labelled rows, need {MIN_TRAIN}")
    if len(np.unique(y[usable])) < 2:
        raise InsufficientData("training labels contain one class")
    pipeline = make_pipeline(StandardScaler(), LogisticRegression(C=c, max_iter=2000))
    pipeline.fit(x[usable], y[usable])
    info = {
        "train_rows": int(len(usable)),
        "train_first": bars[usable[0]]["date"],
        "trained_through": bars[usable[-1] + 1]["date"],
        "params": {"C": c, "window": window, "features": list(features.NAMES)},
    }
    return pipeline, info


class InsufficientData(ValueError):
    pass


def predict(pipeline, x: np.ndarray) -> np.ndarray:
    return pipeline.predict_proba(x)[:, 1]


def score(y: np.ndarray, p: np.ndarray, base: np.ndarray) -> dict:
    y, p, base = (np.asarray(a, dtype=float) for a in (y, p, base))
    up = p > 0.5
    brier, base_brier = float(np.mean((p - y) ** 2)), float(np.mean((base - y) ** 2))
    both = (y == 1).any() and (y == 0).any()
    return {
        "n": int(len(y)),
        "brier": brier,
        "baseline_brier": base_brier,
        "skill": 1 - brier / base_brier if base_brier > 0 else None,
        "accuracy": float(np.mean(up == (y == 1))),
        "balanced_accuracy": float((up[y == 1].mean() + (~up)[y == 0].mean()) / 2)
        if both
        else None,
    }
