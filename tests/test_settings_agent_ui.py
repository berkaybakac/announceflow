from datetime import datetime
from types import SimpleNamespace

import pytest

from services import config_service
from services.silence_policy import resolve_silence_policy
from web_panel import app


def _login(client):
    with client.session_transaction() as sess:
        sess["logged_in"] = True


def test_settings_requires_auth():
    app.config["TESTING"] = True
    client = app.test_client()

    resp = client.get("/settings", follow_redirects=False)

    assert resp.status_code in (301, 302)
    assert "/login" in resp.headers.get("Location", "")


def test_settings_shows_release_ref_when_available(monkeypatch):
    app.config["TESTING"] = True
    client = app.test_client()
    _login(client)

    monkeypatch.setattr(
        "web_panel.load_release_stamp",
        lambda _path: {
            "commit": "abc123",
            "commit_short": "abc123",
            "ref": "v2.0.1",
            "branch": "main",
            "deployed_at_utc": "2026-03-12T00:00:00Z",
        },
    )

    resp = client.get("/settings")

    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Sürüm v2.0.1" in html
    assert "Sürüm bilinmiyor" not in html


def test_settings_shows_release_unknown_fallback(monkeypatch):
    app.config["TESTING"] = True
    client = app.test_client()
    _login(client)

    monkeypatch.setattr(
        "web_panel.load_release_stamp",
        lambda _path: {
            "commit": "unknown",
            "commit_short": "unknown",
            "ref": "unknown",
            "branch": "unknown",
            "deployed_at_utc": "unknown",
        },
    )

    resp = client.get("/settings")

    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Sürüm bilinmiyor" in html


def test_settings_shows_agent_card_missing_state(monkeypatch):
    app.config["TESTING"] = True
    client = app.test_client()
    _login(client)
    import web_panel as wp

    real_isfile = wp.os.path.isfile

    def _isfile_override(path):
        if str(path).endswith("/agent/releases/AnnounceFlowAgent.exe"):
            return False
        return real_isfile(path)

    monkeypatch.setattr("web_panel.os.path.isfile", _isfile_override)

    resp = client.get("/settings")

    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Windows Agent" in html
    assert "Yok" in html
    assert 'href="/downloads/agent/latest"' not in html
    assert "Agent İndir" not in html
    assert "Bu sürümle uyumlu bir Windows Agent paketi hazırlanıp sunucuya yerleştirilmelidir." in html
    assert "Son Güncelleme" not in html
    assert "Teknik ekip Windows Agent uygulamasını buradan indirip kurabilir." not in html


def test_settings_shows_agent_card_available_state(monkeypatch):
    app.config["TESTING"] = True
    client = app.test_client()
    _login(client)
    import web_panel as wp

    real_isfile = wp.os.path.isfile
    real_stat = wp.os.stat

    def _isfile_override(path):
        if str(path).endswith("/agent/releases/AnnounceFlowAgent.exe"):
            return True
        return real_isfile(path)

    def _stat_override(path):
        if str(path).endswith("/agent/releases/AnnounceFlowAgent.exe"):
            return SimpleNamespace(st_size=7 * 1024 * 1024, st_mtime=1700000000)
        return real_stat(path)

    monkeypatch.setattr("web_panel.os.path.isfile", _isfile_override)
    monkeypatch.setattr(
        "web_panel.os.stat",
        _stat_override,
    )

    resp = client.get("/settings")

    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Windows Agent" in html
    assert "Hazır" in html
    assert "7.00 MB" in html
    assert 'href="/downloads/agent/latest"' in html
    assert "Agent İndir" in html
    assert "Bu sürümle uyumlu bir Windows Agent paketi" not in html
    assert "Son Güncelleme" not in html


@pytest.mark.parametrize("route,previous,submitted,policy,error", [
    (
        "working-hours",
        {"working_hours_enabled": True, "working_hours_start": "13:00", "working_hours_end": "18:00"},
        {"working_hours_enabled": "1", "working_hours_start": "09:00", "working_hours_end": "18:00"},
        "working_hours",
        "Çalışma saatleri ayarları kaydedilemedi.",
    ),
    (
        "prayer-times",
        {"prayer_times_enabled": True, "prayer_times_city": "Test City", "prayer_times_district": "Test District"},
        {"prayer_times_city": "", "prayer_times_district": ""},
        "prayer",
        "Ezan vakitleri ayarları kaydedilemedi.",
    ),
])
def test_failed_settings_write_shows_error_and_keeps_effective_policy(
    monkeypatch, tmp_path, route, previous, submitted, policy, error
):
    monkeypatch.setattr(config_service, "_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr("prayer_times.get_cities", lambda: [])
    monkeypatch.setattr("prayer_times.get_next_prayer_time", lambda *_args: None)
    assert config_service.save_config(previous)
    config_file = tmp_path / "config.json"
    original = config_file.read_bytes()
    real_replace = config_service.os.replace
    failed_writes = []

    def fail_config_replace(source, destination):
        if destination == str(config_file):
            failed_writes.append(destination)
            raise OSError("simulated configuration write failure")
        return real_replace(source, destination)

    monkeypatch.setattr(config_service.os, "replace", fail_config_replace)
    client = app.test_client()
    _login(client)
    resp = client.post(f"/api/settings/{route}", data=submitted, follow_redirects=True)

    assert resp.status_code == 200
    assert resp.request.path == "/settings"
    html = resp.get_data(as_text=True)
    assert error in html
    assert "ayarları güncellendi" not in html
    assert failed_writes == [str(config_file)]
    assert config_file.read_bytes() == original
    effective = config_service.load_config()
    assert {key: effective[key] for key in previous} == previous
    decision = resolve_silence_policy(
        effective,
        allow_network=False,
        fail_safe_on_unknown=False,
        now=datetime(2026, 1, 1, 12),
        prayer_times_provider=lambda *_args: ({"ogle": "12:00"}, "cache"),
    )
    assert decision["policy"] == policy
    assert decision["silence_active"] is True
