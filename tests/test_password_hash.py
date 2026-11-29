"""Installation credentials, local provisioning and the recovery session gate."""
import json
from hashlib import sha256
from secrets import token_urlsafe

import pytest
from werkzeug.security import check_password_hash, generate_password_hash

from scripts.reset_admin_password import ADMIN_OVERRIDE_ENV_KEYS, reset_admin_password
from services import admin_credentials, config_service
from web_panel import app


@pytest.fixture
def panel(tmp_path, monkeypatch):
    for key in ADMIN_OVERRIDE_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(config_service, "_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(config_service, "_DOTENV_LOADED", True)
    monkeypatch.setattr(config_service.ConfigService, "_instance", None)
    with app.test_client() as client:
        yield client, tmp_path / "config.json"


def login(client, user, password):
    return client.post("/login", data={"username": user, "password": password})


def assert_no_session(client):
    with client.session_transaction() as sess:
        assert not sess.get("logged_in")


@pytest.mark.parametrize("stored", [None, {}, {"admin_username": "operator", "admin_password": ""}])
def test_unprovisioned_panel_requires_local_setup(panel, stored):
    client, path = panel
    if stored is not None:
        path.write_text(json.dumps(stored))

    effective = config_service.load_config()
    assert not effective.get("admin_password")
    assert not effective.get("admin_recovery_password")

    for password in ("", token_urlsafe()):
        response = login(client, "operator", password)
        assert response.status_code == 200
        assert b'reset_admin_password.py' in response.data
        assert b'role="alert"' in response.data
        assert_no_session(client)

    password = token_urlsafe()
    reset_admin_password(path, "operator", password)
    config_service.get_config().reload()
    assert login(client, "operator", password).location == "/"
    assert b'role="alert"' not in client.get("/login").data


@pytest.mark.parametrize("hashed", [False, True])
def test_existing_credentials_still_log_in(panel, hashed):
    client, path = panel
    password = token_urlsafe()
    stored = generate_password_hash(password) if hashed else password
    path.write_text(json.dumps({"admin_username": "operator", "admin_password": stored}))
    assert login(client, "operator", token_urlsafe()).status_code == 200
    assert_no_session(client)
    assert login(client, "operator", password).location == "/"
    assert json.loads(path.read_text())["admin_password"] == stored


def test_legacy_password_only_override_preserves_account(panel, monkeypatch):
    client, _ = panel
    password = token_urlsafe()
    monkeypatch.setenv("ADMIN_PASSWORD", password)
    assert login(client, "admin", password).location == "/"


@pytest.mark.parametrize("hashed", [False, True])
def test_persisted_retired_password_requires_shell_provisioning(panel, monkeypatch, caplog, hashed):
    client, path = panel
    # Exercise both old storage formats without shipping the retired password in a fixture.
    retired = token_urlsafe()
    monkeypatch.setattr(admin_credentials, "_RETIRED_PASSWORD_DIGESTS", {sha256(retired.encode()).hexdigest()})
    stored = generate_password_hash(retired) if hashed else retired
    path.write_text(json.dumps({
        "admin_username": "operator", "admin_password": stored,
        "admin_recovery_enabled": True, "admin_recovery_username": "support",
        "admin_recovery_password": stored,
    }))
    response = login(client, "operator", retired)
    assert response.status_code == 200
    assert b'role="alert"' in response.data and b'reset_admin_password.py' in response.data
    assert "reset_admin_password.py" in caplog.text
    assert_no_session(client)
    assert login(client, "support", retired).status_code == 200
    assert_no_session(client)
    password = token_urlsafe()
    reset_admin_password(path, "operator", password)
    config_service.get_config().reload()
    assert login(client, "operator", password).location == "/"


@pytest.mark.parametrize("extra", [{}, {"admin_recovery_enabled": False}, {"admin_recovery_enabled": "typo"}])
def test_recovery_requires_explicit_enable(panel, extra):
    client, path = panel
    password = token_urlsafe()
    path.write_text(json.dumps({
        "admin_username": "operator", "admin_password": token_urlsafe(),
        "admin_recovery_username": "support", "admin_recovery_password": password, **extra,
    }))
    assert login(client, "support", password).status_code == 200
    assert_no_session(client)


def test_recovery_requires_separate_password(panel):
    client, path = panel
    password = token_urlsafe()
    path.write_text(json.dumps({
        "admin_username": "operator", "admin_password": generate_password_hash(password),
        "admin_recovery_enabled": True, "admin_recovery_username": "support",
        "admin_recovery_password": password,
    }))
    assert login(client, "support", password).status_code == 200
    assert_no_session(client)


def test_recovery_preserves_admin_until_new_password_saved(panel):
    client, path = panel
    original, recovery, new = (token_urlsafe() for _ in range(3))
    reset_admin_password(path, "operator", original)
    reset_admin_password(path, "support", recovery, recovery=True)
    before = json.loads(path.read_text())
    assert login(client, "support", recovery).location == "/change-password"
    assert json.loads(path.read_text()) == before
    assert client.get("/api/now-playing").location == "/change-password"
    for bad in ("", recovery):
        assert client.post("/change-password", data={"password": bad, "password_confirm": bad}).status_code == 200
        assert client.get("/").location == "/change-password"
    assert client.post("/change-password", data={"password": new, "password_confirm": new}).location == "/"
    with client.session_transaction() as sess:
        assert not sess.get("force_password_change")
    saved = json.loads(path.read_text())
    assert saved["admin_username"] == "operator"
    assert check_password_hash(saved["admin_password"], new)
    client.get("/logout")
    assert login(client, "operator", original).status_code == 200
    assert_no_session(client)
    assert login(client, "operator", new).location == "/"


def test_failed_password_write_preserves_effective_password(panel, monkeypatch):
    client, path = panel
    original, new = token_urlsafe(), token_urlsafe()
    reset_admin_password(path, "operator", original)
    assert login(client, "operator", original).location == "/"

    def fail_write(*_):
        raise OSError("read-only test directory")
    monkeypatch.setattr(config_service.os, "replace", fail_write)
    assert client.post("/change-password", data={"password": new, "password_confirm": new}).status_code == 200
    client.get("/logout")
    assert login(client, "operator", new).status_code == 200
    assert_no_session(client)
    assert login(client, "operator", original).location == "/"


def test_upgrade_expires_session_issued_with_previous_policy(panel, monkeypatch):
    from flask.sessions import SecureCookieSessionInterface

    client, path = panel
    password = token_urlsafe()
    reset_admin_password(path, "operator", password)
    with monkeypatch.context() as old:
        old.setattr(app, "session_interface", SecureCookieSessionInterface())
        assert login(client, "operator", password).location == "/"
    assert client.get("/settings").location == "/login"
    assert login(client, "operator", password).location == "/"
