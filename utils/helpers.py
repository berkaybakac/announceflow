"""
AnnounceFlow Helpers
Reusable helper functions for routes.
"""
import functools
import secrets
from flask import jsonify, flash, redirect, request, url_for, session
import database as db
from services.admin_credentials import credential_version
from services.config_service import load_config, get_config
from scheduler import is_within_working_hours


WORKING_HOURS_BLOCK_MESSAGE = (
    "Mesai saatleri dışında işlem yapılamaz. "
    "Ayarlar'dan mesai saatlerini pasif yaparsanız işlemi yapabilirsiniz."
)


CREDENTIAL_VERSION_KEY = "announceflow.credential_version"


def save_session_credentials(config, changes):
    """Only the request that committed the credential change can re-sign its session."""
    changes["credential_generation"] = secrets.token_hex(16)
    if not get_config().update_all(changes, expected_version=request.environ[CREDENTIAL_VERSION_KEY]):
        return False
    request.environ[CREDENTIAL_VERSION_KEY] = credential_version({**config, **changes})
    return True


def login_required(f):
    """Decorator to require login for a route."""

    @functools.wraps(f)
    def wrapped(*args, **kwargs):
        if "logged_in" not in session:
            return redirect(
                "/login"
            )  # Direct path, not url_for (avoid app context dependency)
        if (
            session.get("force_password_change")
            and request.endpoint != "change_password"
        ):
            return redirect(url_for("change_password"))
        return f(*args, **kwargs)

    return wrapped


def json_object_body(*, optional=False, force=False, require_content_type=False):
    """Pass a validated JSON object to a route, preserving bodyless commands."""
    def decorate(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            if require_content_type and not request.is_json and not request.get_data():
                return _json_error("Content-Type application/json required", 415)
            data = request.get_json(force=force, silent=True)
            if data is None and optional and not request.get_data():
                data = {}
            if not isinstance(data, dict):
                return _json_error("JSON object required", 400)
            return view(data, *args, **kwargs)
        return wrapped
    return decorate


def _json_success(data=None, **kwargs):
    """Standard success JSON response."""
    result = {"success": True}
    if data:
        result.update(data)
    result.update(kwargs)
    return jsonify(result)


def _json_error(message, status=400):
    """Standard error JSON response."""
    return jsonify({"error": message}), status


def _flash_redirect(message, category, route):
    """Flash message and redirect to route."""
    flash(message, category)
    return redirect(url_for(route))


def _get_media_or_404(media_id):
    """Get media file or return 404 error.
    Returns: (media, None) on success, (None, error_response) on failure
    """
    media = db.get_media_file(media_id)
    if not media:
        return None, _json_error("Media not found", 404)
    return media, None


def _reject_if_outside_working_hours():
    """Return error response if outside working hours, otherwise None."""
    config = load_config()
    if not is_within_working_hours(config):
        return _json_error(WORKING_HOURS_BLOCK_MESSAGE, 403)
    return None
