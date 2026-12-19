"""Retry temporary failures of reads and repeatable Google value updates."""
import socket
import ssl
import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from googleapiclient.discovery import build as discovery_build
from googleapiclient.errors import HttpError
from googleapiclient.http import HttpRequest

_PACE_LOCK = threading.Lock()
_LAST_REQUEST_AT = 0.0
_RETRY_STATUSES = {429, 500, 502, 503, 504}

def _pace():
    global _LAST_REQUEST_AT
    with _PACE_LOCK:
        wait = 1.0 - (time.monotonic() - _LAST_REQUEST_AT)
        if wait > 0: time.sleep(wait)
        _LAST_REQUEST_AT = time.monotonic()

def _temporary_network_error(exc):
    if isinstance(exc, (TimeoutError, socket.timeout, ConnectionError, ssl.SSLError, OSError)): return True
    text = str(exc).casefold()
    return any(token in text for token in ("10054", "connection reset", "read timed out", "temporary", "ssl"))

class RetryingHttpRequest(HttpRequest):
    def execute(self, http=None, num_retries=0):
        for attempt in range(4):
            _pace()
            try:
                return super().execute(http=http, num_retries=0)
            except HttpError as exc:
                status = getattr(exc.resp, "status", None)
                # Creation/append/insert calls must not be blindly replayed.
                repeatable = self.method in {"GET", "HEAD", "PUT"}
                if status not in {429, 500, 502, 503, 504} or not repeatable or attempt == 3:
                    raise
                delay = 35.0
                try: delay = max(delay, float(exc.resp.get("retry-after") or 0))
                except (TypeError, ValueError):
                    try:
                        retry_at = parsedate_to_datetime(exc.resp.get('retry-after'))
                        delay = max(delay, (retry_at - datetime.now(timezone.utc)).total_seconds())
                    except (TypeError, ValueError, OverflowError): pass
                kind = "read" if self.method in {"GET", "HEAD"} else "update"
                print(f"Google API {kind} failed; retrying attempt {attempt + 2}/4 in {delay:.0f} sec", flush=True)
                time.sleep(delay)
            except Exception as exc:
                if not _temporary_network_error(exc) or self.method not in {"GET", "HEAD", "PUT"} or attempt == 3: raise
                kind = "read" if self.method in {"GET", "HEAD"} else "update"
                print(f"Google API {kind} failed ({type(exc).__name__}); retrying attempt {attempt + 2}/4 in 35 sec", flush=True)
                time.sleep(35.0)

def build(*args, **kwargs):
    kwargs.setdefault("requestBuilder", RetryingHttpRequest)
    return discovery_build(*args, **kwargs)
