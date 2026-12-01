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
        assert response.status_code == 409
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
    rejected = login(client, "operator", token_urlsafe())
    assert rejected.status_code == 401
    assert "Hatalı kullanıcı adı veya şifre!" in rejected.get_data(as_text=True)
    assert b'<form method="POST">' in rejected.data
    assert b'role="alert"' not in rejected.data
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
    assert response.status_code == 409
    assert b'role="alert"' in response.data and b'reset_admin_password.py' in response.data
    assert "reset_admin_password.py" in caplog.text
    assert_no_session(client)
    assert login(client, "support", retired).status_code == (401 if hashed else 409)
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
    assert login(client, "support", password).status_code == 401
    assert_no_session(client)


def test_recovery_requires_separate_password(panel):
    client, path = panel
    password = token_urlsafe()
    path.write_text(json.dumps({
        "admin_username": "operator", "admin_password": generate_password_hash(password),
        "admin_recovery_enabled": True, "admin_recovery_username": "support",
        "admin_recovery_password": password,
    }))
    assert login(client, "support", password).status_code == 401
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
    assert login(client, "operator", original).status_code == 401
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
    assert login(client, "operator", new).status_code == 401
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


@pytest.mark.parametrize("route", ["/api/settings/credentials", "/change-password"])
def test_password_change_revokes_other_sessions(panel, route):
    client, path = panel
    old, new = token_urlsafe(), token_urlsafe()
    reset_admin_password(path, "operator", old)
    other = app.test_client()
    for browser in (client, other):
        assert login(browser, "operator", old).location == "/"
    fields = {"password": new, "password_confirm": new}
    client.post(route, data=fields)
    assert other.get("/library").location == "/login"
    assert client.get("/library").status_code == 200
    assert login(other, "operator", new).location == "/"
    assert client.get("/logout").location == "/login"
    assert client.get("/library").location == "/login"


@pytest.mark.parametrize("recovery", [False, True])
def test_local_provisioning_revokes_open_sessions(panel, recovery):
    client, path = panel
    password = token_urlsafe()
    reset_admin_password(path, "operator", password)
    assert login(client, "operator", password).location == "/"
    reset_admin_password(path, "operator", token_urlsafe(), recovery=recovery)
    assert client.get("/library").location == "/login"


def test_recovery_consumed_only_on_committed_reset(panel):
    client, path = panel
    admin, recovery, new = (token_urlsafe() for _ in range(3))
    reset_admin_password(path, "operator", admin)
    reset_admin_password(path, "support", recovery, recovery=True)
    other = app.test_client()
    assert login(other, "support", recovery).location == "/change-password"
    assert login(client, "support", recovery).location == "/change-password"
    assert client.post("/change-password", data={"password": new, "password_confirm": new}).location == "/"
    assert other.get("/change-password").location == "/login"
    assert login(other, "support", recovery).status_code == 401
    assert_no_session(other)
    saved = json.loads(path.read_text())
    assert not saved["admin_recovery_enabled"]
    assert not saved.get("admin_recovery_password")


@pytest.mark.parametrize("route", ["/api/settings/credentials", "/change-password"])
def test_short_password_preserves_credentials_and_session(panel, route):
    client, path = panel
    password = token_urlsafe()
    reset_admin_password(path, "operator", password)
    login(client, "operator", password)
    before = path.read_bytes()
    short = token_urlsafe()[:7]
    client.post(route, data={"password": short, "password_confirm": short})
    assert path.read_bytes() == before
    assert client.get("/library").status_code == 200


@pytest.mark.parametrize("recovery", [True, False])
def test_provisioning_minimum_password_length(panel, recovery):
    _, path = panel
    with pytest.raises(ValueError):
        reset_admin_password(path, "operator", token_urlsafe()[:7], recovery=recovery)
    reset_admin_password(path, "operator", token_urlsafe()[:8], recovery=recovery)


def test_throttle_by_peer_expires_without_affecting_other_clients(panel, monkeypatch):
    import time

    client, path = panel
    password = token_urlsafe()
    reset_admin_password(path, "operator", password)

    def attempt(address, value, forwarded=""):
        return client.post("/login", data={"username": "operator", "password": value},
                           environ_overrides={"REMOTE_ADDR": address},
                           headers={"X-Forwarded-For": forwarded})

    for _ in range(10):
        assert attempt("192.0.2.10", token_urlsafe()).status_code == 401
    throttled = attempt("192.0.2.10", password, "192.0.2.11")
    assert throttled.status_code == 429
    assert int(throttled.headers["Retry-After"]) <= 60
    assert attempt("192.0.2.11", password).location == "/"
    later = time.monotonic() + 61
    monkeypatch.setattr(time, "monotonic", lambda: later)
    assert attempt("192.0.2.10", password).location == "/"


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_session_cookie_attributes(panel, scheme):
    client, path = panel
    password = token_urlsafe()
    reset_admin_password(path, "operator", password)
    response = client.post("/login", base_url=f"{scheme}://localhost",
                           data={"username": "operator", "password": password})
    cookie = response.headers["Set-Cookie"].split("; ")
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert ("Secure" in cookie) == (scheme == "https")


def test_short_signing_override_falls_back_to_persistent_key(panel, monkeypatch):
    from web_panel import _resolve_secret_key

    short = token_urlsafe()[:8]
    monkeypatch.setenv("FLASK_SECRET_KEY", short)
    strong = _resolve_secret_key()
    assert len(strong) >= 16 and strong != short
    assert _resolve_secret_key() == strong


def test_environment_credentials_stay_out_of_settings_writes(panel, monkeypatch):
    client, path = panel
    password = token_urlsafe()
    monkeypatch.setenv("ADMIN_PASSWORD", password)
    assert login(client, "admin", password).location == "/"
    client.post("/api/settings/working-hours", data={})
    config_service.save_config(config_service.load_config())  # legacy whole-config writer
    saved = json.loads(path.read_text())
    assert not {"admin_password", "admin_username", "flask_secret_key"} & saved.keys()


def test_inflight_session_cannot_overwrite_or_resign_after_reset(panel, monkeypatch):
    import web_panel

    client, path = panel
    old, new, stale = (token_urlsafe() for _ in range(3))
    reset_admin_password(path, "operator", old)
    login(client, "operator", old)

    def hash_during_reset(password):
        # The local reset commits after this request authenticates, before its write.
        reset_admin_password(path, "operator", new)
        return generate_password_hash(password)

    monkeypatch.setattr(web_panel, "generate_password_hash", hash_during_reset)
    client.post("/change-password", data={"password": stale, "password_confirm": stale})
    assert client.get("/library").location == "/login"
    assert login(client, "operator", new).location == "/"
