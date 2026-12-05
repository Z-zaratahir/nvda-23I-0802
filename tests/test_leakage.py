import numpy as np

from nvda import features, gate, model


def future_changed(bars, after):
    later = bars[after + 1 :]
    changed = [{**b, "close": b["close"] * 3, "high": b["high"] * 3, "volume": 1} for b in later]
    return bars[: after + 1] + changed


def test_features_ignore_the_future(bars):
    t = 300
    a, b = features.build(bars), features.build(future_changed(bars, t))
    np.testing.assert_array_equal(a[: t + 1], b[: t + 1])


def test_labels_and_baseline_use_matured_outcomes_only(bars):
    t = 300
    y = features.labels(bars)
    changed = features.labels(future_changed(bars, t))
    np.testing.assert_array_equal(y[:t], changed[:t])
    assert np.isnan(y[-1])
    assert features.baseline(y, t) == features.baseline(changed, t)


def test_training_cutoff_covers_label_dates_and_ignores_later_rows(bars):
    end = 400
    pipeline, info = model.fit(bars, end=end)
    assert info["trained_through"] == bars[end]["date"]
    other, _ = model.fit(future_changed(bars, end), end=end)
    x = features.build(bars)[end:end + 5]
    np.testing.assert_array_equal(model.predict(pipeline, x), model.predict(other, x))


def test_gate_window_is_outside_the_candidate_training_data(bars):
    rows = gate.window(bars)
    _, info = model.fit(bars, end=int(rows[0]))
    assert info["trained_through"] <= bars[rows[0]]["date"]
    assert rows[-1] == len(bars) - 2


def test_tie_is_down():
    flat = [{"close": 5.0}, {"close": 5.0}]
    assert features.labels(flat)[0] == 0
