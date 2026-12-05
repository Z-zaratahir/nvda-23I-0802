"""Ingestion, validation and canonical hashing of daily bars.

One rule set serves the development CSV and the bars returned by the market API.
Nothing is repaired or invented: a row either passes every check or is reported with reasons.
"""
import csv
import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

PRICE_FIELDS = ("open", "high", "low", "close")
FIELDS = ("date", *PRICE_FIELDS, "volume")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass(frozen=True)
class Issue:
    index: int  # position in the received sequence
    date: str | None
    reason: str


@dataclass(frozen=True)
class Report:
    valid: list[dict]  # normalized rows that passed, ascending by date
    issues: list[Issue]

    @property
    def ok(self) -> bool:
        return not self.issues


def _is_date(value: object) -> bool:
    if not isinstance(value, str) or not _ISO_DATE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_number(value: object) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # integer too large for a float
        return False


def _row_reasons(bar: object) -> list[str]:
    if not isinstance(bar, dict):
        return ["not_an_object"]
    reasons = [f"missing_{name}" for name in FIELDS if bar.get(name) is None]
    if reasons:
        return reasons
    if not _is_date(bar["date"]):
        reasons.append("bad_date")
    reasons += [f"bad_{n}" for n in PRICE_FIELDS if not (_is_number(bar[n]) and bar[n] > 0)]
    volume = bar["volume"]
    if not (_is_number(volume) and volume >= 0 and volume == int(volume)):
        reasons.append("bad_volume")
    if not any(r.startswith("bad_") and r[4:] in PRICE_FIELDS for r in reasons):
        if bar["high"] < max(bar["open"], bar["close"], bar["low"]):
            reasons.append("high_below_range")
        if bar["low"] > min(bar["open"], bar["close"], bar["high"]):
            reasons.append("low_above_range")
    return reasons


def validate_bars(bars: list) -> Report:
    """Check every row, flag all copies of a repeated date and any out-of-order row."""
    if not isinstance(bars, list):
        return Report([], [Issue(-1, None, "not_a_list")])
    dates = [b.get("date") if isinstance(b, dict) else None for b in bars]
    counts = Counter(d for d in dates if isinstance(d, str))
    valid, issues, latest = [], [], ""
    for index, bar in enumerate(bars):
        reasons = _row_reasons(bar)
        day = dates[index] if isinstance(dates[index], str) else None
        if day and counts[day] > 1:
            reasons.append("duplicate_date")
        if day and _is_date(day):
            if day < latest:
                reasons.append("out_of_order")
            latest = max(latest, day)
        if reasons:
            issues += [Issue(index, day, reason) for reason in reasons]
        else:
            row = {"date": day, "volume": int(bar["volume"])}
            row.update({n: float(bar[n]) for n in PRICE_FIELDS})
            valid.append({name: row[name] for name in FIELDS})
    return Report(sorted(valid, key=lambda r: r["date"]), issues)


def canonical_sha256(bars: list) -> str | None:
    """Hash of the received bars as the interface contract defines it; None if not serializable."""
    try:
        ordered = sorted(bars, key=lambda b: b["date"])
        encoded = json.dumps(
            ordered, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode("utf-8")  # fails on lone surrogates
    except (KeyError, TypeError, ValueError):
        return None
    return hashlib.sha256(encoded).hexdigest()


def _parse(text: str | None, kind: type) -> object:
    """CSV cell to number; unparseable text is kept so validation reports it."""
    if text is None or text.strip() == "":
        return None
    try:
        return kind(text)
    except ValueError:
        return text


def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != FIELDS:
            raise ValueError(f"expected columns {','.join(FIELDS)}, got {reader.fieldnames}")
        return [
            {
                "date": row["date"],
                **{n: _parse(row[n], float) for n in PRICE_FIELDS},
                "volume": _parse(row["volume"], float),
            }
            for row in reader
        ]


def load_dataset(path: Path) -> list[dict]:
    """Load the development CSV; any invalid row is an error."""
    report = validate_bars(read_csv(path))
    if not report.ok:
        first = report.issues[0]
        raise ValueError(
            f"{len(report.issues)} validation issues; first: row {first.index} {first.reason}"
        )
    return report.valid
