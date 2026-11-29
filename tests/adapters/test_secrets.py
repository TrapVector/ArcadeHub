import pytest

from arcadehub.adapters.secrets import EnvSecrets, FakeSecrets, MissingSecretError, Secret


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
        fake.get(Secret.READER_DATABASE_URL)
