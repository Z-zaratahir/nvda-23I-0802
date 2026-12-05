import math

import pytest

from nvda.data import canonical_sha256, load_dataset, read_csv, validate_bars


def bar(day="2025-03-06", **changes):
    row = {"date": day, "open": 120.0, "high": 124.0, "low": 119.0, "close": 123.0, "volume": 10}
    return {**row, **changes}


def reasons(bars):
    return {issue.reason for issue in validate_bars(bars).issues}


def test_good_rows_pass_including_zero_volume():
    report = validate_bars([bar("2025-03-06", volume=0), bar("2025-03-07")])
    assert report.ok and [r["date"] for r in report.valid] == ["2025-03-06", "2025-03-07"]


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"close": None}, "missing_close"),
        ({"close": math.nan}, "bad_close"),
        ({"open": math.inf}, "bad_open"),
        ({"low": -1.0}, "bad_low"),
        ({"high": "124"}, "bad_high"),
        ({"volume": -5}, "bad_volume"),
        ({"volume": 1.5}, "bad_volume"),
        ({"volume": True}, "bad_volume"),
        ({"high": 122.0}, "high_below_range"),
        ({"low": 121.0}, "low_above_range"),
        ({"date": "2025-02-30"}, "bad_date"),
        ({"date": "20250306"}, "bad_date"),
    ],
)
def test_each_rule_rejects(changes, reason):
    assert reason in reasons([bar(**changes)])


def test_every_copy_of_a_duplicate_date_is_rejected():
    report = validate_bars([bar(), bar(close=122.0)])
    assert not report.valid and reasons([bar(), bar()]) == {"duplicate_date"}


def test_out_of_order_row_is_reported():
    assert "out_of_order" in reasons([bar("2025-03-07"), bar("2025-03-06")])


def test_non_object_row():
    assert reasons([None]) == {"not_an_object"}


def test_hash_ignores_row_and_key_order_but_not_values():
    a, b = bar("2025-03-06"), bar("2025-03-07")
    reordered = [dict(reversed(list(b.items()))), a]
    assert canonical_sha256([a, b]) == canonical_sha256(reordered)
    assert canonical_sha256([a, b]) != canonical_sha256([a, bar("2025-03-07", close=122.0)])


def test_hash_is_none_when_not_serializable():
    assert canonical_sha256([bar(close=math.nan)]) is None


def test_csv_loader_rejects_bad_cells_and_columns(tmp_path):
    good = "date,open,high,low,close,volume\n2025-03-06,120,124,119,123,10\n"
    path = tmp_path / "a.csv"
    path.write_text(good)
    assert load_dataset(path)[0]["volume"] == 10
    path.write_text(good + "2025-03-07,abc,124,119,,10\n")
    assert reasons(read_csv(path)) == {"missing_close"}
    with pytest.raises(ValueError):
        load_dataset(path)
    path.write_text("date,open\n")
    with pytest.raises(ValueError):
        read_csv(path)


@pytest.mark.parametrize(("field", "reason"), [("close", "bad_close"), ("volume", "bad_volume")])
def test_integer_too_large_for_float_is_reported(field, reason):
    assert reason in reasons([bar(**{field: 10**400})])


def test_lone_surrogate_gives_no_hash_instead_of_raising():
    assert canonical_sha256([bar(note=chr(0xD800))]) is None


@pytest.mark.parametrize("payload", [None, 5, "bars", {}])
def test_payload_that_is_not_a_list_is_reported(payload):
    assert reasons(payload) == {"not_a_list"}
