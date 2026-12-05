"""python -m nvda.train [--rows N]: one attempt on the dataset, optionally its first N rows."""
import argparse
import json
import os
import sys
from pathlib import Path

from nvda import connect, lifecycle, model
from nvda.data import canonical_sha256, load_dataset
from nvda.registry import Registry
from nvda.store import Store


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, help="use only the first N rows of the dataset")
    parser.add_argument("--trigger", default="manual")
    args = parser.parse_args()
    state_dir = Path(os.environ.get("STATE_DIR", "state"))
    page = connect.saved(state_dir)  # connected through the live page
    if page or os.environ.get("DATA_MODE") == "replay":  # only data visible so far
        store = Store(state_dir / "agent.db")
        bars = store.history(page["session_id"] if page else os.environ.get("SESSION_ID", ""))
        if not bars:
            raise SystemExit("no visible bars stored yet")
    else:
        bars = load_dataset(Path(os.environ.get("DATASET_PATH", "data/nvda.csv")))
    bars = bars[: args.rows] if args.rows else bars
    context = {"data_sha256": canonical_sha256(bars), "data_rows": len(bars),
               "data_last_date": bars[-1]["date"], "trigger": args.trigger}
    try:
        result = lifecycle.train_candidate(
            Registry(Path(os.environ.get("MODEL_DIR", "state/models"))), bars, context)
    except model.InsufficientData as error:
        print(json.dumps({"outcome": "blocked", "reason": str(error), **context}))
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
