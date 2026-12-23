"""One small HTTP helper: HTTPS only, size limit, timeout, one error type."""
from __future__ import annotations

import base64
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

MAX_BYTES = 20_000_000  # the daily PDF alone is over 4 MB


class SourceError(Exception):
    """A data source could not be used. The others carry on without it."""


def get(url: str, params: dict | None = None, timeout: float = 15) -> bytes:
    if not url.startswith("https://"):
        raise SourceError(f"refused non-HTTPS address: {url}")
    if params:
        url += "?" + urllib.parse.urlencode(params, safe=",")
    request = urllib.request.Request(url, headers={"User-Agent": "senegal-forecast/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, body = response.status, response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        reason = "daily or hourly request limit reached, try later" if exc.code == 429 else exc.reason
        raise SourceError(f"HTTP {exc.code}: {reason}") from exc
    except (OSError, ValueError) as exc:  # URLError and timeouts are OSErrors
        raise SourceError(str(exc)) from exc
    if len(body) > MAX_BYTES:
        raise SourceError("response too large")
    if status == 204:  # aviationweather.gov: valid request, no data
        return b""
    return body


def get_json(url: str, params: dict | None = None, getter=get):
    body = getter(url, params)
    if not body.strip():
        return None
    try:
        return json.loads(body)
    except ValueError as exc:
        raise SourceError("invalid JSON") from exc


class SharedFetcher:
    """For building many pages at once: each address is downloaded once.

    Forecasts are also kept on disk. If the service refuses, one up to 6 h old is reused: it carries
    its own hours, so it is still right, only a little less fresh. Warnings are never reused."""

    MAX_REUSE = timedelta(hours=6)
    FRESH = timedelta(minutes=110)  # models run every 6 hours: asking more often only uses up the daily allowance

    def __init__(self, now: datetime, store: Path | None = None, keep=("open-meteo.com",), getter=get):
        self.now, self.store, self.keep, self.getter = now, store, keep, getter
        self.results, self.locks, self.guard = {}, {}, threading.Lock()
        self.refused: set[str] = set()  # hosts that said "limit reached": leave them alone for this run
        self.reused: dict[str, datetime] = {}
        try:
            self.saved = json.loads(store.read_text(encoding="utf-8")) if store else {}
        except (OSError, ValueError):
            self.saved = {}

    def __call__(self, url: str, params: dict | None = None, timeout: float = 20) -> bytes:
        key = url + "?" + urllib.parse.urlencode(sorted((params or {}).items()))
        with self.guard:
            lock = self.locks.setdefault(key, threading.Lock())
        with lock:
            if key not in self.results:
                self.results[key] = self._load(key, url, params, timeout)
        result = self.results[key]
        if isinstance(result, SourceError):
            raise result
        return result

    def _load(self, key, url, params, timeout):
        host = urllib.parse.urlsplit(url).hostname or ""
        keep = host.endswith(self.keep)
        old = self.saved.get(key) if keep else None
        taken = datetime.fromisoformat(old["time"]) if old else None
        if old and timedelta(0) <= self.now - taken < self.FRESH:
            return base64.b64decode(old["body"])
        try:
            if host in self.refused:
                raise SourceError("HTTP 429: request limit reached, not asked again")
            body = self.getter(url, params, timeout)
        except SourceError as exc:
            if "HTTP 429" in str(exc):
                self.refused.add(host)
            if old and timedelta(0) <= self.now - taken <= self.MAX_REUSE:
                self.reused[key] = taken
                return base64.b64decode(old["body"])
            return exc
        if keep:
            with self.guard:
                self.saved[key] = {"time": self.now.isoformat(), "body": base64.b64encode(body).decode()}
        return body

    def save(self) -> None:
        if self.store:
            fresh = {k: v for k, v in self.saved.items()
                     if self.now - datetime.fromisoformat(v["time"]) <= self.MAX_REUSE}
            self.store.parent.mkdir(parents=True, exist_ok=True)
            self.store.write_text(json.dumps(fresh), encoding="utf-8")
