"""Source/dev server (no desktop session token): cross-site browser requests and DNS-rebinding
Host headers are refused; same-origin UI requests and local programs keep working."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import create_app

from .conftest import FakeMarket


@pytest.fixture
def client(tmp_path):
    app = create_app(db_path=str(tmp_path / "g.db"), autostart=False, market_factory=FakeMarket)
    with TestClient(app) as c:
        yield c


def test_cross_site_state_changes_are_refused(client):
    evil = {"Origin": "https://evil.example"}
    for path, body in (("/api/engine/start", None), ("/api/risk/resume", None),
                       ("/api/paper/reset", {"confirm": True})):
        r = client.post(path, json=body, headers=evil)
        assert r.status_code == 403, path
    r = client.post("/api/engine/start", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403
    r = client.post("/api/engine/start", headers={"Origin": "null"})
    assert r.status_code == 403
    assert client.get("/api/status").json()["state"] == "stopped"     # nothing happened


def test_same_origin_and_local_programs_are_allowed(client):
    assert client.post("/api/risk/pause", json={"reason": "x"},
                       headers={"Origin": "http://127.0.0.1:8765", "Sec-Fetch-Site": "same-origin"}).status_code == 200
    assert client.post("/api/risk/resume", headers={"Origin": "http://localhost:5173"}).status_code == 200  # Vite dev
    assert client.post("/api/risk/pause", json={"reason": "curl"}).status_code == 200   # no Origin: local program
    # cross-site GETs of public, read-only data are not blocked (the browser's same-origin policy
    # already prevents a foreign page from reading the response)
    assert client.get("/api/status", headers={"Origin": "https://evil.example"}).status_code == 200


def test_dns_rebinding_host_is_refused(client):
    r = client.get("/api/paper/account", headers={"Host": "attacker.example:8765"})
    assert r.status_code == 421
    assert client.get("/api/paper/account", headers={"Host": "127.0.0.1:8765"}).status_code == 200
    assert client.get("/api/paper/account", headers={"Host": "localhost"}).status_code == 200


def test_cross_site_websocket_is_refused(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers={"Origin": "https://evil.example"}) as ws:
            ws.receive_json()
    with client.websocket_connect("/ws", headers={"Origin": "http://127.0.0.1:8765"}) as ws:
        assert ws.receive_json()["type"] == "hello"
