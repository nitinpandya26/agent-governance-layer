"""Access control, with sign-in enabled. No database or Google calls."""
import json
from base64 import b64encode

import itsdangerous
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import analytics, auth


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("AUTH_DISABLED", "false")
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    monkeypatch.setenv("ADMIN_EMAILS", "Admin@example.com")
    for name in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "PUBLIC_URL", "RENDER", "RENDER_EXTERNAL_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(analytics, "record_view", lambda email: None)
    app = FastAPI()
    auth.install(app)
    for path in ("/", "/runs", "/requests/new", "/admin/analytics", "/api/runs"):
        app.add_api_route(path, lambda: {"ok": True})
    app.add_api_route("/requests", lambda: {"ok": True}, methods=["POST"])
    return TestClient(app, follow_redirects=False)


def _sign_in(client, email):
    data = b64encode(json.dumps({"user": {"email": email, "name": "T"}}).encode())
    client.cookies.set("session", itsdangerous.TimestampSigner("test-secret").sign(data).decode())


def test_anonymous_sees_only_public_pages(client):
    assert client.get("/").status_code == 200
    assert client.get("/runs").headers["location"] == "/login?next=/runs"
    assert client.get("/api/runs").status_code == 401
    assert client.post("/requests").status_code == 401
    assert client.get("/not-listed").status_code == 303  # deny by default


def test_signed_in_viewer_can_read_but_not_act(client):
    _sign_in(client, "visitor@example.com")
    assert client.get("/runs").status_code == 200
    assert client.get("/api/runs").status_code == 200
    assert client.post("/requests").status_code == 403
    assert client.get("/requests/new").status_code == 403
    assert client.get("/admin/analytics").status_code == 403


def test_admin_can_act(client):
    _sign_in(client, "admin@example.com")
    assert client.post("/requests").status_code == 200
    assert client.get("/admin/analytics").status_code == 200


def test_forged_cookie_is_ignored(client):
    data = b64encode(json.dumps({"user": {"email": "admin@example.com"}}).encode())
    client.cookies.set("session", itsdangerous.TimestampSigner("wrong").sign(data).decode())
    assert client.post("/requests").status_code == 401


def test_login_without_google_config_fails_closed(client):
    assert client.get("/login").status_code == 503


def test_dev_switch_is_ignored_on_render(monkeypatch):
    monkeypatch.setenv("AUTH_DISABLED", "true")
    monkeypatch.setenv("RENDER", "true")
    assert auth.auth_disabled() is False


@pytest.mark.parametrize("target", ["//evil.com", "https://evil.com", "/\\evil.com", None])
def test_next_cannot_leave_the_site(target):
    assert auth.safe_next(target) == "/runs"
