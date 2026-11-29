"""
Centralized configuration management.
Features:
- Singleton pattern
- Fallback to defaults
- Atomic write (temp file + rename)
- Backward compatible with existing config.json
"""
import json
import os
import tempfile
import threading
import logging
from typing import Any, Optional

from services.admin_credentials import credential_version

logger = logging.getLogger(__name__)

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DOTENV_PATH = os.path.join(_PROJECT_ROOT, ".env")
_DOTENV_LOADED = False

# Default values (fallback if key missing)
DEFAULTS = {
    "admin_recovery_enabled": False,
    "database_path": "announceflow.db",
    "media_folder": "media",
    "max_content_length": 200 * 1024 * 1024,
    "web_port": 5001,
    "scheduler_interval_seconds": 10,
    "working_hours_enabled": False,
    "working_hours_start": "09:00",
    "working_hours_end": "22:00",
    "prayer_times_enabled": False,
    "prayer_times_city": "Istanbul",
    "prayer_times_district": "Istanbul",
    "prayer_times_fail_safe_on_unknown": False,
    "announcement_queue_gap_seconds": 10,
    "announcement_queue_max_delay_seconds": 900,
    # Future: device_id, mode, central_server
}


class ConfigService:
    _write_lock = threading.RLock()
    _instance = None
    _config_path = None
    _config = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def _ensure_loaded(self):
        """Load on first access or after a local provisioning tool replaces the file."""
        load_dotenv_if_present()

        # Find config.json relative to project root
        self._config_path = os.path.join(_PROJECT_ROOT, "config.json")

        try:
            stat = os.stat(self._config_path)
            revision = (stat.st_ino, stat.st_mtime_ns)
        except FileNotFoundError:
            revision = None
        if self._initialized and self._revision == revision:
            return
        self._revision = revision
        self._config = dict(DEFAULTS)  # Start with defaults

        if os.path.exists(self._config_path):
            try:
                with open(self._config_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    self._config.update(loaded)  # Override defaults
                logger.info(f"Config loaded from {self._config_path}")
            except (json.JSONDecodeError, IOError) as e:
                logger.error(f"Config load failed, using defaults: {e}")
        else:
            logger.warning(f"Config not found at {self._config_path}, using defaults")

        self._disk_config = self._config.copy()
        self._apply_env_overrides()
        # Older installations could set only the password and inherit this account name.
        if self._config.get("admin_password") and "admin_username" not in self._config:
            self._config["admin_username"] = "admin"

        self._initialized = True

    def _apply_env_overrides(self):
        """Apply optional environment variable overrides to runtime config."""
        env_media_folder = _first_non_empty_env("ANNOUNCEFLOW_MEDIA_FOLDER")
        if env_media_folder:
            self._config["media_folder"] = env_media_folder

        env_port = _coerce_int(
            os.environ.get("ANNOUNCEFLOW_WEB_PORT"), min_value=1, max_value=65535
        )
        if env_port is not None:
            self._config["web_port"] = env_port

        env_scheduler_interval = _coerce_int(
            os.environ.get("ANNOUNCEFLOW_SCHEDULER_INTERVAL_SECONDS"), min_value=1
        )
        if env_scheduler_interval is not None:
            self._config["scheduler_interval_seconds"] = env_scheduler_interval

        env_admin_user = _first_non_empty_env(
            "ANNOUNCEFLOW_ADMIN_USERNAME", "ADMIN_USERNAME"
        )
        if env_admin_user:
            self._config["admin_username"] = env_admin_user

        env_admin_pass = _first_non_empty_env(
            "ANNOUNCEFLOW_ADMIN_PASSWORD", "ADMIN_PASSWORD"
        )
        if env_admin_pass:
            self._config["admin_password"] = env_admin_pass

    def get(self, key: str, default: Any = None) -> Any:
        """Get config value with fallback."""
        return self.get_all().get(key, default)

    def set(self, key: str, value: Any) -> bool:
        """Set config value with atomic write."""
        return self.update_all({key: value})

    def get_all(self) -> dict:
        """Get all config values."""
        with self._write_lock:
            self._ensure_loaded()
            return dict(self._config)

    def update_all(self, config_dict: dict, expected_version=None) -> bool:
        """Update multiple config values at once with atomic write."""
        with self._write_lock:
            self._ensure_loaded()
            if expected_version is not None and credential_version(self._config) != expected_version:
                return False
            # Persist only explicit edits, keeping environment overrides in memory.
            # Older callers may pass an entire load_config() snapshot.
            edits = {k: v for k, v in config_dict.items() if k not in self._config or self._config[k] != v}
            updated = {**self._disk_config, **edits}
            if not self._save(updated):
                return False
            self._disk_config = updated
            self._config.update(edits)
            return True

    def _save(self, updated: dict) -> bool:
        """Atomic write: write to temp file, then rename."""
        if not self._config_path:
            return False

        temp_path = None
        try:
            # Write to temp file in same directory (for atomic rename)
            dir_name = os.path.dirname(self._config_path)
            fd, temp_path = tempfile.mkstemp(dir=dir_name, suffix=".tmp")

            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(updated, f, indent=4, ensure_ascii=False)
                f.flush()
                stat = os.fstat(f.fileno())

            # Atomic rename (POSIX) or replace (Windows)
            os.replace(temp_path, self._config_path)
            self._revision = (stat.st_ino, stat.st_mtime_ns)
            logger.info(f"Config saved to {self._config_path}")
            return True

        except (IOError, OSError) as e:
            logger.error(f"Config save failed: {e}")
            # Clean up temp file if exists
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass
            return False

    def reload(self):
        """Force reload from disk."""
        with self._write_lock:
            self._initialized = False
            self._ensure_loaded()


def get_config() -> ConfigService:
    """Get singleton config instance."""
    return ConfigService()


# For backward compatibility: allow direct function calls
def load_config() -> dict:
    """Legacy function - returns config as dict."""
    return get_config().get_all()


def save_config(config_dict: dict) -> bool:
    """Legacy function - saves entire config dict with atomic write."""
    return get_config().update_all(config_dict)


def _coerce_int(
    raw_value: Any, min_value: Optional[int] = None, max_value: Optional[int] = None
) -> Optional[int]:
    """Coerce value to int and optionally validate bounds."""
    if raw_value is None:
        return None
    try:
        value = int(str(raw_value).strip())
    except (TypeError, ValueError):
        return None
    if min_value is not None and value < min_value:
        return None
    if max_value is not None and value > max_value:
        return None
    return value


def _first_non_empty_env(*keys: str) -> str:
    """Return first non-empty environment variable value for given keys."""
    for key in keys:
        value = os.environ.get(key, "")
        if isinstance(value, str):
            value = value.strip()
            if value:
                return value
    return ""


def load_dotenv_if_present(path: str = _DOTENV_PATH) -> None:
    """Load key=value pairs from .env once (without overriding real env)."""
    global _DOTENV_LOADED
    if _DOTENV_LOADED:
        return

    if not os.path.exists(path):
        _DOTENV_LOADED = True
        return

    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                if not key:
                    continue
                value = value.strip()
                if (value.startswith('"') and value.endswith('"')) or (
                    value.startswith("'") and value.endswith("'")
                ):
                    value = value[1:-1]
                os.environ.setdefault(key, value)
    except OSError as e:
        logger.warning(f".env load failed: {e}")

    _DOTENV_LOADED = True
