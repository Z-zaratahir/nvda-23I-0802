from fastapi.testclient import TestClient

from nvda.api import app


def test_health_reports_configured_roll_number(monkeypatch):
    monkeypatch.setenv("ROLL_NO", "00X-0001")
    response = TestClient(app).get("/health")
    assert response.json() == {"status": "ok", "roll_no": "00X-0001"}


def test_not_ready_without_a_model():
    response = TestClient(app).get("/ready")
    assert response.status_code == 503 and response.json()["ready"] is False
