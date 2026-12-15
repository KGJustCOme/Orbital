"""Desktop session guard: only the ORBITAL window (session cookie holder) reaches the API."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import create_app
from app.session_guard import COOKIE, SESSION_PATH, SessionGuard

from .conftest import FakeMarket

TOKEN = "test-token-0123456789abcdef"
BASE = "http://127.0.0.1:8765"


@pytest.fixture
def guarded(tmp_path):
    app = create_app(db_path=str(tmp_path / "g.db"), autostart=False, market_factory=FakeMarket,
                     session_token=TOKEN)
    with TestClient(app, base_url=BASE, follow_redirects=False) as c:
        yield c


def test_requests_without_session_are_rejected(guarded):
    assert guarded.get("/api/status").status_code == 403
    assert guarded.post("/api/paper/reset", json={"confirm": True}).status_code == 403
    assert guarded.get("/").status_code == 403


def test_wrong_token_does_not_open_a_session(guarded):
    r = guarded.get(SESSION_PATH, params={"t": "wrong-token-wrong-token"})
    assert r.status_code == 403 and COOKIE not in r.cookies
    assert guarded.get("/api/status").status_code == 403


def test_session_route_sets_strict_cookie_and_unlocks_api(guarded):
    r = guarded.get(SESSION_PATH, params={"t": TOKEN})
    assert r.status_code == 303 and r.headers["location"] == "/"
    sc = r.headers["set-cookie"]
    assert "HttpOnly" in sc and "SameSite=Strict" in sc
    assert guarded.get("/api/status").status_code == 200
    # Starlette's test client neither replays its cookie jar nor uses base_url's host on the
    # WebSocket handshake (a browser does both), so send them explicitly.
    ws_headers = {"cookie": f"{COOKIE}={TOKEN}", "host": "127.0.0.1:8765"}
    with guarded.websocket_connect("/ws", headers=ws_headers) as ws:
        assert ws.receive_json()["type"] == "hello"


def test_websocket_without_session_is_closed(guarded):
    with pytest.raises(WebSocketDisconnect):
        with guarded.websocket_connect("/ws") as ws:
            ws.receive_json()


def test_foreign_host_is_rejected_even_with_cookie(guarded):
    guarded.get(SESSION_PATH, params={"t": TOKEN})
    r = guarded.get("/api/status", headers={"host": "evil.example:8765"})
    assert r.status_code == 421


def test_guard_is_off_without_token(tmp_path):
    app = create_app(db_path=str(tmp_path / "n.db"), autostart=False, market_factory=FakeMarket)
    with TestClient(app) as c:
        assert c.get("/api/status").status_code == 200


def test_short_token_refused():
    with pytest.raises(ValueError):
        SessionGuard(lambda *a: None, "short")
