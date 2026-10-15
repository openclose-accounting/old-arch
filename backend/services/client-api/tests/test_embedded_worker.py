from __future__ import annotations

from clientapi.embedded_worker import _embedded_worker_organizations


def test_embedded_worker_uses_configured_organization_in_single_database_mode(monkeypatch):
    monkeypatch.setenv("OPEN_CLOSE_SINGLE_DATABASE", "1")
    monkeypatch.setenv("OPEN_CLOSE_DEV_ORGANIZATION_ID", "organization-test")

    assert _embedded_worker_organizations() == ["organization-test"]


def test_embedded_worker_discovers_organizations_in_multi_tenant_mode(monkeypatch):
    monkeypatch.delenv("OPEN_CLOSE_SINGLE_DATABASE", raising=False)

    assert _embedded_worker_organizations() is None
