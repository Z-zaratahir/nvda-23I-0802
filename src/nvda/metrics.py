"""Prometheus exposition built from durable state, so counters survive restarts."""
from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client.core import (
    CounterMetricFamily,
    GaugeMetricFamily,
    HistogramMetricFamily,
)

from nvda import drift
from nvda.registry import ModelUnavailable, Registry
from nvda.store import Store

BUCKETS = (0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 90)


class _Collector:
    def __init__(self, store: Store, models: Registry, session_id: str):
        self.store, self.models, self.session_id = store, models, session_id

    def collect(self):
        accepted = self.store.accepted_counts()
        predictions = CounterMetricFamily(
            "nvda_predictions", "Accepted prediction records", labels=["status"])
        for status in ("PREDICTED", "ABSTAINED"):
            predictions.add_metric([status], accepted.get(status, 0))
        yield predictions
        yield CounterMetricFamily("nvda_data_validation_failures", "Invalid rows received",
                                  value=self.store.get("validation_failures", 0))
        state = self.store.get("drift_state", {})
        yield GaugeMetricFamily("nvda_drift_detected", "1 while a drift alert is active",
                                value=int(drift.detected(state)))
        retrains = CounterMetricFamily(
            "nvda_model_retrains", "Retraining attempts by outcome", labels=["outcome"])
        for outcome in ("promoted", "rejected", "failed"):
            retrains.add_metric([outcome], self.store.get(f"retrains_{outcome}", 0))
        yield retrains
        seen = self.store.latencies()
        buckets = [[str(b), sum(s <= b for s in seen)] for b in BUCKETS] + [["+Inf", len(seen)]]
        yield HistogramMetricFamily(
            "nvda_prediction_latency_seconds", "Event processing duration",
            buckets=buckets, sum_value=sum(seen))
        yield CounterMetricFamily("nvda_submission_failures", "Failed submission attempts",
                                  value=self.store.get("submission_failures", 0))
        try:
            _, manifest = self.models.serving()
        except ModelUnavailable:
            manifest = None
        yield GaugeMetricFamily("nvda_model_ready", "1 if a model is serving",
                                value=int(manifest is not None))
        if manifest:
            info = GaugeMetricFamily("nvda_model_info", "Serving model", labels=["version"])
            info.add_metric([manifest["model_version"]], 1)
            yield info
        matured = [e for e in self.store.events(self.session_id)
                   if e["outcome"] is not None and e["probability"] is not None]
        yield GaugeMetricFamily("nvda_matured_predictions", "Predictions with a known outcome",
                                value=len(matured))
        if matured:
            yield GaugeMetricFamily(
                "nvda_matured_brier", "Mean Brier score on matured predictions",
                value=sum((e["probability"] - e["outcome"]) ** 2 for e in matured) / len(matured))
            yield GaugeMetricFamily(
                "nvda_matured_baseline_brier", "Baseline Brier on the same events",
                value=sum((e["baseline"] - e["outcome"]) ** 2 for e in matured) / len(matured))


def render(store: Store, models: Registry, session_id: str) -> bytes:
    registry = CollectorRegistry()
    registry.register(_Collector(store, models, session_id))
    return generate_latest(registry)
