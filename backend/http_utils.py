"""
http_utils.py

Small shared helpers for outbound HTTP calls: credential redaction for
anything that might be logged or returned to a client.

`requests` exceptions embed the full request URL — including query
parameters such as Alpha Vantage's `apikey=` and FRED's `api_key=` — in
their string form. Logging `str(exc)` therefore writes live credentials to
the server log. Every client in this package logs failures through
`describe_error()`, and `RedactingFilter` is installed on the package's
loggers as a second line of defence.
"""

from __future__ import annotations

import logging
import re

# Query-string parameters that carry credentials for the providers used
# here (Alpha Vantage: apikey, FRED: api_key) plus common generic names.
_SECRET_PARAM = re.compile(r"(?i)\b(api_?key|apikey|token|access_token|secret)=([^&\s'\"]+)")


def redact(text: str) -> str:
    """Replaces the value of any credential-like query parameter with ***."""
    return _SECRET_PARAM.sub(lambda m: f"{m.group(1)}=***", text)


def describe_error(exc: BaseException) -> str:
    """A log-safe one-line description of an exception: its type plus a
    redacted message, truncated so a huge proxy/HTML error body can't flood
    the log."""
    message = redact(str(exc))
    if len(message) > 300:
        message = message[:300] + "…"
    return f"{type(exc).__name__}: {message}"


class RedactingFilter(logging.Filter):
    """Logging filter that redacts credential-like query parameters from
    the fully formatted message, whatever the caller passed in."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003 - logging API name
        try:
            formatted = record.getMessage()
        except Exception:  # noqa: BLE001 - never let logging itself raise
            return True
        redacted = redact(formatted)
        if redacted != formatted:
            record.msg = redacted
            record.args = None
        return True


def install_redaction(*logger_names: str) -> None:
    """Attaches a RedactingFilter to each named logger (idempotent)."""
    for name in logger_names:
        logger = logging.getLogger(name)
        if not any(isinstance(f, RedactingFilter) for f in logger.filters):
            logger.addFilter(RedactingFilter())
