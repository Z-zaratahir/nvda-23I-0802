"""SYNTHETIC FAULT demonstration: a sabotaged candidate goes through the real gate.

The candidate is a normally fitted model whose coefficients are multiplied by -25.
"""
import json
import os
import sys
from pathlib import Path

from nvda import lifecycle, model
from nvda.data import canonical_sha256, load_dataset
from nvda.registry import Registry


def sabotaged(bars, end):
    pipeline, info = model.fit(bars, end=end)
    pipeline[-1].coef_ *= -25
    return pipeline, {**info, "synthetic_fault": "coefficients multiplied by -25"}


def main() -> int:
    if os.environ.get("DATA_MODE") == "replay":
        raise SystemExit("not allowed in replay mode")
    bars = load_dataset(Path(os.environ.get("DATASET_PATH", "data/nvda.csv")))
    registry = Registry(Path(os.environ.get("MODEL_DIR", "state/models")))
    before = registry.pointer()
    context = {"data_sha256": canonical_sha256(bars), "data_rows": len(bars),
               "trigger": "synthetic-fault-demo"}
    result = lifecycle.train_candidate(registry, bars, context, fit=sabotaged)
    result["serving_unchanged"] = registry.pointer() == before
    result["serving_version"] = registry.pointer()["version"]
    print(json.dumps(result))
    return 0 if result["outcome"] == "rejected" and result["serving_unchanged"] else 1


if __name__ == "__main__":
    sys.exit(main())
