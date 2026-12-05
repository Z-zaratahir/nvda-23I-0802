import pytest
from fastapi.testclient import TestClient

from nvda.api import app

METRICS = ("nvda_predictions_total", "nvda_data_validation_failures_total",
           "nvda_drift_detected", "nvda_model_retrains_total",
           "nvda_prediction_latency_seconds", "nvda_submission_failures_total")


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    monkeypatch.setenv("DATA_MODE", "offline")
    monkeypatch.setenv("ROLL_NO", "00X-0001")
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("EVIDENCE_PATH", str(tmp_path / "evidence"))
    monkeypatch.setenv("DATASET_PATH", str(tmp_path / "bars.csv"))
    return tmp_path


def write_csv(path, bars):
    columns = ["date", "open", "high", "low", "close", "volume"]
    newline = chr(10)
    rows = [",".join(str(b[c]) for c in columns) for b in bars]
    path.write_text(newline.join([",".join(columns), *rows]) + newline)


def test_contract_endpoints_before_any_event(env, bars):
    write_csv(env / "bars.csv", bars)
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok", "roll_no": "00X-0001"}
        assert client.get("/ready").json() == {"ready": True, "model_version": "nvda-v1"}
        assert client.get("/prediction/latest").status_code == 404
        status = client.get("/agent/status").json()
        assert set(status) == {"roll_no", "last_event_id", "state", "last_action",
                               "model_version", "drift_detected", "last_receipt_id"}
        assert status["last_event_id"] is None
        text = client.get("/metrics").text
        assert all(name in text for name in METRICS)
        assert 'nvda_predictions_total{status="ABSTAINED"} 0.0' in text
        assert 'nvda_model_retrains_total{outcome="failed"} 0.0' in text


def test_not_ready_without_data_but_alive(env):
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        response = client.get("/ready")
        assert response.status_code == 503 and response.json()["ready"] is False


def test_restart_keeps_the_same_model(env, bars):
    write_csv(env / "bars.csv", bars)
    with TestClient(app) as client:
        first = client.get("/ready").json()
    with TestClient(app) as client:
        assert client.get("/ready").json() == first
