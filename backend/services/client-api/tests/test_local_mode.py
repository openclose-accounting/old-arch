import pytest

from clientapi.local_mode import local_mode
from clientapi import deps
from fastapi import HTTPException
from starlette.requests import Request


def test_local_mode_is_off_by_default(monkeypatch):
    monkeypatch.delenv("OPEN_CLOSE_LOCAL_MODE", raising=False)
    assert local_mode() is False


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_local_mode_accepts_only_explicit_local_database(monkeypatch, host):
    monkeypatch.setenv("OPEN_CLOSE_LOCAL_MODE", "1")
    monkeypatch.setenv("OPEN_CLOSE_SINGLE_DATABASE", "1")
    monkeypatch.setenv("CONTROL_PLANE_DATABASE_URL", f"host={host} dbname=test user=test")
    assert local_mode() is True


@pytest.mark.parametrize("dsn,single", [("host=remote.example dbname=test", "1"), ("host=localhost hostaddr=192.0.2.1", "1"), ("", "1"), ("host=localhost", "0")])
def test_local_mode_rejects_remote_or_missing_database(monkeypatch, dsn, single):
    monkeypatch.setenv("OPEN_CLOSE_LOCAL_MODE", "1")
    monkeypatch.setenv("OPEN_CLOSE_SINGLE_DATABASE", single)
    monkeypatch.setenv("CONTROL_PLANE_DATABASE_URL", dsn)
    with pytest.raises(ValueError):
        local_mode()


@pytest.mark.parametrize("peer,token,expected", [("127.0.0.1", "test-token", None), ("127.0.0.1", None, 401), ("192.0.2.1", "test-token", 403)])
def test_local_mode_preserves_internal_token_and_loopback_boundary(monkeypatch, peer, token, expected):
    monkeypatch.setenv("OPEN_CLOSE_LOCAL_MODE", "1")
    monkeypatch.setenv("OPEN_CLOSE_SINGLE_DATABASE", "1")
    monkeypatch.setenv("CONTROL_PLANE_DATABASE_URL", "host=localhost dbname=test user=test")
    monkeypatch.setenv("CLIENT_API_SECRET", "test-token")
    request = Request({"type": "http", "method": "GET", "path": "/cases", "headers": [],
                       "scheme": "http", "server": ("localhost", 8000), "client": (peer, 12345), "query_string": b""})
    if expected is None:
        deps.require_internal_caller(request, token)
    else:
        with pytest.raises(HTTPException) as error:
            deps.require_internal_caller(request, token)
        assert error.value.status_code == expected


def test_api_prepares_orchestration_imports_even_without_embedded_worker(monkeypatch):
    from clientapi import embedded_worker
    from clientapi.api import app
    from fastapi.testclient import TestClient

    calls = []
    monkeypatch.setattr(embedded_worker, "_ensure_harness_importable", lambda: calls.append("harness"))
    monkeypatch.setattr(embedded_worker, "start", lambda: calls.append("worker"))
    monkeypatch.setattr(embedded_worker, "stop", lambda handle: None)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
    assert calls == ["harness", "worker"]
