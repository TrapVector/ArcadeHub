import json

import pytest

from arcadehub.adapters.secrets import (
    BadSecretError,
    DbLogin,
    EnvSecrets,
    FakeSecrets,
    MissingSecretError,
    Secret,
    database_url,
)


def test_env_secrets_reads_the_named_variable() -> None:
    secrets = EnvSecrets({"ARCADEHUB_MCP_TOKEN": "synthetic-token"})
    assert secrets.get(Secret.MCP_TOKEN) == "synthetic-token"


@pytest.mark.parametrize("environ", [{}, {"ARCADEHUB_MCP_TOKEN": ""}])
def test_env_secrets_missing_or_empty_names_the_variable_only(environ: dict[str, str]) -> None:
    with pytest.raises(MissingSecretError, match=r"^ARCADEHUB_MCP_TOKEN isn't set\.$"):
        EnvSecrets(environ).get(Secret.MCP_TOKEN)


def test_fake_secrets_behaves_like_env_secrets() -> None:
    fake = FakeSecrets({Secret.MCP_TOKEN: "synthetic-token"})
    assert fake.get(Secret.MCP_TOKEN) == "synthetic-token"
    with pytest.raises(MissingSecretError):
        fake.get(Secret.DB_URLS)


SYNTHETIC_URLS = {
    "reader": "postgresql://reader:synthetic-pw-1@db.invalid/x",
    "context": "postgresql://context:synthetic-pw-2@db.invalid/x",
    "ingest": "postgresql://ingest:synthetic-pw-3@db.invalid/x",
}


def _db_urls(value: str) -> FakeSecrets:
    return FakeSecrets({Secret.DB_URLS: value})


@pytest.mark.parametrize("login", list(DbLogin))
def test_database_url_takes_one_login_from_the_json(login: DbLogin) -> None:
    secrets = _db_urls(json.dumps(SYNTHETIC_URLS))
    assert database_url(secrets, login) == SYNTHETIC_URLS[login.value]


def test_database_url_needs_only_the_key_asked_for() -> None:
    secrets = _db_urls(json.dumps({"reader": SYNTHETIC_URLS["reader"]}))
    assert database_url(secrets, DbLogin.READER) == SYNTHETIC_URLS["reader"]
    with pytest.raises(BadSecretError, match=r"^ARCADEHUB_DB_URLS has no context URL\.$"):
        database_url(secrets, DbLogin.CONTEXT)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ('{"reader": "postgresql://synthetic-pw-9@db', "ARCADEHUB_DB_URLS isn't a JSON object."),
        ('"postgresql://synthetic-pw-9@db"', "ARCADEHUB_DB_URLS isn't a JSON object."),
        ('["postgresql://synthetic-pw-9@db"]', "ARCADEHUB_DB_URLS isn't a JSON object."),
        ('{"reader": ""}', "ARCADEHUB_DB_URLS has no reader URL."),
        ('{"reader": 5}', "ARCADEHUB_DB_URLS has no reader URL."),
        (
            '{"reader": "postgresql://synthetic-pw-9@db", "owner": "x"}',
            "ARCADEHUB_DB_URLS has unknown keys: owner.",
        ),
    ],
    ids=["bad-json", "string", "list", "empty", "not-text", "unknown-key"],
)
def test_bad_db_urls_name_the_variable_never_a_value(value: str, message: str) -> None:
    with pytest.raises(BadSecretError) as e:
        database_url(_db_urls(value), DbLogin.READER)
    assert str(e.value) == message
    assert "synthetic-pw" not in str(e.value)
    # Not chained to the JSON error, whose text quotes the input.
    assert e.value.__cause__ is None


def test_unset_db_urls_names_the_variable() -> None:
    with pytest.raises(MissingSecretError, match=r"^ARCADEHUB_DB_URLS isn't set\.$"):
        database_url(EnvSecrets({}), DbLogin.READER)
