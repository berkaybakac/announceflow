"""Pytest session defaults for runtime/log isolation."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path


_RUNTIME_ROOT = Path(tempfile.gettempdir()) / f"announceflow_pytest_runtime_{os.getpid()}"
_LOG_DIR = _RUNTIME_ROOT / "logs"
_AGENT_RUNTIME = _RUNTIME_ROOT / "agent_runtime"

# Clean previous leftovers from same PID and create fresh dirs.
shutil.rmtree(_RUNTIME_ROOT, ignore_errors=True)
_LOG_DIR.mkdir(parents=True, exist_ok=True)
_AGENT_RUNTIME.mkdir(parents=True, exist_ok=True)

# Keep tests away from production/dev runtime logs.
os.environ["ANNOUNCEFLOW_LOG_DIR"] = str(_LOG_DIR)
os.environ["ANNOUNCEFLOW_EVENT_LOG_FILE"] = str(_LOG_DIR / "events.jsonl")
os.environ["ANNOUNCEFLOW_APP_LOG_FILE"] = str(_RUNTIME_ROOT / "announceflow.log")
os.environ["ANNOUNCEFLOW_AGENT_RUNTIME_DIR"] = str(_AGENT_RUNTIME)

# Point the database package at a session-scoped temp DB before anything
# touches it. `database.DATABASE_PATH` defaults to the relative
# "announceflow.db", i.e. the real dev DB in the repo root, and the repository
# singletons capture that path at import time — so both must be swapped.
# Tests that swap in their own DB save/restore whatever is current, so they
# now restore back to this temp DB instead of the dev one.
import pytest  # noqa: E402

from services import config_service  # noqa: E402
import database  # noqa: E402
from database.media_repository import MediaRepository  # noqa: E402
from database.playback_repository import PlaybackRepository  # noqa: E402
from database.schedule_repository import ScheduleRepository  # noqa: E402
from database.usage_repository import UsageRepository  # noqa: E402


# Web routes and startup may write identity, credentials and settings.
# Keep those writes and dotenv reads away from the developer installation.
config_service._PROJECT_ROOT = str(_RUNTIME_ROOT)
config_service._DOTENV_LOADED = True


def point_database_at(path: str) -> None:
    """Repoint `database` module globals and repository singletons at `path`."""
    database.DATABASE_PATH = path
    database._media_repo = MediaRepository(path)
    database._schedule_repo = ScheduleRepository(path)
    database._playback_repo = PlaybackRepository(path)
    database._usage_repo = UsageRepository(path)


_SESSION_DB_PATH = str(_RUNTIME_ROOT / "announceflow_test.db")
point_database_at(_SESSION_DB_PATH)

# Several tests assume the schema already exists (matching how main.py always
# calls this on real boot) instead of isolating their own DB.
database.init_database()


import time  # noqa: E402

_REAL_MONOTONIC = time.monotonic
_LONG_UPTIME_SECONDS = 1_000_000.0


@pytest.fixture(autouse=True)
def _long_uptime_monotonic(monkeypatch):
    """Run every test as if the machine had been up for a long time.

    On Linux time.monotonic() is roughly uptime. Tests (and some code) build
    baselines like `time.monotonic() - 65` or treat 0.0 as "never"; on a
    freshly booted CI runner those go negative and tests fail at random. Production Pis run for weeks, so shift the clock by a
    constant: still monotonic, intervals unchanged. Nothing imports
    monotonic directly (`from time import ...`), so one patch covers all.
    """
    monkeypatch.setattr(time, "monotonic", lambda: _REAL_MONOTONIC() + _LONG_UPTIME_SECONDS)


@pytest.fixture
def repoint_db():
    """`point_database_at` for tests; combine with `temp_db` so it gets restored."""
    return point_database_at


@pytest.fixture
def temp_db(tmp_path):
    """Fresh, initialised DB for one test; restores the session DB afterwards."""
    saved = (
        database.DATABASE_PATH,
        database._media_repo,
        database._schedule_repo,
        database._playback_repo,
        database._usage_repo,
    )
    path = str(tmp_path / "announceflow.db")
    point_database_at(path)
    database.init_database()
    try:
        yield path
    finally:
        (
            database.DATABASE_PATH,
            database._media_repo,
            database._schedule_repo,
            database._playback_repo,
            database._usage_repo,
        ) = saved
