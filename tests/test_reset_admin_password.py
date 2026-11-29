import json
from secrets import token_urlsafe

import pytest
from werkzeug.security import check_password_hash

from scripts.reset_admin_password import (
    _env_file_admin_overrides,
    reset_admin_password,
)


def test_reset_admin_password_updates_existing_config(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "volume": 80,
                "admin_username": "old-admin",
                "admin_password": token_urlsafe(),
            }
        ),
        encoding="utf-8",
    )

    password = token_urlsafe()
    reset_admin_password(config_path, "operator", password)

    config = json.loads(config_path.read_text(encoding="utf-8"))
    assert config["volume"] == 80
    assert config["admin_username"] == "operator"
    assert config["admin_password"] != password
    assert check_password_hash(config["admin_password"], password)


def test_reset_admin_password_creates_missing_config(tmp_path):
    config_path = tmp_path / "config.json"

    password = token_urlsafe()
    reset_admin_password(config_path, "operator", password)

    config = json.loads(config_path.read_text(encoding="utf-8"))
    assert config["admin_username"] == "operator"
    assert check_password_hash(config["admin_password"], password)


def test_env_file_admin_overrides_ignores_comments(tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_text(
        "\n".join(
            [
                "# ANNOUNCEFLOW_ADMIN_PASSWORD=ignored",
                "FLASK_SECRET_KEY=secret",
                "ANNOUNCEFLOW_ADMIN_USERNAME=admin",
                "ADMIN_PASSWORD=override",
            ]
        ),
        encoding="utf-8",
    )

    assert _env_file_admin_overrides(env_path) == (
        "ANNOUNCEFLOW_ADMIN_USERNAME",
        "ADMIN_PASSWORD",
    )


@pytest.mark.parametrize("password", ["", "      "])
def test_invalid_password_leaves_missing_config_absent(tmp_path, password):
    path = tmp_path / "config.json"
    with pytest.raises(ValueError):
        reset_admin_password(path, "operator", password)
    assert not path.exists()


def test_invalid_existing_config_is_preserved(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{")
    with pytest.raises(ValueError):
        reset_admin_password(path, "operator", token_urlsafe())
    assert path.read_text() == "{"
