"""Panel credential validation shared by login, settings and shell provisioning."""
import json
from hashlib import sha256
from hmac import compare_digest

from werkzeug.security import check_password_hash


# Deny fingerprints of passwords distributed by previous releases, including
# the sample config. These are never compared to grant authentication.
_RETIRED_PASSWORD_DIGESTS = frozenset({
    "240be518fabd2724ddb6f04eeb1da5967448d7e831c08c8fa822809f74c720a9",
    "ee4f418b4b9f9d633a52ddc095dc7ccfdfce9157ab3f117ba8be364895f547a3",
})


def is_installation_password(value):
    return (
        isinstance(value, str)
        and bool(value.strip())
        and sha256(value.encode()).hexdigest() not in _RETIRED_PASSWORD_DIGESTS
    )


def password_matches(password, stored):
    """Match a supplied password to an existing Werkzeug hash or legacy plaintext."""
    if not isinstance(stored, str) or not stored or not password:
        return False
    if stored.startswith(("pbkdf2:", "scrypt:")):
        try:
            return check_password_hash(stored, password)
        except ValueError:
            return False
    return compare_digest(stored.encode(), password.encode())


MIN_PASSWORD_LENGTH = 8


def credential_version(config):
    """Bind session signatures to the generation and effective installation credentials."""
    values = [config.get(key) for key in (
        "credential_generation", "admin_username", "admin_password",
        "admin_recovery_enabled", "admin_recovery_username", "admin_recovery_password",
    )]
    return sha256(json.dumps(values).encode()).hexdigest()


def validate_password(password):
    if not is_installation_password(password) or len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Choose an installation-specific password of at least {MIN_PASSWORD_LENGTH} characters.")


def validate_new_admin_password(password, config):
    validate_password(password)
    if password_matches(password, config.get("admin_recovery_password")):
        raise ValueError("Choose different passwords for admin and recovery.")
