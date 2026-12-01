"""Secrets the services need, behind one small interface.

Everywhere, secrets arrive as environment variables. In production, Cloud Run fills
them from Secret Manager when an instance starts (docs/decisions.md, task 3), so there is
one code path. `FakeSecrets` is for tests.

The database URLs come as one JSON object in ARCADEHUB_DB_URLS, `{"reader": …,
"context": …, "ingest": …}`, because Secret Manager holds them as one secret, `db-urls`
(docs/decisions.md, 2026-11-29, task 5). Each process takes only the key it needs.
Errors name the variable and key, never a value.
"""

import json
import os
from collections.abc import Mapping
from enum import StrEnum
from typing import Protocol


class Secret(StrEnum):
    MCP_TOKEN = "ARCADEHUB_MCP_TOKEN"
    IMPORT_TOKEN = "ARCADEHUB_IMPORT_TOKEN"
    DB_URLS = "ARCADEHUB_DB_URLS"
    GITHUB_TOKEN = "ARCADEHUB_GITHUB_TOKEN"  # github-issues-token: sync-failure issues
    META_TOKEN = "ARCADEHUB_META_TOKEN"  # meta-token: the Meta system user's token


class DbLogin(StrEnum):
    """The keys of ARCADEHUB_DB_URLS: one Neon login per group role (docs/schema.md)."""

    READER = "reader"
    CONTEXT = "context"
    INGEST = "ingest"


class MissingSecretError(Exception):
    """A secret isn't set. The message names the variable, never a value."""

    def __init__(self, secret: Secret) -> None:
        super().__init__(f"{secret.value} isn't set.")
        self.secret = secret


class BadSecretError(Exception):
    """A secret is set but unusable. The message names the variable, never a value."""


class Secrets(Protocol):
    def get(self, secret: Secret) -> str:
        """The secret's value. Raises MissingSecretError if it's unset or empty."""
        ...


class EnvSecrets:
    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        self._environ = os.environ if environ is None else environ

    def get(self, secret: Secret) -> str:
        value = self._environ.get(secret.value, "")
        if not value:
            raise MissingSecretError(secret)
        return value


class FakeSecrets:
    def __init__(self, values: Mapping[Secret, str]) -> None:
        self._values = dict(values)

    def get(self, secret: Secret) -> str:
        value = self._values.get(secret, "")
        if not value:
            raise MissingSecretError(secret)
        return value


def database_url(secrets: Secrets, login: DbLogin) -> str:
    """One login's connection string from ARCADEHUB_DB_URLS."""
    raw = secrets.get(Secret.DB_URLS)
    name = Secret.DB_URLS.value
    try:
        urls = json.loads(raw)
    except json.JSONDecodeError:
        # The decoder's message quotes the text near the error, so it isn't passed on.
        raise BadSecretError(f"{name} isn't a JSON object.") from None
    if not isinstance(urls, dict):
        raise BadSecretError(f"{name} isn't a JSON object.")
    unknown = sorted(set(urls) - {k.value for k in DbLogin})
    if unknown:
        raise BadSecretError(f"{name} has unknown keys: {', '.join(unknown)}.")
    url = urls.get(login.value)
    if not isinstance(url, str) or not url:
        raise BadSecretError(f"{name} has no {login.value} URL.")
    return url
