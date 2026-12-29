"""Formatting helpers for user-facing CARTA error messages. This module is internal: it can change in any release."""

import re
from urllib.parse import urlsplit, urlunsplit

import requests

from .util import _CartaScriptingRefused


_STATUS_SUGGESTIONS = {
    400: "Check the scripting request parameters.",
    401: "Check the CARTA token and authentication settings.",
    403: "Check the CARTA token and authentication settings.",
    404: "Verify the session ID and confirm that the session is still active.",
    500: "Check the CARTA backend logs for the underlying error.",
    501: "Restart the CARTA backend with the `--enable_scripting` option.",
}


def format_frontend_version_unavailable_error(current, include_warn_suggestion):
    """Format the error raised when the frontend version cannot be retrieved."""
    return format_version_mismatch_error(
        [
            "Could not retrieve `frontendVersion` from the CARTA frontend.",
            "CARTA versions earlier than '6.0.0' do not expose `frontendVersion`.",
            f"carta-python {current.wrapper_label} requires CARTA {current.carta_minimum_version!r} or later.",
        ],
        [
            f"Upgrade CARTA to at least {current.carta_minimum_version!r}.",
            "If CARTA is already '6.0.0' or newer, wait until the frontend is fully loaded and retry.",
        ],
        include_warn_suggestion,
    )


def format_version_mismatch_error(mismatches, suggestions, include_warn_suggestion):
    """Format a CARTA/carta-python version compatibility error."""
    suggestions = list(suggestions)
    if include_warn_suggestion:
        suggestions.append(
            "If this combination is known to work, set `version_mismatch_action=VersionMismatchAction.WARN`."
        )

    message = "CARTA version validation failed:\n" + "\n".join(f"- {mismatch}" for mismatch in mismatches)
    if suggestions:
        message += "\n\nSuggested actions:\n" + "\n".join(f"- {suggestion}" for suggestion in suggestions)
    return message


def status_suggestion(status_code, controller=False):
    """The suggested action for an HTTP status returned by a scripting request.

    Parameters
    ----------
    status_code : integer
        The HTTP status code.
    controller : boolean
        Whether the backend was started by a CARTA controller. Only its administrator can enable scripting then.

    Returns
    -------
    string or None
        The suggested action, or ``None`` if there is none for this status.
    """
    if status_code == 501 and controller:
        return "Ask the administrator of the CARTA controller to enable scripting in the backends it starts."
    return _STATUS_SUGGESTIONS.get(status_code)


def format_session_validation_error(session_id, uri, timeout, error, controller=False):
    """Format the error raised when a CARTA session cannot be validated."""
    safe_uri = _redact_url(uri)

    cause = error
    while cause.__cause__ is not None:
        cause = cause.__cause__

    if isinstance(cause, requests.exceptions.Timeout):
        message = (
            f"Could not validate CARTA session {session_id}: "
            f"request timed out after {timeout} seconds.\n"
            f"Endpoint: {safe_uri!r}\n"
            f"Timeout: {timeout} seconds\n"
            "Action: fetchParameter(frontendVersion)\n"
            "The CARTA scripting request did not receive a response before the timeout.\n\n"
            "Possible causes:\n"
            "- The CARTA backend/frontend is not reachable.\n"
            "- The frontend has not finished loading.\n"
            "- The session ID is wrong or the session has closed.\n\n"
            "Suggested actions:\n"
            f"- Retry with a longer `connection_check_timeout` than {timeout} seconds.\n"
            "- Verify that the CARTA session is still active.\n"
        )
    elif getattr(cause, "status_code", None) is not None:
        status_code = cause.status_code
        backend_message = getattr(cause, "backend_message", None) or str(cause)
        message = (
            f"Could not validate CARTA session {session_id}: "
            f"the CARTA backend returned HTTP status {status_code}.\n"
            f"Endpoint: {safe_uri!r}\n"
            "Action: fetchParameter(frontendVersion)\n"
            f"Reason: {backend_message}\n"
        )
        # A refusal of scripting by the controller already says what to do.
        suggested_action = (
            None if isinstance(cause, _CartaScriptingRefused) else status_suggestion(status_code, controller)
        )
        if suggested_action:
            message += f"\nSuggested action:\n- {suggested_action}"
    else:
        message = (
            f"Could not validate CARTA session {session_id}.\n"
            f"Endpoint: {safe_uri!r}\n"
            f"Timeout setting: {timeout} seconds\n"
            "Action: fetchParameter(frontendVersion)\n\n"
            f"Original error ({error.__class__.__name__}): {error}"
        )

    return message.rstrip()


_TOKEN_KEYS = {"token", "access_token"}
# Up to the last "@" before the path, as in _redact_url, because a password can contain "@".
_USER_INFO = re.compile(r"(://)[^/?#\s]*@")
_TOKEN_PARAMETER = re.compile(r"(^|[&;?#\s])((?:access_)?token)=[^&;#\s]*", re.IGNORECASE)


def _redact_url(uri):
    """Remove credentials and authentication tokens from URLs included in error messages.

    Token values in the query string and fragment are replaced with ``<redacted>``, and
    any user information before the host is removed. The rest of the URL is left
    exactly as supplied.
    """
    if uri is None:
        return None

    parsed = urlsplit(uri)
    netloc = parsed.netloc
    if "@" in netloc:
        netloc = "<redacted>@" + netloc.rsplit("@", 1)[1]

    return urlunsplit(
        parsed._replace(netloc=netloc, query=_redact_text(parsed.query), fragment=_redact_text(parsed.fragment))
    )


def _redact_text(text):
    """Replace ``token=`` and ``access_token=`` values in a string with ``<redacted>``."""
    return _TOKEN_PARAMETER.sub(lambda m: f"{m.group(1)}{m.group(2)}=<redacted>", text)


def _redact_parameters(value):
    """Remove authentication tokens from action parameters before they are logged or shown in an error.

    Strings which look like URLs are redacted with :obj:`_redact_url`, and ``token=`` and ``access_token=`` values in all strings are replaced with ``<redacted>``. Lists, tuples and dictionaries are processed recursively, and the values of dictionary keys named ``token`` or ``access_token`` are replaced; other values are returned unchanged.
    """
    if isinstance(value, str):
        if "://" in value:
            try:
                value = _redact_url(value)
            except ValueError:
                # urlsplit refuses some strings, such as an unclosed IPv6 address.
                pass
            # The pattern also covers a URL inside other text, which urlsplit does not see as a URL.
            value = _USER_INFO.sub(r"\1<redacted>@", value)
        return _redact_text(value)
    if isinstance(value, tuple):
        return tuple(_redact_parameters(v) for v in value)
    if isinstance(value, list):
        return [_redact_parameters(v) for v in value]
    if isinstance(value, dict):
        return {
            k: "<redacted>" if isinstance(k, str) and k.lower() in _TOKEN_KEYS else _redact_parameters(v)
            for k, v in value.items()
        }
    return value
