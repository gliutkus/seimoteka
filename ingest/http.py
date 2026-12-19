"""Polite, cached HTTP client for lrs.lt / vrk.lt.

Every response is cached to data/raw/ keyed by a hash of the URL, so re-running
a loader never re-hits the source. Rate limited and identified. Be a good
citizen: these are public services run on a public budget.
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

import requests

from .config import CACHE_DIR, CONTACT_EMAIL, REQUEST_DELAY, USER_AGENT

log = logging.getLogger(__name__)

_last_request_at = 0.0
_RATE_LOCK = threading.Lock()
_SESSION: requests.Session | None = None
_REAL_REQUESTS_GET = requests.get
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


def _shared_session() -> requests.Session:
    global _SESSION
    if _SESSION is None:
        _SESSION = requests.Session()
    return _SESSION


def _cache_path(url: str, suffix: str) -> Path:
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:20]
    return CACHE_DIR / f"{digest}{suffix}"


class Blocked(Exception):
    """The source refuses automated requests; asking for more pages is pointless
    and impolite, so a harvest stops at the first one."""


def _get(url: str, timeout: int) -> requests.Response | None:
    return send("GET", url, timeout=timeout)


def send(
    method: str,
    url: str,
    *,
    timeout: int,
    session: requests.Session | None = None,
    delay: float = 0,
    headers: dict | None = None,
    retries: int = 2,
    **kwargs,
) -> requests.Response | None:
    """One uncached request, honouring the delay floor whether or not the last one
    worked. A longer `delay` raises the floor for this request. Retries transient
    5xx/429 responses using a persistent Session when none is passed."""
    global _last_request_at

    floor = max(REQUEST_DELAY, delay)
    req_headers = {"User-Agent": f"{USER_AGENT} ({CONTACT_EMAIL})", **(headers or {})}
    if session is not None:
        call = getattr(session, method.lower())
    elif method.lower() == "get" and requests.get is not _REAL_REQUESTS_GET:
        # Preserve monkeypatched requests.get in unit tests.
        call = requests.get
    else:
        call = getattr(_shared_session(), method.lower())

    attempts = max(1, retries + 1)
    for attempt in range(attempts):
        with _RATE_LOCK:
            elapsed = time.monotonic() - _last_request_at
            if elapsed < floor:
                time.sleep(floor - elapsed)
            try:
                resp = call(url, headers=req_headers, timeout=timeout, **kwargs)
            except requests.RequestException as exc:
                log.warning("request failed %s: %s", url, exc)
                resp = None
            finally:
                # a failed or timed-out request still counts against the floor
                _last_request_at = time.monotonic()
        if resp is None:
            return None
        if resp.headers.get("cf-mitigated") == "challenge":
            raise Blocked(f"the source refuses automated requests (Cloudflare): {url}")
        if resp.status_code == 200:
            return resp
        if resp.status_code in RETRY_STATUSES and attempt + 1 < attempts:
            log.warning(
                "HTTP %s for %s (retrying %d/%d)",
                resp.status_code,
                url,
                attempt + 1,
                attempts - 1,
            )
            continue
        log.warning("HTTP %s for %s", resp.status_code, url)
        return None
    return None


def _store(path: Path, data: bytes) -> None:
    # Write-then-rename with PID-unique temp name: a harvest killed mid-write or
    # racing another process must not leave a truncated response in the cache.
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_bytes(data)
    part.replace(path)


def fetch(
    url: str,
    *,
    suffix: str = ".xml",
    force: bool = False,
    offline: bool = False,
    timeout: int = 30,
    valid: Callable[[str], bool] | None = None,
) -> str | None:
    """Fetch a URL, using the on-disk cache unless force=True.

    Returns the response body as text, or None if the request failed.
    Never raises on HTTP errors - loaders decide what a miss means. The one
    exception is Blocked: the source turned automated clients away.
    offline=True never touches the network: a cache miss returns None. Loaders
    use it so parsing and reloading can never become an accidental harvest.
    valid() rejects an error page served with status 200: a rejected response is
    a failure and is not cached, and a rejected cached body counts as a miss.
    """
    path = _cache_path(url, suffix)
    if path.exists() and not force:
        body = path.read_text(encoding="utf-8")
        if valid is None or valid(body):
            return body
    if offline:
        return None
    resp = _get(url, timeout)
    if resp is None:
        return None
    # lrs.lt does not always declare its encoding correctly.
    if resp.encoding is None or resp.encoding.lower() == "iso-8859-1":
        resp.encoding = resp.apparent_encoding or "utf-8"
    body = resp.text
    if valid is not None and not valid(body):
        log.warning("error page served for %s", url)
        return None
    _store(path, body.encode("utf-8"))
    return body


def fetch_bytes(
    url: str,
    *,
    suffix: str = ".bin",
    force: bool = False,
    offline: bool = False,
    timeout: int = 60,
) -> bytes | None:
    """fetch() for binary documents such as PDFs: same cache, floor and identity."""
    path = _cache_path(url, suffix)
    if path.exists() and not force:
        return path.read_bytes()
    if offline:
        return None
    resp = _get(url, timeout)
    if resp is None:
        return None
    _store(path, resp.content)
    return resp.content


def cache_stats() -> tuple[int, int]:
    """Return (file count, total bytes) currently cached."""
    files = list(CACHE_DIR.glob("*"))
    return len(files), sum(f.stat().st_size for f in files)
