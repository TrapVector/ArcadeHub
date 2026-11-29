"""Secrets the services need, behind one small interface.

Everywhere, secrets arrive as environment variables. In production, Cloud Run fills
them from Secret Manager when an instance starts (docs/decisions.md, task 3), so there is
one code path. `FakeSecrets` is for tests.
"""

import os
from collections.abc import Mapping
from enum import StrEnum
from typing import Protocol


class Secret(StrEnum):
    MCP_TOKEN = "ARCADEHUB_MCP_TOKEN"
    READER_DATABASE_URL = "ARCADEHUB_READER_DATABASE_URL"
    CONTEXT_DATABASE_URL = "ARCADEHUB_CONTEXT_DATABASE_URL"


class MissingSecretError(Exception):
    """A secret isn't set. The message names the variable, never a value."""

    def __init__(self, secret: Secret) -> None:
        super().__init__(f"{secret.value} isn't set.")
        self.secret = secret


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
