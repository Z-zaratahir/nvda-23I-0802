import json

from fastapi.testclient import TestClient
from test_api import env, write_csv  # noqa: F401

from nvda import api, connect

BODY = {"market_api_url": "http://127.0.0.1:9", "market_api_token": "fake-token",
        "session_id": "s-9", "password": "fake-password"}


def test_page_is_served_and_connect_is_off_without_a_password(env, bars, monkeypatch):  # noqa: F811
    monkeypatch.delenv("CONNECT_PASSWORD", raising=False)
    write_csv(env / "bars.csv", bars)
    with TestClient(api.app) as client:
        assert "<dialog" in client.get("/").text
        assert client.post("/connect", json=BODY).status_code == 404


def test_connect_checks_input_then_starts_and_survives_restart(env, bars, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CONNECT_PASSWORD", "fake-password")
    started = []
    monkeypatch.setattr(api, "start_agent", lambda app, settings: started.append(settings))
    write_csv(env / "bars.csv", bars)
    with TestClient(api.app) as client:
        wrong = client.post("/connect", json={**BODY, "password": "no"})
        bad = client.post("/connect", json={**BODY, "market_api_url": "file:///etc/passwd"})
        junk = client.post("/connect", content=b"not json")
        assert (wrong.status_code, bad.status_code, junk.status_code) == (401, 422, 422)
        assert not started and not connect.path(env).exists()
        ok = client.post("/connect", json=BODY)
        assert ok.status_code == 200 and "fake-token" not in ok.text
        assert started[-1].mode == "replay" and started[-1].session_id == "s-9"
        assert "fake-password" not in json.dumps(connect.saved(env))
    with TestClient(api.app):
        assert len(started) == 2 and started[-1].api_url == "http://127.0.0.1:9"


def test_unusable_url_is_refused_and_never_saved(env, bars, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CONNECT_PASSWORD", "fake-password")
    write_csv(env / "bars.csv", bars)
    with TestClient(api.app) as client:
        for url in ("http://host:abc", "http://host:99999", "http://[bad", "http://"):
            reply = client.post("/connect", json={**BODY, "market_api_url": url})
            assert reply.status_code == 422, url
        assert not connect.path(env).exists()
    connect.path(env).write_text("[1, 2]")
    with TestClient(api.app) as client:
        assert client.get("/health").status_code == 200
