"""Keep camera credentials out of logs, error messages and API responses."""

from __future__ import annotations

import logging
import re
import threading

# scheme://anything-without-slash-or-space@  -> scheme://***@
# Greedy up to the last '@' before the first '/', so a raw '@' in a password is still hidden.
_URL_CREDENTIALS = re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.\-]*://)[^/\s]*@")

_secrets: set[str] = set()
_lock = threading.Lock()


def register_secret(value: str | None) -> None:
    """Remember a secret value (e.g. a password) so it is masked wherever it appears."""
    if value and len(value) >= 3:
        with _lock:
            _secrets.add(value)


def redact(text: object) -> str:
    out = _URL_CREDENTIALS.sub(r"\g<scheme>***@", str(text))
    with _lock:
        secrets = sorted(_secrets, key=len, reverse=True)
    for s in secrets:
        out = out.replace(s, "***")
    return out


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        if record.exc_info and record.exc_info[1] is not None:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


def setup_logging(level: int = logging.INFO) -> None:
    """Root logging with credential redaction on every handler."""
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    flt = RedactingFilter()
    for handler in logging.getLogger().handlers:
        handler.addFilter(flt)
