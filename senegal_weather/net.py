"""One small HTTP helper: HTTPS only, size limit, timeout, one error type."""
from __future__ import annotations

import base64
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

MAX_BYTES = 20_000_000  # the daily PDF alone is over 4 MB


class SourceError(Exception):
    """A data source could not be used. The others carry on without it."""


def _reason(exc: urllib.error.HTTPError) -> str:
    """Open-Meteo says in its answer which limit was reached: per minute, hour or day."""
    try:
        return str(json.loads(exc.read(2000))["reason"])[:200]
    except (OSError, ValueError, KeyError, TypeError):
        return "request limit reached, try later" if exc.code == 429 else str(exc.reason)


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
        raise SourceError(f"HTTP {exc.code}: {_reason(exc)}") from exc
    except (OSError, ValueError) as exc:  # URLError and timeouts are OSErrors
        raise SourceError(str(exc)) from exc
    if len(body) > MAX_BYTES:
        raise SourceError("response too large")
    if status == 204:  # aviationweather.gov: valid request, no data
        return b""
    return body


def get_range(url: str, start: int, end: int, timeout: float = 25) -> bytes:
    """Bytes start to end (end not included) of a large file."""
    if not url.startswith("https://"):
        raise SourceError(f"refused non-HTTPS address: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "senegal-forecast/1.0", "Range": f"bytes={start}-{end - 1}"})
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read(end - start + 1) if response.status == 206 else b""
            if len(body) == end - start:
                return body
            problem = "the server did not send the part asked for"
        except (OSError, ValueError) as exc:  # HTTPError and timeouts are OSErrors
            problem = str(exc)
    raise SourceError(problem)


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
    its own hours, so it is still right, only a little less fresh. Airport reports too: they carry their own time, and
    one over 2 h old is ignored. Warnings are never reused."""

    MAX_REUSE = timedelta(hours=6)
    FRESH = timedelta(minutes=110)  # models run every 6 hours: asking more often only uses up the daily allowance

    PLACES = 50  # per request

    def __init__(self, now: datetime, store: Path | None = None, keep=("open-meteo.com", "aviationweather.gov"), getter=get,
                 wait=time.sleep):
        self.now, self.store, self.keep, self.getter, self.wait = now, store, keep, getter, wait
        self.results, self.locks, self.guard = {}, {}, threading.Lock()
        self.refused: set[str] = set()  # hosts that said "limit reached": leave them alone for this run
        self.refusal = ""
        self.reused: dict[str, datetime] = {}
        try:
            self.saved = json.loads(store.read_text(encoding="utf-8")) if store else {}
        except (OSError, ValueError):
            self.saved = {}

    @staticmethod
    def _key(url, params) -> str:
        return url + "?" + urllib.parse.urlencode(sorted((params or {}).items()))

    def _fresh(self, key):
        old = self.saved.get(key)
        if old and timedelta(0) <= self.now - datetime.fromisoformat(old["time"]) < self.FRESH:
            return base64.b64decode(old["body"])
        return None

    def prefetch(self, url: str, queries: list[dict], wait=time.sleep) -> None:
        """Open-Meteo takes many places in one request. Asked one by one, a build soon runs into the limit per address,
        which GitHub's machines share with others. The answers are filed as if each place had been asked for alone."""
        todo = [q for q in {self._key(url, q): q for q in queries}.values() if self._fresh(self._key(url, q)) is None]
        for i in range(0, len(todo), self.PLACES):
            part = todo[i:i + self.PLACES]
            both = {**part[0], **{k: ",".join(str(q[k]) for q in part) for k in ("latitude", "longitude")}}
            for attempt in (1, 2):
                try:
                    answers = json.loads(self.getter(url, both, 60))
                    answers = answers if isinstance(answers, list) else [answers]
                    if len(answers) != len(part):
                        raise ValueError(f"{len(answers)} answers for {len(part)} places")
                    for query, answer in zip(part, answers):
                        body = base64.b64encode(json.dumps(answer).encode()).decode()
                        self.saved[self._key(url, query)] = {"time": self.now.isoformat(), "body": body}
                    break
                except (SourceError, ValueError) as exc:
                    refused, minute = "HTTP 429" in str(exc), "inutely" in str(exc)
                    if attempt == 1 and (minute or not refused):
                        wait(61 if minute else 3)
                    elif refused:  # what is still missing would only be refused again
                        self.refused.add(urllib.parse.urlsplit(url).hostname or "")
                        self.refusal = str(exc)
                        return

    def __call__(self, url: str, params: dict | None = None, timeout: float = 20) -> bytes:
        key = self._key(url, params)
        with self.guard:
            lock = self.locks.setdefault(key, threading.Lock())
        with lock:
            if key not in self.results:
                self.results[key] = self._load(key, url, params, timeout)
        result = self.results[key]
        if isinstance(result, SourceError):
            raise result
        return result

    def _ask(self, url, params, timeout):
        """A fault on the way or in the service often lasts a moment only: ask once more. A refusal stays a refusal."""
        try:
            return self.getter(url, params, timeout)
        except SourceError as exc:
            if "HTTP 4" in str(exc):
                raise
        self.wait(5)
        return self.getter(url, params, timeout)

    def _load(self, key, url, params, timeout):
        host = urllib.parse.urlsplit(url).hostname or ""
        keep = host.endswith(self.keep)
        old = self.saved.get(key) if keep else None
        taken = datetime.fromisoformat(old["time"]) if old else None
        if host.endswith("open-meteo.com") and (body := self._fresh(key)) is not None:
            return body
        try:
            if host in self.refused:
                raise SourceError(self.refusal)
            body = self._ask(url, params, timeout)
        except SourceError as exc:
            if "HTTP 429" in str(exc):
                self.refused.add(host)
                self.refusal = str(exc)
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
