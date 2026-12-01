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
    def __init__(self, payload, status_code=200):
        self.status_code = status_code
        self.ok = status_code < 400
        self._payload = payload

    def json(self):
        return self._payload


@pytest.fixture
def open_hosts(agent_mod, monkeypatch):
    hosts = set()

    class _FakeSocket:
        def connect(self, _addr):
            return None

        def getsockname(self):
            return ("192.0.2.10", 0)

        def close(self):
            return None

        def settimeout(self, _timeout):
            return None

        def connect_ex(self, addr):
            return 0 if addr[0] in hosts else 1

    monkeypatch.setattr(agent_mod.socket, "socket", lambda *_args: _FakeSocket())
    return hosts


def test_discover_server_filters_by_expected_instance(agent_mod, monkeypatch, open_hosts):
    open_hosts.update({"192.0.2.42", "192.0.2.43"})

    def _fake_get(url, timeout, allow_redirects=True):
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

    monkeypatch.setattr(agent_mod.requests, "get", _fake_get)

    agent = agent_mod.AnnounceFlowAgent()
    found = agent.discover_server(expected_instance_id="inst-b")

    assert isinstance(found, dict)
    assert found["url"] == "http://192.0.2.43:5001"
    assert found["instance_id"] == "inst-b"


def test_discover_server_returns_none_when_identity_mismatch(agent_mod, monkeypatch, open_hosts):
    open_hosts.add("192.0.2.42")

    def _fake_get(_url, timeout, allow_redirects=True):
        return _FakeResp(
            {
                "status": "ok",
                "player": {},
                "identity": {"instance_id": "inst-a", "site_name": "Site A"},
            }
        )

    monkeypatch.setattr(agent_mod.requests, "get", _fake_get)

    agent = agent_mod.AnnounceFlowAgent()
    found = agent.discover_server(expected_instance_id="inst-z")

    assert found is None


@pytest.mark.parametrize("status", [302, 201], ids=["redirect", "non-200"])
def test_discover_server_requires_direct_200_for_matching_identity(
    agent_mod, monkeypatch, open_hosts, status
):
    open_hosts.add("192.0.2.42")
    matching = {"player": {}, "identity": {"instance_id": "inst-b"}}
    candidate = "http://192.0.2.42:5001/api/health"
    matching_endpoint = "http://192.0.2.43:5001/api/health"
    probes = []

    def get(url, timeout, allow_redirects=True):
        probes.append((url, allow_redirects))
        if url == matching_endpoint:
            return _FakeResp(matching)
        if status == 302 and allow_redirects:
            return get(matching_endpoint, timeout)
        return _FakeResp(matching, status)

    monkeypatch.setattr(agent_mod.requests, "get", get)
    agent = agent_mod.AnnounceFlowAgent()

    assert agent.discover_server(expected_instance_id="inst-b") is None
    assert probes == [(candidate, False)]


@pytest.mark.parametrize("status", [200, 302, 201])
def test_health_for_identity_pinning_requires_direct_200(agent_mod, monkeypatch, status):
    agent = agent_mod.AnnounceFlowAgent()
    agent.api_base = "http://speaker.example:5001"
    matching = {"player": {}, "identity": {"instance_id": "inst-b"}}
    requests_made = []

    def request(*, method, url, timeout, allow_redirects=True):
        requests_made.append((method, url, allow_redirects))
        return _FakeResp(matching, 200 if status == 302 and allow_redirects else status)

    monkeypatch.setattr(agent_mod.requests, "request", request)

    assert agent.get_health() == (matching if status == 200 else {})
    assert requests_made == [("GET", f"{agent.api_base}/api/health", False)]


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
