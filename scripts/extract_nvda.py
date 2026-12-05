"""Rebuild data/nvda.csv from the multi-stock CSV: Name == NVDA rows, Name column dropped.

The source is opened read-only. Values are copied as text, so nothing is re-formatted or adjusted.
"""
import argparse
import hashlib
import sys
from pathlib import Path

HEADER = "date,open,high,low,close,volume,Name"


def extract(source: Path, symbol: str = "NVDA") -> bytes:
    lines = source.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != HEADER:
        raise ValueError(f"unexpected header: {lines[:1]}")
    rows = [line.rsplit(",", 1) for line in lines[1:]]
    kept = [values for values, name in rows if name == symbol]
    if not kept:
        raise ValueError(f"no rows for {symbol}")
    return ("\n".join([HEADER.rsplit(",", 1)[0], *kept]) + "\n").encode("utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--check", action="store_true", help="compare with target, write nothing")
    args = parser.parse_args()
    data = extract(args.source)
    digest = hashlib.sha256(data).hexdigest()
    rows = data.count(b"\n") - 1
    if args.check:
        same = args.target.read_bytes() == data
        print(f"rows={rows} sha256={digest} matches_target={same}")
        return 0 if same else 1
    if args.target.resolve() == args.source.resolve():
        raise ValueError("refusing to overwrite the source")
    args.target.write_bytes(data)
    print(f"rows={rows} sha256={digest} written={args.target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
