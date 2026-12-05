from datetime import date, timedelta

import numpy as np
import pytest


def synthetic_bars(n=500, seed=1):
    """Artificial random-walk bars for tests; not market data."""
    rng = np.random.default_rng(seed)
    close, day, bars = 100.0, date(2020, 1, 1), []
    for _ in range(n):
        while day.weekday() > 4:
            day += timedelta(days=1)
        opening = close * float(np.exp(rng.normal(0, 0.005)))
        close = opening * float(np.exp(rng.normal(0, 0.02)))
        bars.append({"date": day.isoformat(), "open": opening,
                     "high": max(opening, close) * 1.01, "low": min(opening, close) * 0.99,
                     "close": close, "volume": int(rng.integers(1_000_000, 2_000_000))})
        day += timedelta(days=1)
    return bars


@pytest.fixture
def bars():
    return synthetic_bars()
