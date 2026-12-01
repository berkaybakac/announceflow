"""Agent login flow tests for host-first + safe discovery behavior."""
import importlib.util
import os
import sys
from unittest.mock import MagicMock

import pytest


_tk_mock = MagicMock()
_tkinter_modules = {
    "tkinter": _tk_mock,
    "tkinter.ttk": MagicMock(),
    "tkinter.filedialog": MagicMock(),
    "tkinter.messagebox": MagicMock(),
}

try:
    import tkinter  # noqa: F401

    _need_tk_mock = False
except ImportError:
    _need_tk_mock = True

_agent_dir = os.path.join(os.path.dirname(__file__), "..", "agent")


@pytest.fixture(autouse=True)
def _mock_tkinter(monkeypatch):
    sys.path.insert(0, _agent_dir)
    if _need_tk_mock:
        for mod_name, mock_obj in _tkinter_modules.items():
            monkeypatch.setitem(sys.modules, mod_name, mock_obj)
    yield
    for key in list(sys.modules.keys()):
        if key == "agent" or key.startswith("agent."):
            del sys.modules[key]
    while _agent_dir in sys.path:
        sys.path.remove(_agent_dir)


def _import_agent():
    if _need_tk_mock:
        for mod_name, mock_obj in _tkinter_modules.items():
            sys.modules.setdefault(mod_name, mock_obj)
    import agent as agent_mod

    return agent_mod


def _make_gui(agent_mod):
    AgentGUI = agent_mod.AgentGUI

    gui = AgentGUI.__new__(AgentGUI)
    gui._advanced_visible = False
    gui._stream_poll_active = False
    gui.logged_in = False
    gui._closing = False
    gui.network_worker = MagicMock()
    gui.root = MagicMock()
    gui.root.winfo_exists.return_value = True
    gui._run_status_poll = MagicMock()
    gui.show_main_frame = MagicMock()
    gui._show_status = MagicMock()

    def _toggle():
        gui._advanced_visible = not gui._advanced_visible

    gui._toggle_advanced = MagicMock(side_effect=_toggle)
    gui._root_alive = lambda: True

    gui.url_entry = MagicMock()
    gui.url_entry.get.return_value = "http://speaker.example:5001"
    gui.url_entry.winfo_exists.return_value = True
    gui.username_entry = MagicMock()
    gui.username_entry.get.return_value = "admin"
    gui.password_entry = MagicMock()
    gui.password_entry.get.return_value = "secret"
    gui.remember_var = MagicMock()
    gui.remember_var.get.return_value = True
    gui.status_label = MagicMock()

    agent = MagicMock()
    agent.api_base = "http://speaker.example:5001"
    agent.config = {"api_base": "http://speaker.example:5001"}
    agent.activate_login.side_effect = lambda url, _cookies: setattr(agent, "api_base", url)
    agent.get_expected_identity.return_value = {
        "instance_id": "inst-expected",
        "site_name": "Site Expected",
    }
    agent.get_cached_ip_url.return_value = None
    agent.discover_server.return_value = None
    agent.get_health.return_value = {
        "identity": {"instance_id": "inst-expected", "site_name": "Site Expected"}
    }
    gui.agent = agent

    def run_sync(fn, *, on_success=None, on_error=None):
        try:
            result = fn()
        except Exception as exc:  # pragma: no cover
            if on_error:
                on_error(exc)
            else:
                raise
            return
        if on_success:
            on_success(result)

    gui._submit_network_job = run_sync
    return gui


def test_login_success_host_keeps_host_profile(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.agent.login.return_value = {"success": True, "cookies": {"session": "test-cookie"}}
    save_credentials = MagicMock(return_value=True)
    delete_credentials = MagicMock(return_value=True)

    monkeypatch.setattr(agent_mod, "save_agent_config", lambda cfg: True)
    monkeypatch.setattr(agent_mod, "save_credentials", save_credentials)
    monkeypatch.setattr(agent_mod, "delete_credentials", delete_credentials)

    gui.do_login()

    assert gui.logged_in is True
    assert gui.agent.api_base == "http://speaker.example:5001"
    gui.agent.remember_successful_connection.assert_called_once()
    save_credentials.assert_called_once_with(
        "http://speaker.example:5001", "admin", "secret"
    )
    delete_credentials.assert_not_called()
    gui.agent.discover_server.assert_not_called()


def test_login_success_ip_keeps_ip_profile(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.url_entry.get.return_value = "http://192.0.2.55:5001"
    gui.agent.login.return_value = {"success": True, "cookies": {"session": "test-cookie"}}
    save_credentials = MagicMock(return_value=True)

    monkeypatch.setattr(agent_mod, "save_agent_config", lambda cfg: True)
    monkeypatch.setattr(agent_mod, "save_credentials", save_credentials)
    monkeypatch.setattr(agent_mod, "delete_credentials", lambda u: True)

    gui.do_login()

    assert gui.logged_in is True
    assert gui.agent.api_base == "http://192.0.2.55:5001"
    save_credentials.assert_called_once_with(
        "http://192.0.2.55:5001", "admin", "secret"
    )


def test_login_connection_error_never_retries_credentials_at_cached_ip(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.agent.login.return_value = {"success": False, "error": "connection_error"}
    gui.agent.get_cached_ip_url.return_value = "http://192.0.2.99:5001"
    save_credentials = MagicMock(return_value=True)
    save_config = MagicMock()

    monkeypatch.setattr(agent_mod, "save_agent_config", save_config)
    monkeypatch.setattr(agent_mod, "save_credentials", save_credentials)

    gui.do_login()

    gui.agent.login.assert_called_once_with("http://speaker.example:5001", "admin", "secret")
    gui.agent.get_cached_ip_url.assert_not_called()
    gui.agent.discover_server.assert_called_once()
    assert gui.logged_in is False
    assert gui.agent.api_base == "http://speaker.example:5001"
    gui.agent.activate_login.assert_not_called()
    gui.agent.remember_successful_connection.assert_not_called()
    save_config.assert_not_called()
    save_credentials.assert_not_called()
    gui.status_label.config.assert_called_with(text="Sunucu ağda bulunamadı!", fg=agent_mod._RED)


def test_login_discovery_requires_explicit_confirmation(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.agent.login.return_value = {"success": False, "error": "connection_error"}
    gui.agent.discover_server.return_value = {
        "url": "http://192.0.2.77:5001",
        "site_name": "Site X",
        "instance_id": "inst-x-1234",
    }
    save_credentials = MagicMock(return_value=True)

    monkeypatch.setattr(agent_mod, "save_agent_config", lambda cfg: True)
    monkeypatch.setattr(agent_mod, "save_credentials", save_credentials)
    monkeypatch.setattr(agent_mod, "delete_credentials", lambda u: True)

    gui.do_login()

    assert gui.logged_in is False
    assert gui.agent.login.call_count == 1
    assert gui._toggle_advanced.call_count == 1
    gui.url_entry.insert.assert_called_with(0, "http://192.0.2.77:5001")
    gui.status_label.config.assert_called()
    assert "Onay için Giriş Yap'a tekrar basın." in str(gui.status_label.config.call_args)
    save_credentials.assert_not_called()


def test_login_connection_error_without_discovery_shows_network_error(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.agent.login.return_value = {"success": False, "error": "connection_error"}
    gui.agent.discover_server.return_value = None

    monkeypatch.setattr(agent_mod, "save_agent_config", lambda cfg: True)
    monkeypatch.setattr(agent_mod, "save_credentials", lambda *a, **k: True)
    monkeypatch.setattr(agent_mod, "delete_credentials", lambda *a, **k: True)

    gui.do_login()

    assert gui.logged_in is False
    gui.status_label.config.assert_called_with(text="Sunucu ağda bulunamadı!", fg=agent_mod._RED)


def test_login_invalid_credentials_stops_without_fallback(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.agent.login.return_value = {"success": False, "error": "invalid_credentials"}

    monkeypatch.setattr(agent_mod, "save_agent_config", lambda cfg: True)

    gui.do_login()

    gui.agent.get_cached_ip_url.assert_not_called()
    gui.agent.discover_server.assert_not_called()
    gui.status_label.config.assert_called_with(
        text="Giriş başarısız! Bilgileri kontrol edin.", fg=agent_mod._RED
    )


def test_login_timeout_message(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.agent.login.return_value = {"success": False, "error": "timeout"}
    monkeypatch.setattr(agent_mod, "save_agent_config", lambda cfg: True)

    gui.do_login()

    gui.status_label.config.assert_called_with(
        text="Bağlantı zaman aşımına uğradı!", fg=agent_mod._RED
    )


def test_login_passes_expected_identity_to_discovery(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.agent.login.return_value = {"success": False, "error": "connection_error"}
    gui.agent.discover_server.return_value = None
    gui.agent.get_expected_identity.return_value = {
        "instance_id": "inst-777",
        "site_name": "Site-777",
    }

    monkeypatch.setattr(agent_mod, "save_agent_config", lambda cfg: True)

    gui.do_login()

    gui.agent.discover_server.assert_called_once_with(
        expected_instance_id="inst-777", expected_site_name="Site-777"
    )


def test_login_when_remember_disabled_deletes_credentials(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.agent.login.return_value = {"success": True, "cookies": {"session": "test-cookie"}}
    gui.remember_var.get.return_value = False
    delete_credentials = MagicMock(return_value=True)
    save_credentials = MagicMock(return_value=True)

    monkeypatch.setattr(agent_mod, "save_agent_config", lambda cfg: True)
    monkeypatch.setattr(agent_mod, "delete_credentials", delete_credentials)
    monkeypatch.setattr(agent_mod, "save_credentials", save_credentials)

    gui.do_login()

    delete_credentials.assert_called_once_with("http://speaker.example:5001")
    save_credentials.assert_not_called()


def test_login_empty_url_does_not_send_credentials_to_previous_endpoint(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.url_entry.get.return_value = ""
    gui.agent.api_base = "http://speaker.example:5001"
    gui.agent.config = {"api_base": "http://speaker.example:5001"}
    gui.agent.login.return_value = {"success": True, "cookies": {"session": "test-cookie"}}

    monkeypatch.setattr(agent_mod, "save_agent_config", lambda cfg: True)
    monkeypatch.setattr(agent_mod, "save_credentials", lambda *a, **k: True)
    monkeypatch.setattr(agent_mod, "delete_credentials", lambda *a, **k: True)

    gui.do_login()

    gui.agent.login.assert_not_called()
    assert gui.agent.api_base == "http://speaker.example:5001"
    assert "sunucu adresi" in gui.status_label.config.call_args.kwargs["text"]


def test_first_login_requires_server_address():
    gui = _make_gui(_import_agent())
    gui.url_entry.get.return_value = ""
    gui.agent.api_base = ""
    gui.do_login()
    gui.agent.login.assert_not_called()
    assert "sunucu adresi" in gui.status_label.config.call_args.kwargs["text"]
    assert gui._advanced_visible


@pytest.mark.parametrize("status,location,expected", [
    (200, "", False),
    (302, "/change-password", False),
    (302, "/", True),
])
def test_agent_opens_session_only_after_admin_login(monkeypatch, status, location, expected):
    agent_mod = _import_agent()
    agent = agent_mod.AnnounceFlowAgent()
    agent.api_base = "http://speaker.example:5001"
    http = MagicMock()
    http.__enter__.return_value = http
    http.post.return_value.status_code = status
    http.post.return_value.headers = {"Location": location}
    http.cookies = {"session": "test-cookie"}
    active = MagicMock()
    monkeypatch.setattr(agent_mod.requests, "Session", MagicMock(side_effect=[http, active]))

    url = "https://speaker.example:5443"
    result = agent.login(url, "operator", "test-input")

    assert result["success"] is expected
    assert agent.session is None
    assert agent.api_base == "http://speaker.example:5001"
    http.post.assert_called_once_with(
        f"{url}/login",
        data={"username": "operator", "password": "test-input"},
        allow_redirects=False,
        timeout=agent_mod.LOGIN_TIMEOUT,
    )
    http.__exit__.assert_called_once()
    if expected:
        agent.activate_login(url, result["cookies"])
        assert agent.session is active
        assert active.cookies == {"session": "test-cookie"}
        assert agent.api_base == url


def _successful_http(cookie):
    http = MagicMock()
    http.__enter__.return_value = http
    http.post.return_value.status_code = 302
    http.post.return_value.headers = {"Location": "/"}
    http.cookies = {"session": cookie}
    return http


@pytest.mark.parametrize("later_url", [
    "https://second.example:5443",
    "http://speaker.example:5001",
])
def test_reverse_login_completion_keeps_later_submission(monkeypatch, later_url):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.agent = agent = agent_mod.AnnounceFlowAgent()
    original_url = "http://speaker.example:5001"
    agent.api_base = original_url
    agent.config = {"api_base": original_url}
    monkeypatch.setattr(agent, "get_health", lambda: {})
    write_config = MagicMock()
    remember = MagicMock(return_value=True)
    forget = MagicMock(return_value=True)
    monkeypatch.setattr(agent_mod, "save_agent_config", write_config)
    monkeypatch.setattr(agent_mod, "save_credentials", remember)
    monkeypatch.setattr(agent_mod, "delete_credentials", forget)
    earlier_http = _successful_http("first-cookie")
    later_http = _successful_http("second-cookie")
    active = MagicMock()
    monkeypatch.setattr(
        agent_mod.requests, "Session", MagicMock(side_effect=[later_http, active, earlier_http])
    )

    jobs = []
    gui._submit_network_job = lambda fn, *, on_success: jobs.append((fn, on_success))
    gui.username_entry.get.return_value = "first-user"
    gui.remember_var.get.return_value = False
    gui.do_login()
    gui.url_entry.get.return_value = later_url
    gui.username_entry.get.return_value = "second-user"
    gui.remember_var.get.return_value = True
    gui.do_login()

    assert agent.session is None
    assert agent.config == {"api_base": original_url}
    write_config.assert_not_called()
    remember.assert_not_called()
    forget.assert_not_called()

    for run, complete in reversed(jobs):
        complete(run())

    assert earlier_http.post.call_args.args == (f"{original_url}/login",)
    assert earlier_http.post.call_args.kwargs["data"]["username"] == "first-user"
    assert later_http.post.call_args.args == (f"{later_url}/login",)
    assert later_http.post.call_args.kwargs["data"]["username"] == "second-user"
    assert agent.session is active
    assert active.cookies == {"session": "second-cookie"}
    active.close.assert_not_called()
    assert agent.api_base == later_url
    assert agent.config == {"api_base": later_url}
    write_config.assert_called_once_with({"api_base": later_url})
    remember.assert_called_once_with(later_url, "second-user", "secret")
    forget.assert_not_called()
    gui.show_main_frame.assert_called_once()


def test_editing_url_discards_pending_manual_success(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.agent.login.return_value = {"success": True, "cookies": {"session": "test-cookie"}}
    remember = MagicMock()
    forget = MagicMock()
    monkeypatch.setattr(agent_mod, "save_credentials", remember)
    monkeypatch.setattr(agent_mod, "delete_credentials", forget)
    gui._submit_network_job = submit = MagicMock()
    gui.do_login()
    run = submit.call_args.args[0]
    complete = submit.call_args.kwargs["on_success"]

    gui.url_entry.get.return_value = "https://speaker.example:5443"
    complete(run())

    gui.agent.login.assert_called_once_with("http://speaker.example:5001", "admin", "secret")
    gui.agent.activate_login.assert_not_called()
    gui.agent.remember_successful_connection.assert_not_called()
    assert gui.agent.config == {"api_base": "http://speaker.example:5001"}
    remember.assert_not_called()
    forget.assert_not_called()
    gui.show_main_frame.assert_not_called()


@pytest.mark.parametrize("outcome", [
    {"success": True, "cookies": {"session": "test-cookie"}},
    {"success": False, "error": "invalid_credentials"},
])
def test_auto_login_ignores_results_after_endpoint_changes(monkeypatch, outcome):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.clear_frame = MagicMock()
    gui.show_login_frame = MagicMock()
    gui.agent.login.return_value = outcome
    gui._submit_network_job = submit = MagicMock()
    credentials = MagicMock(return_value=("test-user", "test-input"))
    forget = MagicMock()
    monkeypatch.setattr(agent_mod, "get_credentials", credentials)
    monkeypatch.setattr(agent_mod, "delete_credentials", forget)
    monkeypatch.setattr(agent_mod, "tk", MagicMock())
    monkeypatch.setattr(agent_mod, "get_icon", lambda *args, **kwargs: None)

    gui._try_auto_login()
    run = submit.call_args.args[0]
    complete = submit.call_args.kwargs["on_success"]
    gui.agent.api_base = "https://speaker.example:5001"
    complete(run())

    credentials.assert_called_once_with("http://speaker.example:5001")
    gui.agent.login.assert_called_once_with("http://speaker.example:5001", "test-user", "test-input")
    gui.agent.activate_login.assert_not_called()
    gui.agent.remember_successful_connection.assert_not_called()
    forget.assert_not_called()
    gui.show_main_frame.assert_not_called()
    gui.show_login_frame.assert_not_called()


def test_auto_login_applies_success_to_submitted_endpoint(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.clear_frame = MagicMock()
    gui.show_login_frame = MagicMock()
    gui.agent.api_base = url = "https://speaker.example:5443"
    cookies = {"session": "test-cookie"}
    gui.agent.login.return_value = {"success": True, "cookies": cookies}
    monkeypatch.setattr(agent_mod, "get_credentials", lambda _url: ("test-user", "test-input"))
    forget = MagicMock(return_value=False)
    monkeypatch.setattr(agent_mod, "delete_credentials", forget)
    monkeypatch.setattr(agent_mod, "tk", MagicMock())
    monkeypatch.setattr(agent_mod, "get_icon", lambda *args, **kwargs: None)

    gui._try_auto_login()

    gui.agent.login.assert_called_once_with(url, "test-user", "test-input")
    assert gui.logged_in
    gui.agent.activate_login.assert_called_once_with(url, cookies)
    gui.show_main_frame.assert_called_once_with()
    forget.assert_not_called()


@pytest.mark.parametrize("outcome,status", [
    ("bad_password", 401),
    ("forget_failed", 401),
    ("recovery_redirect", 302),
    ("setup_required", 409),
    ("throttled", 429),
    ("server_error", 500),
])
def test_auto_login_forgets_credentials_only_on_panel_rejection(monkeypatch, outcome, status):
    from urllib.parse import urlsplit

    import web_panel

    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.agent = agent_mod.AnnounceFlowAgent()
    gui.agent.api_base = url = "https://speaker.example:5443"
    gui.clear_frame = MagicMock()
    gui.show_login_frame = MagicMock()
    monkeypatch.setattr(agent_mod, "tk", MagicMock())
    monkeypatch.setattr(agent_mod, "get_icon", lambda *args, **kwargs: None)
    credentials = ("operator", "stale-test-input")
    saved = {url: credentials}
    monkeypatch.setattr(agent_mod, "get_credentials", saved.get)

    def forget_saved(endpoint):
        if outcome == "forget_failed":
            return False
        return saved.pop(endpoint, None) is not None

    forget = MagicMock(side_effect=forget_saved)
    monkeypatch.setattr(agent_mod, "delete_credentials", forget)

    config = {"admin_username": "operator", "admin_password": "current-test-input"}
    if outcome == "setup_required":
        config = {}
    if outcome == "recovery_redirect":
        config.update(admin_recovery_enabled=True, admin_recovery_username=credentials[0],
                      admin_recovery_password=credentials[1])
    monkeypatch.setattr(web_panel, "load_config", lambda: config)
    monkeypatch.setattr(web_panel, "_login_attempts", {})
    monkeypatch.setitem(web_panel.app.config, "PROPAGATE_EXCEPTIONS", False)
    client = web_panel.app.test_client()
    if outcome == "throttled":
        for _ in range(web_panel.LOGIN_LIMIT):
            client.post("/login", base_url=url)
    if outcome == "server_error":
        def fail_verification(*_args):
            raise RuntimeError("simulated panel verification failure")

        monkeypatch.setattr(web_panel, "password_matches", fail_verification)

    responses = []

    def post_to_panel(_session, endpoint, *, data, allow_redirects, timeout):
        assert endpoint == f"{url}/login"
        response = client.post(urlsplit(endpoint).path, base_url=url, data=data,
                               follow_redirects=allow_redirects)
        responses.append(response)
        return response

    monkeypatch.setattr(agent_mod.requests.Session, "post", post_to_panel)

    gui._try_auto_login()

    assert [response.status_code for response in responses] == [status]
    if status == 302:
        assert responses[0].location == "/change-password"
    assert not gui.logged_in
    assert gui.agent.session is None
    gui.show_main_frame.assert_not_called()
    message = gui.show_login_frame.call_args.kwargs["error_message"]
    if status == 401:
        forget.assert_called_once_with(url)
        assert "Giriş bilgileri reddedildi." in message
        assert ("Parola sistem kasasından silinemedi." in message) == (outcome == "forget_failed")
    elif status == 409:
        forget.assert_not_called()
        assert message == "Sunucuda yönetici şifresi kurulumu gerekiyor."
    else:
        forget.assert_not_called()
        assert message == "Giriş doğrulanamadı. Lütfen tekrar deneyin."
    assert saved == ({} if outcome == "bad_password" else {url: credentials})


@pytest.mark.parametrize("remember,warning", [
    (True, "Parola kaydedilemedi. Yalnızca bu oturumda hatırlanacak."),
    (False, "Parola sistem kasasından silinemedi."),
])
def test_login_shows_warning_when_keyring_is_unavailable(monkeypatch, remember, warning):
    agent_mod = _import_agent()
    manager = sys.modules["credential_manager"]
    monkeypatch.setattr(manager, "_session_credentials", {})
    monkeypatch.setattr(manager, "keyring", None)
    gui = _make_gui(agent_mod)
    gui.agent.login.return_value = {"success": True, "cookies": {"session": "test-cookie"}}
    gui.remember_var.get.return_value = remember

    gui.do_login()

    assert gui.logged_in
    gui.show_main_frame.assert_called_once()
    gui._show_status.assert_called_once_with(warning, error=True)
    credentials = manager.get_credentials("http://speaker.example:5001")
    assert credentials == (("admin", "secret") if remember else None)


def test_logout_shows_warning_when_credentials_cannot_be_forgotten(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui._stop_stream_polling_loops = MagicMock()
    gui.show_login_frame = MagicMock()
    gui.logged_in = True
    forget = MagicMock(return_value=False)
    monkeypatch.setattr(agent_mod, "delete_credentials", forget)

    gui.logout()

    forget.assert_called_once_with("http://speaker.example:5001")
    gui.agent.close.assert_called_once()
    assert not gui.logged_in
    gui.show_login_frame.assert_called_once_with(error_message="Parola sistem kasasından silinemedi.")


@pytest.fixture
def credential_manager(monkeypatch):
    _import_agent()
    manager = sys.modules["credential_manager"]
    monkeypatch.setattr(manager, "_session_credentials", {})
    return manager


def test_credential_keys_include_scheme_and_port(monkeypatch, credential_manager):
    backend = MagicMock()
    stored = {}
    backend.set_password.side_effect = lambda service, account, data: stored.__setitem__(
        (service, account), data
    )
    backend.get_password.side_effect = lambda service, account: stored.get((service, account))
    monkeypatch.setattr(credential_manager, "keyring", backend)
    endpoints = [
        "http://speaker.example:5001",
        "https://speaker.example:5001",
        "http://speaker.example:5002",
        "http://[2001:db8::1]:5001",
    ]

    for url in endpoints:
        assert credential_manager.save_credentials(url, "test-user", f"sample-{url}")
    for url in endpoints:
        assert credential_manager.get_credentials(url) == ("test-user", f"sample-{url}")
    assert set(stored) == {(credential_manager.SERVICE_NAME, url) for url in endpoints}

    assert credential_manager.save_credentials("https://SPEAKER.example/", "test-user", "test-input")
    assert credential_manager.get_credentials("https://speaker.example:443") == ("test-user", "test-input")
    assert credential_manager.get_credentials("http://speaker.example") is None
    assert not credential_manager.save_credentials("http://[v1.example]", "test-user", "test-input")


def test_keyring_failure_keeps_credentials_in_memory_and_ignores_legacy_file(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    spec = importlib.util.spec_from_file_location("review_credential_manager", os.path.join(
        _agent_dir, "credential_manager.py"
    ))
    credential_manager = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(credential_manager)
    legacy_dir = tmp_path / "AnnounceFlowAgent"
    legacy_dir.mkdir()
    legacy_file = legacy_dir / "credentials.json"
    legacy_data = '{"speaker.example:5001": {"username": "legacy-user", "password": "legacy-input"}}'
    legacy_file.write_text(legacy_data)
    backend = MagicMock()
    backend.get_password.side_effect = RuntimeError("keyring unavailable")
    backend.set_password.side_effect = RuntimeError("keyring unavailable")
    monkeypatch.setattr(credential_manager, "keyring", backend)
    url = "http://speaker.example:5001"

    assert credential_manager.get_credentials(url) is None
    assert not credential_manager.save_credentials(url, "test-user", "test-input")
    assert credential_manager.get_credentials(url) == ("test-user", "test-input")
    assert credential_manager.get_credentials("https://speaker.example:5001") is None
    assert legacy_file.read_text() == legacy_data
    legacy_file.unlink()
    assert not credential_manager.save_credentials(url, "test-user", "retry-input")
    assert list(legacy_dir.iterdir()) == []

    # Simulate restarting the process.
    monkeypatch.setattr(credential_manager, "_session_credentials", {})
    assert credential_manager.get_credentials(url) is None


def test_failed_forget_hides_old_keyring_entry_for_the_session(monkeypatch, credential_manager):
    class MissingOrUndeletedPassword(Exception):
        pass

    backend = MagicMock()
    backend.get_password.return_value = '{"username": "test-user", "password": "test-input"}'
    backend.delete_password.side_effect = MissingOrUndeletedPassword
    monkeypatch.setattr(credential_manager, "keyring", backend)
    monkeypatch.setattr(credential_manager, "PasswordDeleteError", MissingOrUndeletedPassword)
    url = "http://speaker.example:5001"

    assert credential_manager.get_credentials(url) == ("test-user", "test-input")
    assert not credential_manager.delete_credentials(url)
    assert credential_manager.get_credentials(url) is None

    backend.get_password.return_value = None
    assert credential_manager.delete_credentials(url)
    assert credential_manager.get_credentials(url) is None


def test_authenticated_api_rejects_redirect_to_another_port():
    agent_mod = _import_agent()
    agent = agent_mod.AnnounceFlowAgent()
    agent.api_base = "https://speaker.example:5001"
    agent.session = MagicMock()
    redirect = agent_mod.requests.Response()
    redirect.status_code = 307
    redirect.headers["Location"] = "https://speaker.example:5443/api/stop"
    agent.session.request.return_value = redirect

    assert not agent.stop_playback()
    agent.session.request.assert_called_once_with(
        method="POST", url=f"{agent.api_base}/api/stop",
        timeout=agent_mod.DEFAULT_TIMEOUT, allow_redirects=False,
    )


@pytest.mark.parametrize("status,success", [(200, True), (400, False)])
def test_agent_upload_requests_the_nonredirecting_response(tmp_path, status, success):
    agent_mod = _import_agent()
    agent = agent_mod.AnnounceFlowAgent()
    agent.api_base = "https://speaker.example:5001"
    agent.session = MagicMock()
    response = agent_mod.requests.Response()
    response.status_code = status
    agent.session.request.return_value = response
    sample = tmp_path / "sample.mp3"
    sample.write_bytes(b"test audio")

    assert agent.upload_file(sample) is success
    request = agent.session.request.call_args.kwargs
    assert request["allow_redirects"] is False
    assert request["headers"]["X-Requested-With"] == "XMLHttpRequest"


@pytest.mark.parametrize("remember,keyring_ok", [(True, True), (False, True), (False, False)])
def test_failed_config_write_finishes_login_and_honours_remember(
    monkeypatch, tmp_path, remember, keyring_ok
):
    agent_mod = _import_agent()
    previous = {"api_base": "https://previous.example:5443"}
    config_path = tmp_path / "agent_config.local.json"
    monkeypatch.setattr(agent_mod, "CONFIG_FILE", str(config_path))
    agent_mod.save_agent_config(previous)
    original_file = config_path.read_bytes()
    gui = _make_gui(agent_mod)
    gui.agent = agent = agent_mod.AnnounceFlowAgent()
    url = gui.url_entry.get()
    cookies = agent_mod.requests.utils.cookiejar_from_dict({"session": "new-cookie"})
    monkeypatch.setattr(agent, "login", lambda *_args: {"success": True, "cookies": cookies})
    monkeypatch.setattr(agent, "get_health", lambda: {})
    replace = MagicMock(side_effect=OSError("simulated write failure"))
    monkeypatch.setattr(agent_mod.os, "replace", replace)
    save = MagicMock(return_value=keyring_ok)
    forget = MagicMock(return_value=keyring_ok)
    monkeypatch.setattr(agent_mod, "save_credentials", save)
    monkeypatch.setattr(agent_mod, "delete_credentials", forget)
    gui.remember_var.get.return_value = remember

    gui.do_login()

    assert gui.logged_in and gui._stream_poll_active
    assert agent.api_base == agent.config["api_base"] == url
    assert agent.session.cookies.get("session") == "new-cookie"
    replace.assert_called_once()
    assert config_path.read_bytes() == original_file
    assert agent_mod.load_agent_config() == previous
    assert list(tmp_path.iterdir()) == [config_path]
    gui.show_main_frame.assert_called_once()
    warning = gui._show_status.call_args.args[0]
    assert "Bağlantı ayarları kaydedilemedi." in warning
    assert gui._show_status.call_args.kwargs["error"] is True
    if remember:
        save.assert_called_once_with(url, "admin", "secret")
        forget.assert_not_called()
    else:
        forget.assert_called_once_with(url)
        save.assert_not_called()
    if not keyring_ok:
        assert "Parola sistem kasasından silinemedi." in warning
    agent.close()


def test_stale_auto_rejection_keeps_new_manual_credentials_at_same_endpoint(monkeypatch):
    agent_mod = _import_agent()
    gui = _make_gui(agent_mod)
    gui.clear_frame = MagicMock()
    gui.show_login_frame = MagicMock()
    monkeypatch.setattr(agent_mod, "tk", MagicMock())
    monkeypatch.setattr(agent_mod, "get_icon", lambda *args, **kwargs: None)
    url = gui.agent.api_base
    saved = {url: ("old-user", "old-input")}
    monkeypatch.setattr(agent_mod, "get_credentials", saved.get)

    def save(endpoint, username, password):
        saved[endpoint] = (username, password)
        return True

    monkeypatch.setattr(agent_mod, "save_credentials", save)
    forget = MagicMock(side_effect=saved.pop)
    monkeypatch.setattr(agent_mod, "delete_credentials", forget)
    cookies = {"session": "new-cookie"}
    gui.agent.login.side_effect = [
        {"success": False, "error": "invalid_credentials"},
        {"success": True, "cookies": cookies},
    ]
    submit = gui._submit_network_job = MagicMock()

    gui._try_auto_login()
    auto = submit.call_args
    old_result = auto.args[0]()
    gui.username_entry.get.return_value = "new-user"
    gui.password_entry.get.return_value = "new-input"
    gui.do_login()
    manual = submit.call_args
    manual.kwargs["on_success"](manual.args[0]())
    assert saved[url] == ("new-user", "new-input")
    auto.kwargs["on_success"](old_result)

    assert [call.args for call in gui.agent.login.call_args_list] == [
        (url, "old-user", "old-input"), (url, "new-user", "new-input")
    ]
    assert saved[url] == ("new-user", "new-input")
    assert gui.logged_in
    gui.agent.activate_login.assert_called_once_with(url, cookies)
    forget.assert_not_called()
    gui.show_login_frame.assert_not_called()
