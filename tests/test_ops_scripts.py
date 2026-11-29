"""Exercise the deployment and dump scripts against disposable local stand-ins."""
import json
import os
import sqlite3
import subprocess
import time
import urllib.request
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def executable(directory, name, body):
    path = directory / name
    path.write_text("#!/bin/bash\nset -eu\n" + body)
    path.chmod(0o700)


@pytest.fixture
def tools(tmp_path):
    binaries = tmp_path / "bin"
    binaries.mkdir()
    for name in ("rsync", "scp"):
        executable(binaries, name, "exit 0")
    return binaries, {
        **os.environ, "PATH": f"{binaries}:{os.environ['PATH']}", "PI_USER": "operator",
        "DEPLOY_PROFILE": "clean-delivery", "TARGET_DIR": str(tmp_path / "target"),
        "CAPTURE": str(tmp_path / "captured"), "DEPLOY_INSTALL_SYSTEM_DEPS": "0",
    }


def deploy(tmp_path, env, host="host.example"):
    return subprocess.run(["bash", str(ROOT / "deploy.sh"), host], cwd=tmp_path,
                          env=env, capture_output=True, timeout=15)


@pytest.mark.parametrize("user,host", [("bad user", "host.example"), ("operator", "-host")])
def test_deploy_rejects_invalid_destination_before_ssh(tmp_path, tools, user, host):
    binaries, env = tools
    executable(binaries, "ssh", 'touch "$CAPTURE"; exit 1')
    result = deploy(tmp_path, {**env, "PI_USER": user}, host)
    assert result.returncode != 0
    assert not Path(env["CAPTURE"]).exists()


@pytest.fixture
def remote(tmp_path, tools):
    binaries, env = tools
    root = Path(env["TARGET_DIR"])
    root.mkdir()
    for name in ("library.db", "library.db-wal", "library.db-shm", "library.db-journal",
                 "prayer_times_cache.json", "cities_districts_cache.json", "prayer_times_cache.json.corrupt.old", "config.json"):
        (root / name).touch()
    executable(binaries, "ssh", '''
cmd="${!#}"
case "$cmd" in
    *'printf "%s/announceflow"'*) echo "$TARGET_DIR" ;;
    *'find '*'/media -mindepth'*) bash -c "$cmd" ;;
    *'/api/health'*) echo "$cmd" > "$CAPTURE" ;;
esac
''')
    executable(binaries, "systemctl", 'echo loaded')
    executable(binaries, "sudo", '''
[[ "$*" == "-n systemctl stop announceflow.service" ]]
[[ -f "$TARGET_DIR/library.db" ]]
exit "${STOP_STATUS:-0}"
''')
    return root, env


def test_clean_delivery_preserves_files_when_stop_fails(tmp_path, remote):
    root, env = remote
    result = deploy(tmp_path, {**env, "STOP_STATUS": "1"})
    assert result.returncode != 0
    assert (root / "library.db").exists() and (root / "library.db-wal").exists()


def test_clean_delivery_erases_sidecars_and_caches_after_stop(tmp_path, remote):
    root, env = remote
    assert deploy(tmp_path, env).returncode == 0
    assert {p.name for p in root.iterdir() if p.is_file()} == {"config.json"}
    assert (root / "media" / ".gitkeep").exists()


@pytest.mark.parametrize("scheduler,exit_code", [(None, 0), ({"running": True}, 0), ({"running": False}, 1)])
def test_deploy_probe_checks_reported_scheduler(tmp_path, remote, monkeypatch, scheduler, exit_code):
    _, env = remote
    # Capture the actual remote command without running it on a host.
    assert deploy(tmp_path, {**env, "DEPLOY_PROFILE": "standard"}).returncode == 0
    command = Path(env["CAPTURE"]).read_text()
    probe = command.split("<< 'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
    health = {"status": "ok"}
    if scheduler is not None:
        health["scheduler"] = scheduler

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self):
            return json.dumps(health).encode()

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: Response())
    monkeypatch.setattr(time, "sleep", lambda _: None)
    with pytest.raises(SystemExit) as outcome:
        exec(compile(probe, "deployment readiness probe", "exec"), {})
    assert outcome.value.code == exit_code


@pytest.mark.parametrize("transfer_fails", [False, True])
def test_dump_snapshot_is_private_and_removed_on_exit(tmp_path, tools, transfer_fails):
    binaries, env = tools
    remote_root = tmp_path / "remote"
    (remote_root / "announceflow").mkdir(parents=True)
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    with sqlite3.connect(remote_root / "announceflow" / "announceflow.db") as connection:
        connection.execute("CREATE TABLE marker(value INTEGER)")
    executable(binaries, "ssh", 'cd "$REMOTE_ROOT"; bash -c "${!#}"')
    # Redirect remote mktemp to the fixture (preserving its actual file mode).
    executable(binaries, "mktemp", '''
case "$1" in
    /tmp/*) exec /usr/bin/mktemp "$SNAPSHOTS/file.XXXXXX" ;;
    *) exec /usr/bin/mktemp "$@" ;;
esac
''')
    executable(binaries, "cat", '''
if [[ "$1" == "$SNAPSHOTS/"* ]]; then
    python3 -c 'import os, sys; assert os.stat(sys.argv[1]).st_mode & 0o077 == 0' "$1"
    [[ "$FAIL" == 0 ]] || exit 1
fi
exec /bin/cat "$@"
''')
    env.update(REMOTE_ROOT=str(remote_root), SNAPSHOTS=str(snapshots), FAIL=str(int(transfer_fails)))
    result = subprocess.run(["bash", str(ROOT / "scripts/pull_dump.sh"), "host.example",
                             str(tmp_path / "output")], cwd=tmp_path, env=env, capture_output=True, timeout=15)
    assert (result.returncode != 0) == transfer_fails
    assert list(snapshots.iterdir()) == []
    dest = next((tmp_path / "output").iterdir())
    assert not list(dest.glob(".snapshot.*"))
    db_path = dest / "announceflow.db"
    assert db_path.exists() != transfer_fails
    if db_path.exists():
        assert db_path.stat().st_mode & 0o077 == 0
        with sqlite3.connect(db_path) as conn:
            assert conn.execute("SELECT count(*) FROM marker").fetchone() == (0,)
