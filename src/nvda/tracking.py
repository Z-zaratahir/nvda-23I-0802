"""MLflow logging. Disabled when MLFLOW_TRACKING_URI is not set (unit tests)."""
import os
from pathlib import Path

EXPERIMENT = "nvda-direction"


def log_run(folder: Path, manifest: dict, record: dict, outcome: str) -> str | None:
    if not os.environ.get("MLFLOW_TRACKING_URI"):
        return None
    import mlflow

    if mlflow.get_experiment_by_name(EXPERIMENT) is None:
        location = os.environ.get("MLFLOW_ARTIFACT_ROOT")
        mlflow.create_experiment(EXPERIMENT, artifact_location=location)
    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name=manifest["model_version"]) as run:
        params = {k: v for k, v in manifest["params"].items() if k != "features"}
        mlflow.log_params({**params, "features": ",".join(manifest["params"]["features"]),
                           "train_rows": manifest["train_rows"],
                           "trained_through": manifest["trained_through"]})
        for key in ("data_sha256", "data_rows", "data_version", "trigger"):
            if manifest.get(key) is not None:
                mlflow.set_tag(key, manifest[key])
        mlflow.set_tags({"model_version": manifest["model_version"],
                         "model_sha256": manifest["model_sha256"], "decision": outcome})
        for name, scores in (("gate", record["candidate"]), ("incumbent", record["incumbent"])):
            for key, value in (scores or {}).items():
                if value is not None:
                    mlflow.log_metric(f"{name}_{key}", value)
        mlflow.log_dict(record, "gate.json")
        mlflow.log_artifact(str(folder / "model.joblib"))
        mlflow.log_artifact(str(folder / "manifest.json"))
        return run.info.run_id
