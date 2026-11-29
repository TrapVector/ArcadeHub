import socket

import pytest

from arcadehub.db.health import DatabaseUnavailableError, check_reachable


def test_reachable_database_passes(migrated_database_url: str) -> None:
    check_reachable(migrated_database_url)


def test_unreachable_database_raises_without_connection_details() -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"host=127.0.0.1 port={port} dbname=secretdb user=secretuser"
    with pytest.raises(DatabaseUnavailableError) as caught:
        check_reachable(url, connect_timeout_s=2)
    assert str(caught.value) == ""
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__
