"""Fetching GOV.UK's bank holidays list: an interface, the real client and a fake.

The list is public and needs no credentials. A failed fetch raises SyncError with a
summary that names the HTTP status or the kind of network failure, never the body.
"""

import time
from collections.abc import Callable
from typing import Protocol

import httpx

from arcadehub.sync.source import SyncError

URL = "https://www.gov.uk/bank-holidays.json"
REQUEST = f"GET {URL}"
ATTEMPTS = 3
_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class BankHolidaysClient(Protocol):
    def fetch(self) -> bytes:
        """The list's body. Raises SyncError(`fetch_failed`, …) if it can't be had."""
        ...


def _failed(reason: str) -> SyncError:
    return SyncError("fetch_failed", f"Couldn't fetch GOV.UK's bank holidays list ({reason}).")


class HttpBankHolidaysClient:
    """Fetches with up to 3 attempts, backing off on timeouts, 429 and 5xx (spec §7)."""

    def __init__(
        self,
        http: httpx.Client,
        sleep: Callable[[float], None] = time.sleep,
        backoff_seconds: float = 2.0,
    ) -> None:
        self._http = http
        self._sleep = sleep
        self._backoff = backoff_seconds

    def fetch(self) -> bytes:
        reason = "no attempt made"
        for attempt in range(ATTEMPTS):
            if attempt:
                self._sleep(self._backoff * 2 ** (attempt - 1))
            try:
                response = self._http.get(URL, timeout=30.0)
            except httpx.TimeoutException:
                reason = "timed out"
                continue
            except httpx.TransportError:
                reason = "connection failed"
                continue
            if response.status_code == 200:
                return response.content
            reason = f"HTTP {response.status_code}"
            if response.status_code not in _RETRY_STATUSES:
                break
        raise _failed(reason)


class FakeBankHolidaysClient:
    """Returns a fixed body, or raises a fetch failure. For tests."""

    def __init__(self, body: bytes | None = None, failure: str | None = None) -> None:
        self.body = body
        self.failure = failure
        self.fetches = 0

    def fetch(self) -> bytes:
        self.fetches += 1
        if self.failure is not None or self.body is None:
            raise _failed(self.failure or "no body")
        return self.body
