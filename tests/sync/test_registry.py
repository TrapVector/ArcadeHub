"""The registry builds each scheduled source; the Meta ones fail cleanly with no token."""

import httpx
import pytest

from arcadehub.adapters.secrets import FakeSecrets, Secret
from arcadehub.sources.meta.client import HttpGraphClient, MissingTokenClient
from arcadehub.sync.registry import SCHEDULED, _meta_client, build_source
from arcadehub.sync.source import SyncError


def test_every_scheduled_source_builds_under_its_own_name() -> None:
    http = httpx.Client()
    secrets = FakeSecrets({Secret.META_TOKEN: "synthetic-token"})
    assert SCHEDULED == ("bank_holidays", "meta_page", "instagram")  # append only
    for name in SCHEDULED:
        assert build_source(name, http, secrets).name == name


def test_the_meta_client_uses_the_token_from_the_secrets() -> None:
    client = _meta_client(httpx.Client(), FakeSecrets({Secret.META_TOKEN: "synthetic-token"}))
    assert isinstance(client, HttpGraphClient)


def test_r1_6_with_no_token_a_meta_run_fails_saying_which_secret_is_missing() -> None:
    client = _meta_client(httpx.Client(), FakeSecrets({}))
    assert isinstance(client, MissingTokenClient)
    with pytest.raises(SyncError) as caught:
        client.get("Finding the Page", "me/accounts", {})
    assert caught.value.error_type == "meta_token"
    assert "ARCADEHUB_META_TOKEN" in caught.value.summary


def test_an_unknown_source_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown source"):
        build_source("nope", httpx.Client(), FakeSecrets({}))
