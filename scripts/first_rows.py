"""Keep the header and the first N data rows of a CSV (used to build the initial snapshot)."""
import argparse
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("source", type=Path)
parser.add_argument("target", type=Path)
parser.add_argument("rows", type=int)
args = parser.parse_args()
lines = args.source.read_bytes().splitlines(keepends=True)
if not 0 < args.rows <= len(lines) - 1:
    parser.error("rows out of range")
args.target.write_bytes(b"".join(lines[: args.rows + 1]))
