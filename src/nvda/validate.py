"""Command line check of a bar CSV: python -m nvda.validate data/nvda.csv"""
import hashlib
import json
import sys
from pathlib import Path

from nvda.data import read_csv, validate_bars


def main() -> int:
    path = Path(sys.argv[1])
    report = validate_bars(read_csv(path))
    summary = {
        "file_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "valid_rows": len(report.valid),
        "issues": len(report.issues),
        "first_date": report.valid[0]["date"] if report.valid else None,
        "last_date": report.valid[-1]["date"] if report.valid else None,
    }
    print(json.dumps(summary))
    return 0 if report.ok and report.valid else 1


if __name__ == "__main__":
    sys.exit(main())
