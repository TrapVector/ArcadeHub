"""Meta's Graph API client and finding the accounts.

The token stays out of URLs and stored bodies; retries and backoff (spec §7); failure
summaries name the code, never Meta's message or data (R1.6, R9.2); only GETs (R7.8).
"""

import json
from typing import Any

import httpx
import pytest

from arcadehub.sources.meta.accounts import find_accounts
from arcadehub.sources.meta.client import BASE_URL, FakeGraphClient, HttpGraphClient, scrub
from arcadehub.sync.source import SyncError
from tests.support.meta import IG_ID, PAGE_ID, PAGE_TOKEN, SYSTEM_TOKEN, fixture

OK = {"data": [{"name": "reach"}], "paging": {"next": f"{BASE_URL}/x?access_token={SYSTEM_TOKEN}"}}


def _error(code: int, transient: bool = False, status: int = 400) -> httpx.Response:
    body = {
        "error": {
            "message": "Secret message quoting page 987654321",
            "type": "OAuthException",
            "code": code,
            "is_transient": transient,
        }
    }
    return httpx.Response(status, json=body)


def _client(
    *responses: httpx.Response | Exception,
) -> tuple[HttpGraphClient, list[float], list[httpx.Request]]:
    queue = list(responses)
    seen: list[httpx.Request] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    http = httpx.Client(transport=httpx.MockTransport(handler))
    return HttpGraphClient(http, SYSTEM_TOKEN, sleep=sleeps.append), sleeps, seen


def test_the_token_goes_in_a_header_never_the_url() -> None:
    client, _, seen = _client(httpx.Response(200, json=OK))
    client.get("Page insights", f"{PAGE_ID}/insights", {"metric": "page_media_view"})
    (request,) = seen
    assert request.method == "GET"  # R7.8: reads only
    assert request.headers["Authorization"] == f"Bearer {SYSTEM_TOKEN}"
    assert SYSTEM_TOKEN not in str(request.url)
    assert str(request.url).startswith(f"{BASE_URL}/{PAGE_ID}/insights?")


def test_a_page_token_overrides_the_system_users() -> None:
    client, _, seen = _client(httpx.Response(200, json=OK))
    client.get("Page insights", "x", {}, token=PAGE_TOKEN)
    assert seen[0].headers["Authorization"] == f"Bearer {PAGE_TOKEN}"


def test_paging_links_and_tokens_are_scrubbed_from_every_body() -> None:
    client, _, _ = _client(httpx.Response(200, json=fixture("me_accounts")))
    body = client.get("label", "me/accounts", {})
    text = json.dumps(body)
    assert SYSTEM_TOKEN not in text
    assert PAGE_TOKEN not in text
    assert "paging" not in body
    assert scrub({"a": [{"access_token": "t", "b": 1}]}) == {"a": [{"b": 1}]}


def test_rate_limits_and_server_errors_are_retried_with_backoff() -> None:
    client, sleeps, seen = _client(
        _error(80001), httpx.Response(503), httpx.ReadTimeout("slow"),
        _error(2, transient=True, status=500), httpx.Response(200, json=OK),
    )  # fmt: skip
    assert client.get("label", "x", {}) == {"data": [{"name": "reach"}]}
    assert len(seen) == 5
    assert sleeps == [5.0, 10.0, 20.0, 40.0]


def test_still_rate_limited_after_five_attempts_fails_the_run() -> None:
    client, _, seen = _client(*[_error(17) for _ in range(5)])
    with pytest.raises(SyncError) as caught:
        client.get("Instagram insights", "x", {})
    assert caught.value.error_type == "meta_rate_limited"
    assert len(seen) == 5


@pytest.mark.parametrize(
    ("code", "error_type", "words"),
    [
        (190, "meta_token", "invalid or revoked"),
        (200, "meta_permission", "permission is missing"),
        (10, "meta_permission", "permission is missing"),
        (100, "meta_rejected", "renamed or removed"),
        (3001, "meta_error", "error code 3001"),
    ],
)
def test_r1_6_refusals_name_the_code_and_the_fix_never_metas_message(
    code: int, error_type: str, words: str
) -> None:
    client, _, seen = _client(_error(code))
    with pytest.raises(SyncError) as caught:
        client.get("Page insights", "x", {})
    assert len(seen) == 1  # not retried
    assert caught.value.error_type == error_type
    assert words in caught.value.summary
    assert caught.value.summary.startswith("Page insights: Meta returned HTTP 400")
    assert "987654321" not in caught.value.summary
    assert "Secret message" not in caught.value.summary


def test_a_200_carrying_an_error_body_is_still_an_error() -> None:
    client, _, _ = _client(httpx.Response(200, json={"error": {"code": 100}}))
    with pytest.raises(SyncError, match="renamed or removed"):
        client.get("label", "x", {})


def test_network_failures_say_so_after_retrying() -> None:
    client, _, _ = _client(*[httpx.ConnectError("down") for _ in range(5)])
    with pytest.raises(SyncError) as caught:
        client.get("label", "x", {})
    assert caught.value.error_type == "meta_unreachable"


# --- Finding the accounts -----------------------------------------------------------------


def _fake(body: dict[str, Any]) -> FakeGraphClient:
    return FakeGraphClient(lambda label, path, params: body)


def test_the_one_page_and_its_instagram_account_are_found_from_the_token() -> None:
    accounts = find_accounts(_fake(fixture("me_accounts")))
    assert (accounts.page_id, accounts.instagram_id) == (PAGE_ID, IG_ID)
    assert accounts.page_token == PAGE_TOKEN
    assert PAGE_TOKEN not in repr(accounts)


@pytest.mark.parametrize("count", [0, 2])
def test_any_number_of_pages_but_one_fails_the_run(count: int) -> None:
    page = fixture("me_accounts")["data"][0]
    with pytest.raises(SyncError) as caught:
        find_accounts(_fake({"data": [page] * count}))
    assert caught.value.error_type == "meta_accounts"
    assert f"sees {count} Pages" in caught.value.summary


def test_a_page_with_no_instagram_account_is_found_without_one() -> None:
    page = fixture("me_accounts")["data"][0]
    del page["instagram_business_account"]
    assert find_accounts(_fake({"data": [page]})).instagram_id is None
