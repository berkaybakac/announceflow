import os
import sys

import pytest


_AGENT_DIR = os.path.join(os.path.dirname(__file__), "..", "agent")


@pytest.fixture
def agent_mod():
    sys.path.insert(0, _AGENT_DIR)
    import agent as _agent_mod

    yield _agent_mod

    for key in list(sys.modules.keys()):
        if key == "agent" or key.startswith("agent."):
            del sys.modules[key]
    while _AGENT_DIR in sys.path:
        sys.path.remove(_AGENT_DIR)


class _FakeResp:
    def __init__(self, payload):
        self.ok = True
        self._payload = payload

    def json(self):
        return self._payload


def test_discover_server_filters_by_expected_instance(agent_mod, monkeypatch):
    open_hosts = {"192.0.2.42", "192.0.2.43"}

    class _FakeSocket:
        def __init__(self, *_args, **_kwargs):
            self._kind = _args[1] if len(_args) > 1 else None

        def connect(self, _addr):
            return None

        def getsockname(self):
            return ("192.0.2.10", 0)

        def close(self):
            return None

        def settimeout(self, _timeout):
            return None

        def connect_ex(self, addr):
            return 0 if addr[0] in open_hosts else 1

    def _fake_get(url, timeout):
        if "192.0.2.42" in url:
            return _FakeResp(
                {
                    "status": "ok",
                    "player": {},
                    "identity": {"instance_id": "inst-a", "site_name": "Site A"},
                }
            )
        if "192.0.2.43" in url:
            return _FakeResp(
                {
                    "status": "ok",
                    "player": {},
                    "identity": {"instance_id": "inst-b", "site_name": "Site B"},
                }
            )
        return _FakeResp({"status": "ok", "player": {}})

    monkeypatch.setattr(agent_mod.socket, "socket", _FakeSocket)
    monkeypatch.setattr(agent_mod.requests, "get", _fake_get)

    agent = agent_mod.AnnounceFlowAgent()
    found = agent.discover_server(expected_instance_id="inst-b")

    assert isinstance(found, dict)
    assert found["url"] == "http://192.0.2.43:5001"
    assert found["instance_id"] == "inst-b"


def test_discover_server_returns_none_when_identity_mismatch(agent_mod, monkeypatch):
    open_hosts = {"192.0.2.42"}

    class _FakeSocket:
        def __init__(self, *_args, **_kwargs):
            pass

        def connect(self, _addr):
            return None

        def getsockname(self):
            return ("192.0.2.10", 0)

        def close(self):
            return None

        def settimeout(self, _timeout):
            return None

        def connect_ex(self, addr):
            return 0 if addr[0] in open_hosts else 1

    def _fake_get(_url, timeout):
        return _FakeResp(
            {
                "status": "ok",
                "player": {},
                "identity": {"instance_id": "inst-a", "site_name": "Site A"},
            }
        )

    monkeypatch.setattr(agent_mod.socket, "socket", _FakeSocket)
    monkeypatch.setattr(agent_mod.requests, "get", _fake_get)

    agent = agent_mod.AnnounceFlowAgent()
    found = agent.discover_server(expected_instance_id="inst-z")

    assert found is None


def test_host_ip_cache_prefers_host_profile(agent_mod, monkeypatch):
    monkeypatch.setattr(agent_mod, "save_agent_config", lambda cfg: True)
    agent = agent_mod.AnnounceFlowAgent()
    agent.config = {}

    agent.remember_successful_connection(
        configured_url="http://speaker.example:5001",
        resolved_url="http://192.0.2.50:5001",
        identity={"instance_id": "inst-1", "site_name": "Site 1"},
    )

    cached = agent.get_cached_ip_url("http://speaker.example:5001")
    assert cached == "http://192.0.2.50:5001"
    assert agent.config.get("expected_instance_id") == "inst-1"
    assert agent.config.get("expected_site_name") == "Site 1"


def test_device_id_path_uses_active_runtime_dir(agent_mod, monkeypatch, tmp_path):
    active_runtime = tmp_path / "active_runtime"
    stale_runtime = tmp_path / "stale_runtime"
    active_runtime.mkdir()
    stale_runtime.mkdir()

    # Even if module-level constants point elsewhere, env-selected runtime must win.
    monkeypatch.setenv("ANNOUNCEFLOW_AGENT_RUNTIME_DIR", str(active_runtime))
    monkeypatch.setattr(agent_mod, "AGENT_RUNTIME_DIR", str(stale_runtime), raising=False)
    monkeypatch.setattr(
        agent_mod,
        "AGENT_DEVICE_ID_FILE",
        str(stale_runtime / "device_id.txt"),
        raising=False,
    )

    device_id = agent_mod._load_or_create_device_id()
    active_file = active_runtime / "device_id.txt"
    stale_file = stale_runtime / "device_id.txt"

    assert active_file.exists()
    assert active_file.read_text(encoding="utf-8").strip() == device_id
    assert not stale_file.exists()


def test_old_agent_settings_survive_first_local_save(agent_mod, tmp_path, monkeypatch):
    import json

    monkeypatch.chdir(tmp_path)
    legacy = tmp_path / "agent_config.json"
    old = {"api_base": "http://speaker.example:5001", "expected_instance_id": "site-id"}
    legacy.write_text(json.dumps(old))
    assert agent_mod.load_agent_config() == old
    updated = {**old, "device_name": "desk"}
    agent_mod.save_agent_config(updated)
    assert agent_mod.load_agent_config() == updated
    assert json.loads(legacy.read_text()) == old
