"""
AnnounceFlow - Credential Manager
Store remembered credentials in the OS keyring or in memory for this process.
"""
import json
from typing import Optional, Tuple
from urllib.parse import urlsplit

try:
    import keyring
    from keyring.errors import PasswordDeleteError
except Exception:
    keyring = None
    PasswordDeleteError = None

SERVICE_NAME = "AnnounceFlowAgent"
_session_credentials: dict[str, Optional[Tuple[str, str]]] = {}


def normalize_server_url(server_url: str) -> str:
    """Return a canonical HTTP(S) base URL with an explicit port."""
    if not isinstance(server_url, str):
        return ""
    url = server_url.strip().rstrip("/")
    if any(char.isspace() or char in "\\?#" for char in url):
        return ""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        return ""

    if (
        parsed.scheme not in {"http", "https"}
        or not host
        or parsed.username is not None
        or port == 0
    ):
        return ""
    if parsed.netloc.startswith("["):
        suffix = parsed.netloc.partition("]")[2]
        if ":" not in host or (suffix and not suffix.startswith(":")):
            return ""
        host = f"[{host}]"
    if port is None:
        port = 443 if parsed.scheme == "https" else 80
    return f"{parsed.scheme}://{host}:{port}{parsed.path}"


def save_credentials(server_url: str, username: str, password: str) -> bool:
    """Remember credentials. Return whether the OS keyring saved them."""
    account = normalize_server_url(server_url)
    if not account:
        return False
    if keyring is not None:
        try:
            credential_data = json.dumps({"username": username, "password": password})
            keyring.set_password(SERVICE_NAME, account, credential_data)
        except Exception:
            pass
        else:
            _session_credentials.pop(account, None)
            return True

    _session_credentials[account] = (username, password)
    return False


def get_credentials(server_url: str) -> Optional[Tuple[str, str]]:
    """Retrieve credentials for this URL, preferring any session-only change."""
    account = normalize_server_url(server_url)
    if account in _session_credentials:
        return _session_credentials[account]
    if not account or keyring is None:
        return None
    try:
        data = json.loads(keyring.get_password(SERVICE_NAME, account) or "{}")
    except Exception:
        return None
    if isinstance(data, dict):
        username, password = data.get("username"), data.get("password")
        if isinstance(username, str) and isinstance(password, str):
            return username, password
    return None


def delete_credentials(server_url: str) -> bool:
    """Forget session credentials and report whether keyring removal succeeded."""
    account = normalize_server_url(server_url)
    if not account:
        return False
    if keyring is not None:
        try:
            try:
                keyring.delete_password(SERVICE_NAME, account)
            except PasswordDeleteError:
                if keyring.get_password(SERVICE_NAME, account) is not None:
                    raise
        except Exception:
            pass
        else:
            _session_credentials.pop(account, None)
            return True

    # A failed keyring deletion must still take effect for this session.
    _session_credentials[account] = None
    return False
