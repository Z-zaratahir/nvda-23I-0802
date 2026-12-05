"""Export MLflow runs and the serving model manifest into evidence/."""
import json
import os
from pathlib import Path

import mlflow

from nvda.registry import Registry
from nvda.tracking import EXPERIMENT


def main() -> None:
    registry = Registry(Path(os.environ["MODEL_DIR"]))
    client = mlflow.MlflowClient()
    experiment = client.get_experiment_by_name(EXPERIMENT)
    runs = [
        {"run_id": r.info.run_id, "run_name": r.info.run_name, "status": r.info.status,
         "params": r.data.params, "metrics": r.data.metrics,
         "tags": {k: v for k, v in r.data.tags.items() if not k.startswith("mlflow.")},
         "artifacts": [a.path for a in client.list_artifacts(r.info.run_id)]}
        for r in client.search_runs([experiment.experiment_id], order_by=["start_time ASC"])
    ]
    Path("evidence/mlflow").mkdir(parents=True, exist_ok=True)
    Path("evidence/mlflow/runs.json").write_text(json.dumps(runs, indent=2) + "\n")
    current = registry.pointer()["version"]
    manifest = registry.manifest(current)
    run = next(r for r in runs if r["run_name"] == current)
    versions = json.loads(Path("evidence/data/versions.json").read_text())["versions"]
    summary = {
        "model_version": current,
        "model_path": f"{current}/model.joblib (under MODEL_DIR)",
        "model_sha256": manifest["model_sha256"],
        "trained_through": manifest["trained_through"],
        "data_sha256": manifest["data_sha256"],
        "dvc_revision": next(v["tag"] for v in versions if v["rows"] == manifest["data_rows"]),
        "mlflow_run_id": run["run_id"],
        "validation_metrics": manifest["gate"]["candidate"],
        "status": manifest["status"],
    }
    Path("evidence/model_manifest.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
