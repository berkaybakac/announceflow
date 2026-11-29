#!/usr/bin/env python3
"""Reset AnnounceFlow admin credentials from the server shell."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from getpass import getpass
from secrets import token_hex
from pathlib import Path
from typing import Any

from werkzeug.security import generate_password_hash


PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Support direct execution from the installation directory.
sys.path.insert(0, str(PROJECT_ROOT))
from services.admin_credentials import (  # noqa: E402 (standalone CLI)
    MIN_PASSWORD_LENGTH, password_matches, validate_new_admin_password, validate_password,
)

DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.json"
DEFAULT_ENV_PATH = PROJECT_ROOT / ".env"
ADMIN_OVERRIDE_ENV_KEYS = (
    "ANNOUNCEFLOW_ADMIN_USERNAME",
    "ADMIN_USERNAME",
    "ANNOUNCEFLOW_ADMIN_PASSWORD",
    "ADMIN_PASSWORD",
)


def _load_config(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        return {}

    with config_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, dict):
        raise ValueError(f"{config_path} must contain a JSON object")

    return data


def _atomic_write_json(config_path: Path, data: dict[str, Any]) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{config_path.name}.", suffix=".tmp", dir=str(config_path.parent)
    )
    temp_path = Path(temp_name)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
            f.write("\n")
        os.replace(temp_path, config_path)
    except Exception:
        try:
            temp_path.unlink(missing_ok=True)
        finally:
            raise


def _env_file_admin_overrides(env_path: Path) -> tuple[str, ...]:
    if not env_path.exists():
        return ()

    keys: list[str] = []
    with env_path.open("r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue

            key = line.split("=", 1)[0].strip()
            if key in ADMIN_OVERRIDE_ENV_KEYS:
                keys.append(key)

    return tuple(keys)


def _process_admin_overrides() -> tuple[str, ...]:
    return tuple(
        key
        for key in ADMIN_OVERRIDE_ENV_KEYS
        if isinstance(os.environ.get(key), str) and os.environ[key].strip()
    )


def reset_admin_password(config_path: Path, username: str, password: str, *, recovery: bool = False) -> str:
    username = username.strip()
    if not username:
        raise ValueError("username cannot be empty")

    config = _load_config(config_path)
    if recovery:
        validate_password(password)
        if password_matches(password, config.get("admin_password")):
            raise ValueError("Choose a separate, installation-specific recovery password.")
        prefix = "admin_recovery"
        config["admin_recovery_enabled"] = True
    else:
        validate_new_admin_password(password, config)
        prefix = "admin"

    password_hash = generate_password_hash(password)
    config[f"{prefix}_username"] = username
    config[f"{prefix}_password"] = password_hash
    config["credential_generation"] = token_hex(16)
    _atomic_write_json(config_path, config)
    return password_hash


def _prompt_password(account: str) -> str:
    while True:
        password = getpass(f"New {account} password: ")
        confirm = getpass(f"Repeat new {account} password: ")

        if password != confirm:
            print("Passwords do not match.", file=sys.stderr)
            continue

        if len(password) < MIN_PASSWORD_LENGTH:
            print(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.", file=sys.stderr)
            continue

        return password


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Reset the AnnounceFlow web panel admin username/password."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"config.json path (default: {DEFAULT_CONFIG_PATH})",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=DEFAULT_ENV_PATH,
        help=f".env path to inspect for admin overrides (default: {DEFAULT_ENV_PATH})",
    )
    parser.add_argument("--recovery", action="store_true", help="provision and enable separate panel recovery credentials")
    parser.add_argument("--username", default="admin", help="new admin username")
    parser.add_argument(
        "--password",
        default=None,
        help="new admin password; omit to enter it without echo",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    account = "recovery" if args.recovery else "admin"
    password = args.password if args.password is not None else _prompt_password(account)

    try:
        reset_admin_password(args.config, args.username, password, recovery=args.recovery)
    except Exception as exc:
        print(f"{account.capitalize()} credential reset failed: {exc}", file=sys.stderr)
        return 1

    print(f"{account.capitalize()} credentials reset in {args.config}")
    print(f"Username: {args.username.strip()}")
    print("Password: set to the supplied value")
    print("Restart required: sudo systemctl restart announceflow")

    override_keys = sorted(
        set(_env_file_admin_overrides(args.env_file)) | set(_process_admin_overrides())
    )
    if override_keys:
        print(
            "WARNING: admin credential environment override detected: "
            + ", ".join(override_keys),
            file=sys.stderr,
        )
        print(
            "Update/remove those overrides too, otherwise they can replace config.json after restart.",
            file=sys.stderr,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
