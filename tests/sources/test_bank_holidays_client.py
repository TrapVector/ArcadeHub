"""Fetching GOV.UK's list: retries and failure summaries (spec §7, R1.6, R9.2)."""

import httpx
import pytest

from arcadehub.sources.bank_holidays.client import (
    URL,
    FakeBankHolidaysClient,
    HttpBankHolidaysClient,
)
from arcadehub.sync.source import SyncError

BODY = b'{"england-and-wales": {"division": "england-and-wales", "events": []}}'


def _client(*responses: int | Exception) -> tuple[HttpBankHolidaysClient, list[float], list[str]]:
    queue = list(responses)
    seen: list[str] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return httpx.Response(item, content=BODY if item == 200 else b"secret body text")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    return HttpBankHolidaysClient(http, sleep=sleeps.append), sleeps, seen


def test_a_200_returns_the_body() -> None:
    client, sleeps, seen = _client(200)
    assert client.fetch() == BODY
    assert (sleeps, seen) == ([], [URL])


def test_server_errors_and_timeouts_are_retried_with_backoff() -> None:
    client, sleeps, _ = _client(503, httpx.ReadTimeout("slow"), 200)
    assert client.fetch() == BODY
    assert sleeps == [2.0, 4.0]


@pytest.mark.parametrize(
    ("responses", "reason"),
    [
        ((503, 502, 500), "HTTP 500"),
        ((httpx.ConnectTimeout("x"),) * 3, "timed out"),
        ((httpx.ConnectError("x"),) * 3, "connection failed"),
    ],
)
def test_three_failures_fail_the_run(responses: tuple[int | Exception, ...], reason: str) -> None:
    client, _, seen = _client(*responses)
    with pytest.raises(SyncError) as info:
        client.fetch()
    assert (info.value.error_type, info.value.summary) == (
        "fetch_failed",
        f"Couldn't fetch GOV.UK's bank holidays list ({reason}).",
    )
    assert len(seen) == 3


def test_r9_2_a_client_error_is_not_retried_and_the_body_is_not_quoted() -> None:
    client, sleeps, seen = _client(404)
    with pytest.raises(SyncError) as info:
        client.fetch()
    assert info.value.summary == "Couldn't fetch GOV.UK's bank holidays list (HTTP 404)."
    assert "secret" not in info.value.summary
    assert (sleeps, len(seen)) == ([], 1)


def test_the_fake_returns_its_body_or_fails() -> None:
    assert FakeBankHolidaysClient(BODY).fetch() == BODY
    with pytest.raises(SyncError, match=r"\(HTTP 503\)"):
        FakeBankHolidaysClient(failure="HTTP 503").fetch()
