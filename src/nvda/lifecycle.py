"""One training attempt: fit before the gate window, judge, then promote or reject."""
import logging

from nvda import gate, model, tracking
from nvda.registry import ModelUnavailable, Registry

log = logging.getLogger("nvda")


def train_candidate(registry: Registry, bars: list[dict], context: dict, *,
                    fit=model.fit) -> dict:
    """Run one attempt. `context` records trigger and data lineage."""
    rows = gate.window(bars)
    pipeline, info = fit(bars, end=int(rows[0]))
    try:
        incumbent, incumbent_manifest = registry.serving()
    except ModelUnavailable:
        incumbent, incumbent_manifest = None, None
    record = gate.evaluate(
        pipeline, incumbent, bars,
        incumbent_manifest and incumbent_manifest["trained_through"],
    )
    manifest = registry.save(pipeline, {**info, **context})
    version = manifest["model_version"]
    if record["passed"]:
        registry.promote(version, record)
    else:
        registry.reject(version, record)
    outcome = "promoted" if record["passed"] else "rejected"
    previous = incumbent_manifest["model_version"] if incumbent_manifest else None
    try:
        run_id = tracking.log_run(
            registry.root / version, registry.manifest(version), record, outcome
        )
    except Exception:  # the decision stands; the missing run is recorded as null
        log.exception("mlflow logging failed for %s", version)
        run_id = None
    registry.annotate(version, mlflow_run_id=run_id)
    return {"outcome": outcome, "model_version": version, "previous_version": previous,
            "previous_sha256": incumbent_manifest and incumbent_manifest["model_sha256"],
            "model_sha256": manifest["model_sha256"], "mlflow_run_id": run_id, "gate": record}
