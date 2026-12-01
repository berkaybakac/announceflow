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


@pytest.mark.parametrize("failed_transfer", ["", "logs", "metadata", "snapshot"])
def test_dump_publishes_each_complete_run_and_cleans_up_on_failure(tmp_path, tools, failed_transfer):
    binaries, env = tools
    remote_root = tmp_path / "remote"
    remote_app = remote_root / "announceflow"
    (remote_app / "logs").mkdir(parents=True)
    events = remote_app / "logs/events.jsonl"
    events.write_text("first run\n")
    rotation = remote_app / "announceflow.log.1"
    rotation.write_text("old rotation\n")
    stamp = remote_app / "release_stamp.json"
    stamp.write_text("{}\n")
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    remote_db = remote_app / "announceflow.db"
    with sqlite3.connect(remote_db) as connection:
        connection.execute("CREATE TABLE marker(value INTEGER)")
        connection.execute("INSERT INTO marker VALUES (1)")
    # Keep both runs on the same timestamp, independent of when the test runs.
    executable(binaries, "date", 'echo 20261201T120000Z')
    executable(binaries, "rsync", '''
dest="${!#}"
case "${@: -2:1}" in
    *:announceflow/logs/)
        cp "$REMOTE_ROOT/announceflow/logs/events.jsonl" "$dest"
        [[ "$FAIL_STAGE" != logs ]]
        ;;
    *:announceflow/)
        for file in "$REMOTE_ROOT/announceflow/"{announceflow.log*,release_stamp.json}; do
            if [[ -f "$file" ]]; then cp "$file" "$dest"; fi
        done
        [[ "$FAIL_STAGE" != metadata ]]
        ;;
    *) exit 2 ;;
esac
''')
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
    if [[ "$FAIL_STAGE" == snapshot ]]; then
        printf 'incomplete snapshot'
        exit 1
    fi
fi
exec /bin/cat "$@"
''')
    env.update(REMOTE_ROOT=str(remote_root), SNAPSHOTS=str(snapshots))
    output = tmp_path / "output"
    command = ["bash", str(ROOT / "scripts/pull_dump.sh"), "host.example", str(output)]

    def collect(failure):
        return subprocess.run(command, cwd=tmp_path, env={**env, "FAIL_STAGE": failure},
                              capture_output=True, text=True, timeout=15)

    first = collect("")
    assert first.returncode == 0, first.stderr
    first_dir, = output.iterdir()
    assert f"Done: {first_dir} " in first.stdout
    assert list(snapshots.iterdir()) == []

    events.write_text("second run\n")
    rotation.unlink()
    stamp.unlink()
    with sqlite3.connect(remote_db) as connection:
        connection.execute("UPDATE marker SET value = 2")

    second = collect(failed_transfer)
    assert list(snapshots.iterdir()) == []
    assert (first_dir / "logs/events.jsonl").read_text() == "first run\n"
    assert (first_dir / rotation.name).read_text() == "old rotation\n"
    assert (first_dir / stamp.name).read_text() == "{}\n"

    def read_marker(dump_dir):
        db_path = dump_dir / "announceflow.db"
        assert db_path.stat().st_mode & 0o077 == 0
        with sqlite3.connect(db_path) as conn:
            return conn.execute("SELECT value FROM marker").fetchone()[0]

    assert read_marker(first_dir) == 1
    if failed_transfer:
        assert second.returncode != 0
        assert "Done:" not in second.stdout
        assert list(output.iterdir()) == [first_dir]
    else:
        assert second.returncode == 0, second.stderr
        second_dir, = set(output.iterdir()) - {first_dir}
        assert f"Done: {second_dir} " in second.stdout
        assert {item.name for item in second_dir.iterdir()} == {"logs", "announceflow.db"}
        assert (second_dir / "logs/events.jsonl").read_text() == "second run\n"
        assert read_marker(second_dir) == 2
