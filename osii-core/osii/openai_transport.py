"""Coordinate client-side model limits across the Core and processor processes."""

from __future__ import annotations

from contextlib import closing, contextmanager
from email.utils import parsedate_to_datetime
import hashlib
import json
import math
import random
import sqlite3
import time
import uuid

import requests

from osii.configuration import config_directory
from osii.openai_settings import OpenAISettings, RequestLimits, parse_openai_settings


class ModelRequestLimit(requests.RequestException):
    """A request could not be sent within its connection's configured budget."""


_SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    bucket TEXT NOT NULL, id TEXT PRIMARY KEY, sent REAL NOT NULL,
    tokens INTEGER NOT NULL, lease_until REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS request_window ON requests(bucket, sent);
CREATE TABLE IF NOT EXISTS cooldowns (
    bucket TEXT PRIMARY KEY, until_ts REAL NOT NULL
);
"""
_TRANSIENT_SERVER_ERRORS = {500, 502, 503, 504}


class _Budget:
    def __init__(self, bucket: str, limits: RequestLimits):
        self.bucket = bucket
        self.limits = limits
        path = config_directory() / "model-limits.sqlite3"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with closing(self._connect()) as conn:
            conn.executescript(_SCHEMA)

    def _connect(self):
        return sqlite3.connect(self.path, timeout=2)

    def _admit(self, identifier: str, tokens: int, lease_seconds: float) -> tuple[float, str]:
        now = time.time()
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM requests WHERE bucket=? AND sent<=? AND lease_until<=?",
                         (self.bucket, now - 86_400, now))
            cooldown = conn.execute("SELECT until_ts FROM cooldowns WHERE bucket=?", (self.bucket,)).fetchone()
            if cooldown and cooldown[0] > now:
                return cooldown[0] - now, "the provider's retry delay"
            if self.limits.max_concurrent_requests:
                active = conn.execute(
                    "SELECT count(*) FROM requests WHERE bucket=? AND lease_until>?",
                    (self.bucket, now),
                ).fetchone()[0]
                if active >= self.limits.max_concurrent_requests:
                    return 0.2, "the concurrent-request limit"
            for seconds, requests_limit, tokens_limit, label in self.limits.windows():
                if not (requests_limit or tokens_limit):
                    continue
                count, reserved, oldest = conn.execute(
                    "SELECT count(*), coalesce(sum(tokens),0), min(sent) FROM requests WHERE bucket=? AND sent>?",
                    (self.bucket, now - seconds),
                ).fetchone()
                if (requests_limit and count >= requests_limit) or (tokens_limit and reserved + tokens > tokens_limit):
                    return max(0.01, oldest + seconds - now), f"the per-{label} rate limit"
            conn.execute("INSERT INTO requests VALUES (?,?,?,?,?)",
                         (self.bucket, identifier, now, tokens, now + lease_seconds))
        return 0, ""

    @contextmanager
    def slot(self, tokens: int, wait_until: float, lease_seconds: float):
        for _, _, maximum, label in self.limits.windows():
            if maximum and tokens > maximum:
                raise ModelRequestLimit(
                    f"This request is estimated at {tokens:,} tokens, above the configured {maximum:,} per {label}. "
                    "Reduce the input or output budget, or adjust Advanced API settings."
                )
        identifier = uuid.uuid4().hex
        while True:
            delay, reason = self._admit(identifier, tokens, lease_seconds)
            if not delay:
                break
            if time.monotonic() + delay > wait_until:
                raise ModelRequestLimit(f"Model request held by {reason}. Retry later or adjust Advanced API settings.")
            time.sleep(delay)
        try:
            yield identifier
        finally:
            with closing(self._connect()) as conn, conn:
                conn.execute("UPDATE requests SET lease_until=0 WHERE id=?", (identifier,))

    def record_usage(self, identifier: str, response):
        if not (self.limits.tokens_per_minute or self.limits.tokens_per_day) or not response.ok:
            return
        try:
            usage = (response.json().get("usage") or {}).get("total_tokens")
        except (ValueError, AttributeError):
            return
        if type(usage) is int and 0 < usage <= 100_000_000:
            with closing(self._connect()) as conn, conn:
                conn.execute("UPDATE requests SET tokens=max(tokens, ?) WHERE id=?", (usage, identifier))

    def defer(self, seconds: float):
        with closing(self._connect()) as conn, conn:
            conn.execute("""INSERT INTO cooldowns VALUES (?,?)
                ON CONFLICT(bucket) DO UPDATE SET until_ts=max(until_ts, excluded.until_ts)""",
                         (self.bucket, time.time() + seconds))


def _estimated_tokens(path: str, body: dict) -> int:
    if path == "/chat/completions":
        messages = json.dumps(body.get("messages", []), ensure_ascii=False)
        output = body.get("max_completion_tokens") or body.get("max_tokens") or 0
        return math.ceil(len(messages.encode()) / 4) + int(output)
    if path == "/embeddings":
        return math.ceil(len(json.dumps(body.get("input", []), ensure_ascii=False).encode()) / 4)
    return 0


def _retry_after(headers) -> float | None:
    try:
        if headers.get("retry-after-ms"):
            seconds = float(headers["retry-after-ms"]) / 1000
        elif headers.get("Retry-After"):
            value = headers["Retry-After"]
            try:
                seconds = float(value)
            except ValueError:
                seconds = parsedate_to_datetime(value).timestamp() - time.time()
        else:
            return None
        return max(0, seconds) if math.isfinite(seconds) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _quota_exhausted(response) -> bool:
    if response.status_code != 429:
        return False
    try:
        error = response.json().get("error") or {}
        return bool({"insufficient_quota", "billing_hard_limit_reached"}.intersection(
            [error.get("type"), error.get("code")]))
    except (AttributeError, ValueError, TypeError):
        return False


def request_openai(send, base_url: str, path: str, *, payload: dict | None = None,
                   headers: dict, timeout, advanced: dict | OpenAISettings | None = None,
                   retry: bool = True, **kwargs):
    """Send one model request and enforce the connection policy when configured.

    The caller supplies its existing HTTP method and owns response parsing.
    """
    if not advanced:
        body = {"json": payload} if payload is not None else {}
        return send(base_url + path, **body, headers=headers, timeout=timeout, **kwargs)
    settings = advanced if isinstance(advanced, OpenAISettings) else parse_openai_settings(advanced)
    body, headers = settings.prepare(path, payload or {}, headers)
    arguments = {"json": body} if payload is not None else {}
    if path not in {"/chat/completions", "/embeddings"}:
        return send(base_url + path, **arguments, headers=headers, timeout=timeout, **kwargs)
    connect, read = timeout if isinstance(timeout, tuple) else (min(timeout, 5), timeout)
    connect = settings.connect_timeout_seconds or connect
    read = settings.read_timeout_seconds or read
    limits = settings.limits
    captured_limits = any(r or t for _, r, t, _ in limits.windows()) or limits.max_concurrent_requests
    if not (captured_limits or limits.max_retries):
        return send(base_url + path, **arguments, headers=headers, timeout=(connect, read), **kwargs)

    # Group all model aliases on the same endpoint and credential. Only a digest,
    # timestamps, and usage estimates enter operational storage.
    identity = [base_url.rstrip("/"), headers.get("Authorization"), settings.organization, settings.project]
    bucket = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    budget = _Budget(bucket, limits)
    tokens = _estimated_tokens(path, body)
    wait_left = limits.wait_seconds
    retries = limits.max_retries if retry else 0
    for attempt in range(retries + 1):
        start = time.monotonic()
        with budget.slot(tokens, start + wait_left, connect + read + 30) as identifier:
            wait_left = max(0, wait_left - (time.monotonic() - start))
            response = send(base_url + path, **arguments, headers=headers, timeout=(connect, read), **kwargs)
            budget.record_usage(identifier, response)
        status = response.status_code
        transient = status == 429 or limits.retry_server_errors and status in _TRANSIENT_SERVER_ERRORS
        if not transient or _quota_exhausted(response):
            return response
        header_delay = _retry_after(response.headers)
        backoff = min(limits.retry_max_seconds, limits.retry_base_seconds * (2 ** attempt))
        delay = max(header_delay or 0, random.uniform(backoff / 2, backoff))
        if response.status_code == 429 or header_delay is not None:
            budget.defer(delay)
        if attempt == retries:
            return response
        if delay > wait_left:
            raise ModelRequestLimit(
                f"Model endpoint returned HTTP {response.status_code} and asked OSII to wait. Retry later or increase the wait budget."
            )
        response.close()
        time.sleep(delay)
        wait_left -= delay
    raise AssertionError("Retry budget exhausted")
