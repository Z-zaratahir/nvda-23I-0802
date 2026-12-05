"""Scale-free features, labels and the baseline. Row t uses bars up to and including t only."""
import numpy as np

NAMES = ("ret1", "ret5", "ret20", "vol20", "volratio", "range", "clpos", "gap", "relvol", "ma20")
MIN_ROWS = 21
BASELINE_WINDOW = 60


def build(bars: list[dict]) -> np.ndarray:
    """One row per bar; rows without MIN_ROWS of history are NaN."""
    o, h, lo, c, v = (
        np.array([b[k] for b in bars], dtype=float)
        for k in ("open", "high", "low", "close", "volume")
    )
    n = len(bars)
    out = np.full((n, len(NAMES)), np.nan)
    if n < MIN_ROWS:
        return out
    logc, logv = np.log(c), np.log(np.maximum(v, 1.0))
    r = np.concatenate([[np.nan], np.diff(logc)])
    for t in range(MIN_ROWS - 1, n):
        last20 = r[t - 19 : t + 1]
        vol20 = last20.std(ddof=1)
        spread = h[t] - lo[t]
        out[t] = (
            r[t],
            logc[t] - logc[t - 5],
            logc[t] - logc[t - 20],
            vol20,
            r[t - 4 : t + 1].std(ddof=1) / vol20 if vol20 > 0 else 1.0,
            spread / c[t],
            (c[t] - lo[t]) / spread if spread > 0 else 0.5,
            np.log(o[t] / c[t - 1]),
            logv[t] - np.median(logv[t - 19 : t + 1]),
            c[t] / c[t - 19 : t + 1].mean() - 1.0,
        )
    return out


def labels(bars: list[dict]) -> np.ndarray:
    """1 if the next valid close is higher, else 0 (ties are 0); NaN for the last row."""
    c = np.array([b["close"] for b in bars], dtype=float)
    y = np.full(len(c), np.nan)
    y[:-1] = (c[1:] > c[:-1]).astype(float)
    return y


def baseline(y: np.ndarray, t: int) -> float:
    """UP fraction of up to 60 transitions already matured at the close of row t."""
    seen = y[max(0, t - BASELINE_WINDOW) : t]
    if len(seen) == 0:
        return 0.5
    return float(np.clip(seen.mean(), 0.05, 0.95))
