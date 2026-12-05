from fastapi.testclient import TestClient

from nvda.api import app


def test_health_reports_configured_roll_number(monkeypatch):
    monkeypatch.setenv("ROLL_NO", "00X-0001")
    response = TestClient(app).get("/health")
    assert response.json() == {"status": "ok", "roll_no": "00X-0001"}


def test_not_ready_without_a_model(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    response = TestClient(app).get("/ready")
    assert response.status_code == 503 and response.json()["ready"] is False


def test_startup_trains_once_and_restart_keeps_the_same_model(tmp_path, monkeypatch, bars):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    monkeypatch.setenv("MODEL_DIR", str(tmp_path / "models"))
    path = tmp_path / "bars.csv"
    columns = ["date", "open", "high", "low", "close", "volume"]
    rows = [",".join(str(b[c]) for c in columns) for b in bars]
    newline = chr(10)
    path.write_text(newline.join([",".join(columns), *rows]) + newline)
    monkeypatch.setenv("DATASET_PATH", str(path))
    with TestClient(app) as client:
        first = client.get("/ready").json()
    with TestClient(app) as client:
        second = client.get("/ready").json()
    assert first == second == {"ready": True, "model_version": "nvda-v1"}
