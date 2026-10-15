import subprocess

import pytest

from store.tests.conftest import dsn


def test_explicit_test_database_is_yielded_without_container_commands(monkeypatch):
    monkeypatch.setenv("PGSTORE_TEST_DSN", "synthetic-test-dsn")
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: pytest.fail("unexpected container command"))

    fixture = dsn.__wrapped__()
    assert next(fixture) == "synthetic-test-dsn"
    with pytest.raises(StopIteration):
        next(fixture)
