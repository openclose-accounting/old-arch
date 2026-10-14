"""test_routers.py — the database-backed routes, without a database.

What this proves and what it does not
-------------------------------------
PROVES: the wiring. That every path the frontend calls is registered, that each
one reaches the right `ReadModel` method with the right arguments, that the
tenancy dependency refuses an unscoped request, and that the validation at the
boundary (`status` enum, paired ref filters) rejects before any SQL runs.

DOES NOT PROVE: the SQL. Every query in `read_model.py` is stubbed here. The
queries are proven against a real Postgres in `store/tests/` — the same split
`test_pg_store.py` and the disk suites already use, and the reason this file can
run in 40ms with no container.

`dependency_overrides` on `deps.tenant` is the seam. That the whole surface can
be faked at ONE function is the useful signal: it means no route resolves a
organization on its own, which is the property `T-01` asks for.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from clientapi import deps
from clientapi.api import app

# `backend/` reaches sys.path at runtime, so `store` is not importable at
# collection time. The webhook tests need the real routing exceptions.
deps.ensure_store_importable()
from store.port import FileDeletionConflict  # noqa: E402

ORG = "org_test"
HEADERS = {"X-Clerk-Organization-Id": ORG, "X-Clerk-User-Id": "user_2abc"}


class FakeRead:
    """Records calls, returns shapes. Every method the routers touch."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def _log(self, *args):
        self.calls.append(args)

    def list_cases(self):
        self._log("list_cases")
        return [{"case_id": "chua-a-2026-02", "mode": "accounting", "overview": {}}]

    def get_case(self, case_id):
        self._log("get_case", case_id)
        return {"case_id": case_id, "mode": "accounting"} if case_id == "c1" else None

    def list_sessions(self, case_id):
        self._log("list_sessions", case_id)
        return [{"session_id": "session-1", "title": "t", "phase": "inactive"}]

    def next_session_number(self, case_id):
        return 3

    def next_case_number(self):
        return 7

    def list_files(self, case_id):
        self._log("list_files", case_id)
        return [{"file_id": "file-001", "prepped": True}]

    def file_demo(self, case_id, file_id):
        self._log("file_demo", case_id, file_id)
        return {"file": file_id, "sheets": []} if file_id == "file-001" else None

    def get_relationships(self, case_id):
        self._log("get_relationships", case_id)
        return {"plan": [], "relationships": []}

    def get_relationship(self, case_id, relationship_id):
        self._log("get_relationship", case_id, relationship_id)
        return {"id": relationship_id} if relationship_id == "relationship-001" else None

    def list_questions(self, case_id, status=None):
        self._log("list_questions", case_id, status)
        return []

    def list_findings(self, case_id, since=0):
        self._log("list_findings", case_id, since)
        return []

    def list_notes(self, case_id, ref_type=None, ref_id=None):
        self._log("list_notes", case_id, ref_type, ref_id)
        return []

    def get_transaction(self, case_id, transaction_id):
        self._log("get_transaction", case_id, transaction_id)
        return {"transaction_id": transaction_id} if transaction_id == "t1" else None

    def audit_trail(self, case_id, ref_type=None, ref_id=None):
        self._log("audit_trail", case_id, ref_type, ref_id)
        return []

    def get_chat(self, case_id, session_id):
        self._log("get_chat", case_id, session_id)
        return {"session_id": session_id, "turns": []} if session_id == "session-1" else None

    def get_streaming(self, case_id, session_id, since=0):
        self._log("get_streaming", case_id, session_id, since)
        return None

    def organization_profile(self):
        return {"organization_id": "org-1", "entity_type": "sdn-bhd",
                "country": "MY", "client_notes": []}

    def list_members(self):
        return [{"user_id": "usr-001", "email": "a@b.c"}]

    def user_by_clerk_id(self, clerk_user_id):
        return {"user_id": "usr-001"} if clerk_user_id == "user_2abc" else None

    def legal_terms_acceptance(self, user_id, *, terms_version, terms_sha256):
        self._log("legal_terms_acceptance", user_id, terms_version, terms_sha256)
        return None


class FakeStore:
    def __init__(self) -> None:
        self.writes: list[tuple] = []
        self.appends: list[tuple] = []
        self.turns: list[dict] = []
        self.renamed_sessions: list[tuple] = []
        self.exists_calls = 0
        self.legal_acceptances: list[dict] = []

    def exists(self, artifact, **kw):
        # Only "c1" is a real case, and only "session-1" a real session on it —
        # everything else 404s through `require_case` / `rename_session`.
        self.exists_calls += 1
        if artifact == "session_metadata":
            return kw.get("case_id") == "c1" and kw.get("session") == "session-1"
        return kw.get("case_id") == "c1"

    def read(self, artifact, **kw):
        return self.turns

    def write(self, artifact, record, **kw):
        self.writes.append((artifact, record, kw))

    def append(self, artifact, entry, **kw):
        self.appends.append((artifact, entry, kw))
        return len(self.appends)

    def rename_session(self, case_id, session_id, title):
        self.renamed_sessions.append((case_id, session_id, title))
        return True

    def record_legal_terms_acceptance(self, user_id, *, terms_version,
                                      terms_sha256, acceptance_method):
        from datetime import datetime, timezone

        row = {
            "acceptance_id": len(self.legal_acceptances) + 1,
            "user_id": user_id,
            "terms_version": terms_version,
            "terms_sha256": terms_sha256,
            "accepted_at": datetime.now(timezone.utc),
            "acceptance_method": acceptance_method,
        }
        self.legal_acceptances.append(row)
        return row



class FakeRef:
    organization_id = "org-1"
    name = "Test Organization"
    schema_version = "001"
    db_status = "ready"
    region_id = "ap-southeast-1"


@pytest.fixture(autouse=True)
def _clear_case_cache():
    """`require_case` memoises existence per (organization, case) at module
    scope, so without this one test's proof would satisfy the next one's
    `require_case` and a route that never checked would look like it had."""
    deps._CASE_CACHE.clear()
    yield
    deps._CASE_CACHE.clear()


@pytest.fixture()
def fake():
    read, store = FakeRead(), FakeStore()

    def _tenant():
        return deps.Tenant(organization_id="org-1", ref=FakeRef(), store=store, read=read)

    app.dependency_overrides[deps.tenant] = _tenant
    yield read, store
    app.dependency_overrides.clear()


@pytest.fixture()
def client(fake):
    return TestClient(app)


# --- tenancy ---------------------------------------------------------------


def test_case_routes_refuse_without_organization_header(monkeypatch):
    """The whole point of `T-01`, as a test: no organization, no data.

    No dependency override here — this exercises the real `deps.tenant`, and it
    must refuse BEFORE any router body runs. A 401 rather than an empty list is
    the difference between "you are not scoped" and "your organization has no
    cases", and only one of those is true.
    """
    # The live local app may intentionally use one explicit development
    # database. This test proves the production tenancy boundary, so disable
    # that development-only bypass for the duration of the assertion.
    monkeypatch.delenv("OPEN_CLOSE_SINGLE_DATABASE", raising=False)
    with TestClient(app) as c:
        for path in ("/cases", "/cases/c1", "/cases/c1/workspace",
                     "/cases/c1/files", "/settings"):
            assert c.get(path).status_code == 401, path


def test_health_is_public_process_liveness():
    """Health probes must work before caller and tenant configuration exists."""

    with TestClient(app) as c:
        response = c.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_every_frontend_path_is_registered():
    """`lib/api/*.ts` is the contract; this is the list, spelled out.

    Written as literals rather than derived from the app, so that deleting a
    route breaks this test instead of quietly agreeing with itself.
    """
    paths = app.openapi()["paths"]
    for p in (
        "/cases",
        "/cases/{case_id}",
        "/cases/{case_id}/sessions",
        "/cases/{case_id}/sessions/{session_id}",
        "/cases/{case_id}/sessions/{session_id}/chat",
        "/cases/{case_id}/sessions/{session_id}/chat/streaming",
        "/cases/{case_id}/sessions/{session_id}/turns",
        "/cases/{case_id}/sessions/{session_id}/stop",
        "/cases/{case_id}/files",
        "/cases/{case_id}/files/{file_id}/demo",
        "/cases/{case_id}/workspace",
        "/cases/{case_id}/relationships/{relationship_id}",
        "/cases/{case_id}/questions",
        "/cases/{case_id}/findings",
        "/cases/{case_id}/notes",
        "/cases/{case_id}/transactions/{transaction_id}",
        "/cases/{case_id}/audit",
        "/settings",
        "/members/me",
        "/legal/terms",
        "/legal/terms/status",
        "/legal/terms/accept",
        "/onboarding/status",
        "/onboarding/start",
    ):
        assert p in paths, p


def test_terms_document_is_public_and_hashed():
    from clientapi.legal_terms import TERMS_SHA256, TERMS_VERSION

    with TestClient(app) as c:
        response = c.get("/legal/terms")
    assert response.status_code == 200
    body = response.json()
    assert body["version"] == TERMS_VERSION
    assert body["sha256"] == TERMS_SHA256
    assert "not an accounting firm" in body["markdown"]


def test_terms_acceptance_is_member_scoped_and_versioned(client, fake):
    read, store = fake

    status = client.get("/legal/terms/status", headers=HEADERS)
    assert status.status_code == 200
    assert status.json()["accepted"] is False
    assert read.calls[-1][0] == "legal_terms_acceptance"

    accepted = client.post("/legal/terms/accept", headers=HEADERS)
    assert accepted.status_code == 200
    body = accepted.json()
    assert body["status"] == "accepted"
    assert len(store.legal_acceptances) == 1
    assert store.legal_acceptances[0]["acceptance_method"] == "explicit_checkbox"


def test_terms_acceptance_refuses_without_member_identity(client):
    response = client.get(
        "/legal/terms/status",
        headers={"X-Clerk-Organization-Id": ORG},
    )
    assert response.status_code == 401


@pytest.fixture
def real_orch_run():
    import importlib
    from clientapi.embedded_worker import _ensure_harness_importable

    _ensure_harness_importable()
    return importlib.import_module("orch.run")


def test_stop_route_forwards_case_and_session(client, monkeypatch, real_orch_run):
    calls = []

    def stop_session(store, case_id, *, session):
        calls.append((store, case_id, session))
        return ["turn-001"]

    monkeypatch.setattr(real_orch_run, "stop_session", stop_session)
    response = client.post(
        "/cases/c1/sessions/session-1/stop",
        headers=HEADERS,
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True, "stopped": ["turn-001"]}
    assert len(calls) == 1
    assert calls[0][1:] == ("c1", "session-1")


def test_stop_route_requires_authenticated_member(client):
    response = client.post(
        "/cases/c1/sessions/session-1/stop",
        headers={"X-Clerk-Organization-Id": ORG},
    )

    assert response.status_code == 401


def test_stop_route_returns_404_for_unknown_session(client):
    response = client.post(
        "/cases/c1/sessions/session-missing/stop",
        headers=HEADERS,
    )

    assert response.status_code == 404


def test_stop_route_concludes_turn_and_prevents_execution(client, fake, tmp_path, monkeypatch, real_orch_run):
    from store.json_store import JsonStore

    read, _ = fake
    store = JsonStore(tmp_path)
    store.write("case_metadata", {"case_id": "c1", "name": "Test case"},
                case_id="c1", by_entity="system")
    turn_id = real_orch_run.write_turn(store, "c1", text="reconcile", session="session-1")
    app.dependency_overrides[deps.tenant] = lambda: deps.Tenant(
        organization_id="org-1", ref=FakeRef(), store=store, read=read,
    )
    monkeypatch.setattr(real_orch_run.llm_client, "_openai_client",
                        lambda: pytest.fail("stopped turn attempted provider access"))

    response = client.post("/cases/c1/sessions/session-1/stop", headers=HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["stopped"] == [turn_id]
    outcome = real_orch_run.trigger(store, "c1", turn_id, session="session-1")
    assert outcome["routing"] == "already_handled"
    assert len(store.list_ids("orch_submitTo_user", case_id="c1")) == 1
    repeated = client.post("/cases/c1/sessions/session-1/stop", headers=HEADERS)
    assert repeated.json()["stopped"] == []
    assert not store.is_stop_requested(case_id="c1", session="session-1", turn_id=turn_id)


def test_pdf_upload_marks_profile_uploaded_while_import_job_is_queued(monkeypatch):
    """The profile and the durable job have different lifecycle states.

    The database permits `uploaded` before the importer starts; `queued` is
    a workflow-job state, not a file-profile state. Keeping that distinction at
    this boundary prevents a real Postgres check violation on every PDF upload.
    """
    from clientapi.routers import files as files_router

    class UploadRead(FakeRead):
        def next_file_number(self, case_id):
            return 1

    class UploadStore(FakeStore):
        def __init__(self):
            super().__init__()
            self.ingested = []

        def list_ids(self, artifact, **kwargs):
            return []

        def ingest_raw(self, artifact, record, **kwargs):
            self.ingested.append((artifact, record, kwargs))

    read, store = UploadRead(), UploadStore()

    def _tenant():
        return deps.Tenant(organization_id="org-1", ref=FakeRef(), store=store, read=read)

    app.dependency_overrides[deps.tenant] = _tenant
    jobs = []

    def fake_ensure_job(*args, **kwargs):
        jobs.append(kwargs)
        return {"job_id": "job-1"}

    monkeypatch.setattr(files_router, "ensure_job", fake_ensure_job)
    try:
        with TestClient(app) as c:
            response = c.post(
                "/cases/c1/files",
                headers=HEADERS,
                data={"outlets": "bank", "pdf_profile": "invoice"},
                files={"files": ("statement.pdf", b"%PDF-synthetic", "application/pdf")},
            )
            assert response.status_code == 201
            profile = next(record for artifact, record, _ in store.writes
                            if artifact == "file_profiles")
            assert profile["processing_status"] == "uploaded"
            assert profile["outlet"] == "bank"
            assert jobs[0]["parameters"]["profile"] == "invoice"

            store.writes.clear()
            store.ingested.clear()
            rejected = c.post(
                "/cases/c1/files",
                headers=HEADERS,
                files=[
                    ("files", ("valid.pdf", b"%PDF-synthetic", "application/pdf")),
                    ("files", ("bad.txt", b"not-supported", "text/plain")),
                ],
            )
            assert rejected.status_code == 415
            assert store.writes == [] and store.ingested == []
    finally:
        app.dependency_overrides.pop(deps.tenant, None)


# --- reads -----------------------------------------------------------------


def test_list_cases(client, fake):
    read, _ = fake
    body = client.get("/cases", headers=HEADERS).json()
    assert body["cases"][0]["case_id"] == "chua-a-2026-02"
    assert ("list_cases",) in read.calls


def test_unknown_case_is_404_not_empty(client):
    """A case id from another organization must not read as "exists but empty"."""
    assert client.get("/cases/nope/workspace", headers=HEADERS).status_code == 404
    assert client.get("/cases/nope/files", headers=HEADERS).status_code == 404


def test_require_case_memoises_within_an_organization(client, fake):
    """The second request must not re-ask the database whether c1 exists."""
    _, store = fake
    for _ in range(3):
        assert client.get("/cases/c1/files", headers=HEADERS).status_code == 200
    assert store.exists_calls == 1, "existence should be proven once, then cached"


def test_require_case_cache_is_scoped_to_one_organization(fake):
    """THE safety property. A case proven real in one organization must never
    satisfy `require_case` for another — that is precisely the cross-tenant
    leak the check exists to prevent, and a cache keyed on `case_id` alone
    would reintroduce it while looking like an optimisation."""
    read, store = fake

    def _tenant_a():
        return deps.Tenant(organization_id="org-1", ref=FakeRef(), store=store, read=read)

    # Same store, but this organization has no such case.
    class EmptyStore(FakeStore):
        def exists(self, artifact, **kw):
            self.exists_calls += 1
            return False

    other = EmptyStore()

    def _tenant_b():
        return deps.Tenant(organization_id="org-2", ref=FakeRef(), store=other, read=read)

    app.dependency_overrides[deps.tenant] = _tenant_a
    with TestClient(app) as c:
        assert c.get("/cases/c1/files", headers=HEADERS).status_code == 200

    app.dependency_overrides[deps.tenant] = _tenant_b
    with TestClient(app) as c:
        assert c.get("/cases/c1/files", headers=HEADERS).status_code == 404
    assert other.exists_calls == 1, "org-2 must be made to prove it for itself"


def test_deleting_a_case_forgets_its_cached_existence(client, fake):
    """Otherwise the deleted case answers 200-with-nothing until the TTL."""
    _, store = fake
    assert client.get("/cases/c1/files", headers=HEADERS).status_code == 200
    assert ("org-1", "c1") in deps._CASE_CACHE
    deps.forget_case("org-1", "c1")
    assert ("org-1", "c1") not in deps._CASE_CACHE


def test_file_demo_404_when_not_extracted(client):
    assert client.get("/cases/c1/files/file-001/demo", headers=HEADERS).status_code == 200
    assert client.get("/cases/c1/files/file-999/demo", headers=HEADERS).status_code == 404


def test_file_delete_maps_durable_conflict_to_409(client, fake, monkeypatch):
    """A safe deletion refusal is a client-visible conflict, not a 500."""
    _, store = fake
    from clientapi.routers import files as files_router
    monkeypatch.setattr(files_router, "_cancel_extraction_job", lambda *_args: False)

    def refuse(case_id, file_id):
        raise FileDeletionConflict("file is used by an approved reconciliation relationship")

    store.delete_file = refuse
    response = client.delete(
        "/cases/c1/files/file-001",
        headers={**HEADERS, "X-Clerk-Org-Role": "org:admin"},
    )
    assert response.status_code == 409
    assert "approved reconciliation" in response.json()["detail"]


def test_cancel_does_not_rewrite_a_completed_pdf_import(fake, monkeypatch):
    _, store = fake
    profile = {
        "file_id": "file-001", "source_type": "pdf", "content_hash": "hash",
        "canonical_document_id": "doc-001", "processing_status": "imported",
    }
    store.read = lambda artifact, **_kwargs: profile if artifact == "file_profiles" else None

    from clientapi.routers import files as files_router
    monkeypatch.setattr(
        files_router, "ensure_job",
        lambda *_args, **_kwargs: pytest.fail("completed import must not be canceled"),
    )
    tenant = deps.Tenant(
        organization_id="org-1", ref=FakeRef(), store=store, read=FakeRead(),
    )

    assert not files_router._cancel_extraction_job(tenant, "c1", "file-001")


def test_questions_status_filter_is_passed_through(client, fake):
    read, _ = fake
    client.get("/cases/c1/questions?status=open", headers=HEADERS)
    assert ("list_questions", "c1", "open") in read.calls


def test_questions_rejects_unknown_status(client):
    """422 at the boundary, not a 500 from the enum cast downstream."""
    assert client.get("/cases/c1/questions?status=bogus",
                      headers=HEADERS).status_code == 422


def test_findings_since_is_a_cursor(client, fake):
    read, _ = fake
    client.get("/cases/c1/findings?since=12", headers=HEADERS)
    assert ("list_findings", "c1", 12) in read.calls


@pytest.mark.parametrize("path", ["/cases/c1/notes", "/cases/c1/audit"])
def test_half_a_reference_is_rejected(client, path):
    """`ref_type` alone would silently widen to "every note of this type"."""
    assert client.get(f"{path}?ref_type=transaction", headers=HEADERS).status_code == 422
    assert client.get(f"{path}?ref_id=t1", headers=HEADERS).status_code == 422
    assert client.get(f"{path}?ref_type=transaction&ref_id=t1",
                      headers=HEADERS).status_code == 200


def test_settings_joins_both_databases(client):
    body = client.get("/settings", headers=HEADERS).json()
    # control plane
    assert body["organization"]["name"] == "Test Organization"
    assert body["health"]["db_status"] == "ready"
    # tenant database
    assert "country" not in body["organization"], \
        "country belongs to case metadata, not the organization profile"
    assert body["members"][0]["user_id"] == "usr-001"


# --- writes ----------------------------------------------------------------


def test_post_turn_writes_a_user_turn_attributed_to_the_actor(client, fake):
    _, store = fake
    resp = client.post("/cases/c1/sessions/session-1/turns",
                       headers=HEADERS, json={"text": "why is CV50 unmatched?"})
    assert resp.status_code == 202
    assert resp.json()["turn_id"] == "turn-001"

    artifact, entry, kw = store.appends[0]
    assert artifact == "turns"
    assert entry["type"] == "user"
    # NOT `by_user_id`: the column is gone from `turns`. The human is on the
    # session (`session_metadata.user_id`, stamped by create_session), and the
    # session id is what ties this row to them.
    assert "by_user_id" not in entry
    assert kw["by_entity"] == "human"
    assert kw["session"] == "session-1"


def test_post_turn_refuses_without_an_actor(client):
    """The actor is still resolved on this route even though nothing it returns
    is written — it is what refuses a caller who is not a member of this
    organization, and that check belongs on a write."""
    resp = client.post("/cases/c1/sessions/session-1/turns",
                       headers={"X-Clerk-Organization-Id": ORG},
                       json={"text": "hi"})
    assert resp.status_code == 401


def test_post_turn_404s_on_unknown_session(client):
    assert client.post("/cases/c1/sessions/session-9/turns",
                       headers=HEADERS, json={"text": "hi"}).status_code == 404


@pytest.fixture()
def orch_run(monkeypatch):
    """`orch.run`, importable the way `embedded_worker` makes it in the live app
    (`backend/harness` on the path), with `stop_session` recorded rather than run."""
    import sys
    from pathlib import Path

    harness = str(Path(__file__).resolve().parents[3] / "harness")
    if harness not in sys.path:
        sys.path.insert(0, harness)
    from orch import run as R

    calls = []

    def stop_session(store, case_id, *, session):
        calls.append((case_id, session))
        return ["turn-003"]

    monkeypatch.setattr(R, "stop_session", stop_session)
    return calls


def test_stop_session_concludes_the_session_s_open_turns(client, orch_run):
    resp = client.post("/cases/c1/sessions/session-1/stop", headers=HEADERS)
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "stopped": ["turn-003"]}
    assert orch_run == [("c1", "session-1")]


def test_stop_session_refuses_without_an_actor(client):
    """Same posture as `post_turn`: gated even though nothing here is a case
    read — stopping someone else's organization's turn is not a read either."""
    resp = client.post("/cases/c1/sessions/session-1/stop",
                       headers={"X-Clerk-Organization-Id": ORG})
    assert resp.status_code == 401


def test_stop_session_404s_on_unknown_session(client):
    assert client.post("/cases/c1/sessions/session-9/stop",
                       headers=HEADERS).status_code == 404


def test_create_session_mints_a_domain_valid_id(client, fake):
    _, store = fake
    resp = client.post("/cases/c1/sessions", headers=HEADERS, json={"title": "Q1 review"})
    assert resp.status_code == 201
    # `session_ref` is `^session-[0-9]+$` — a timestamped id would be rejected
    # by the domain, so this asserts the format and not just uniqueness.
    assert resp.json()["session_id"] == "session-3"
    assert store.writes[0][1]["phase"] == "active-last-24-hr"
    # The session is where the human is recorded — every session-scoped row
    # resolves through this one field instead of carrying its own copy.
    assert store.writes[0][1]["user_id"] == "usr-001"   # from the Clerk header


def test_rename_session_updates_the_title(client, fake):
    _, store = fake
    resp = client.patch("/cases/c1/sessions/session-1", headers=HEADERS,
                        json={"title": "February card reconciliation"})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"session_id": "session-1", "title": "February card reconciliation"}
    assert store.renamed_sessions == [("c1", "session-1", "February card reconciliation")]


def test_rename_session_404s_on_unknown_session(client):
    assert client.patch("/cases/c1/sessions/session-9", headers=HEADERS,
                        json={"title": "x"}).status_code == 404


def test_rename_session_404s_on_unknown_case(client):
    assert client.patch("/cases/nope/sessions/session-1", headers=HEADERS,
                        json={"title": "x"}).status_code == 404


def test_rename_session_refuses_without_an_actor(client):
    """Same posture as `post_turn`: a rename is a write, so `ActorDep` still
    runs even though nothing it returns lands in the row itself."""
    resp = client.patch("/cases/c1/sessions/session-1",
                        headers={"X-Clerk-Organization-Id": ORG},
                        json={"title": "x"})
    assert resp.status_code == 401


def test_rename_session_rejects_an_empty_title(client):
    assert client.patch("/cases/c1/sessions/session-1", headers=HEADERS,
                        json={"title": ""}).status_code == 422


def test_create_case_writes_the_row_and_mints_the_id(client, fake):
    """The id is minted from `next_case_number`, and the five config-derived columns
    are snapshotted rather than invented — that was the 501's second blocker."""
    _, store = fake
    resp = client.post("/cases", headers=HEADERS, json={
        # `name`, not `case_id`: the id is minted by the system, never supplied.
        "name": "Chua A – Feb 2026", "mode": "accounting",
        "entity_type": "sole_trader", "country": "MY",
        "period_start": "2026-01-01", "period_end": "2026-01-31",
    })
    assert resp.status_code == 201, resp.text
    # `case-NNN`, zero-padded, following the `case` ref_type — not the name.
    assert resp.json()["case_id"] == "case-007"

    artifact, row = store.writes[0][0], store.writes[0][1]
    assert artifact == "case_metadata"
    assert row["case_id"] == "case-007"
    assert row["name"].startswith("Chua A")
    # Read out of `contracts/registry` by the same loader
    # `seed_dev.build_case_metadata` uses. Presence is the assertion; the values are
    # the shipped config's business, not this route's.
    for col in ("registry_version", "measures"):
        assert row[col], col


def test_create_case_accepts_no_period_and_no_files(client, fake):
    """Both optional as of the 2026-08-11 migration, and `/case/new` sends neither.

    `files` omitted entirely rather than `[]` — the two must not differ.
    """
    _, store = fake
    resp = client.post("/cases", headers=HEADERS, json={
        "name": "Chua A", "mode": "accounting",
        "entity_type": "sole_trader", "country": "MY",
    })
    assert resp.status_code == 201, resp.text
    assert store.writes[0][1]["period_start"] is None
    assert store.writes[0][1]["period_end"] is None

    # ...and explicit nulls are the same request, not a different one.
    resp = client.post("/cases", headers=HEADERS, json={
        "name": "Chua A", "mode": "accounting",
        "entity_type": "sole_trader", "country": "MY",
        "period_start": None, "period_end": None, "files": None,
    })
    assert resp.status_code == 201, resp.text


def test_create_case_refuses_declared_files_rather_than_dropping_them(client):
    """A filename is not a workbook. There is no upload route yet, so accepting a
    `files` list would return 201 for a case whose files silently do not exist."""
    resp = client.post("/cases", headers=HEADERS, json={
        "name": "Chua A", "mode": "accounting",
        "entity_type": "sole_trader", "country": "MY",
        "files": [{"filename": "ledger.xlsx", "outlet": None}],
    })
    assert resp.status_code == 501
    assert "blocked_on" in resp.json()["detail"]


def test_create_case_rejects_an_unknown_mode(client):
    """No registry declares it, so there is nothing to snapshot. 400, not 500 — and
    not a row carrying an invented `measures`."""
    resp = client.post("/cases", headers=HEADERS, json={
        "name": "Chua A", "mode": "bookkeeping",
        "entity_type": "sole_trader", "country": "MY",
    })
    assert resp.status_code == 400


def test_create_case_rejects_half_a_period(client):
    """`case_metadata_period_pair` in the schema; a 422 here so the user sees the field
    name instead of a Postgres check violation rendered as a 500."""
    for body in (
        {"period_start": "2026-01-01"},
        {"period_end": "2026-01-31"},
    ):
        resp = client.post("/cases", headers=HEADERS, json={
            "name": "Chua A", "mode": "accounting",
            "entity_type": "sole_trader", "country": "MY", **body,
        })
        assert resp.status_code == 422, body


def test_create_case_rejects_a_backwards_period(client):
    """The other half of `case_metadata_period`. Checked before the 501 so a period that
    could never be stored is never reported as merely 'not implemented'."""
    resp = client.post("/cases", headers=HEADERS, json={
        "name": "Chua A", "mode": "accounting",
        "entity_type": "sole_trader", "country": "MY",
        "period_start": "2026-01-31", "period_end": "2026-01-01",
    })
    assert resp.status_code == 422


def test_create_case_rejects_a_caller_supplied_id(client):
    """Supplying `case_id` is a 422, not a silently ignored field.

    The whole point of minting ids here is that a caller cannot choose one; a
    model that quietly dropped an unexpected `case_id` would let a frontend go on
    believing it had named the case.
    """
    resp = client.post("/cases", headers=HEADERS, json={
        "case_id": "chosen-by-hand", "name": "n", "mode": "accounting",
        "period_start": "2026-01-01", "period_end": "2026-01-31", "files": [],
    })
    assert resp.status_code == 422


# --- the Clerk webhook -----------------------------------------------------
#
# Not covered by the `tenant` override above: the webhook resolves its
# organization from the request BODY, because the caller is Clerk rather than a
# browser session. So these patch the router instead.


class FakeConn:
    """Records every statement `webhooks.py`'s control-plane writes execute,
    matching `psycopg`'s `conn.execute(sql, params)` / `conn.commit()` shape."""

    def __init__(self, sink: list[tuple]):
        self._sink = sink

    def execute(self, sql, params=()):
        self._sink.append((sql, params))
        return self

    def commit(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeControlPool:
    def __init__(self):
        self.executed: list[tuple] = []

    def connection(self):
        return FakeConn(self.executed)


class FakeRouter:
    def __init__(self, read, store, *, resolve_error=None):
        self._read, self._store, self._error = read, store, resolve_error
        self.resolved: list[str] = []
        self.invalidated = []
        self._control_pool = FakeControlPool()

    def resolve_organization(self, clerk_organization_id):
        self.resolved.append(clerk_organization_id)
        if self._error:
            raise self._error
        return FakeRef()

    def read_model_for(self, organization_id):
        return self._read

    def store_for(self, organization_id):
        return self._store

    def invalidate_organization(self, ref_or_id=None):
        self.invalidated.append(ref_or_id)


class IngestStore(FakeStore):
    def __init__(self):
        super().__init__()
        self.ingested: list[tuple] = []

    def ingest_raw(self, artifact, record, *, case_id=None, id=None):
        self.ingested.append((artifact, record, id))


class UsersRead(FakeRead):
    """A `users` table with one known member, and an id allocator."""

    def __init__(self, existing=("user_2abc",)):
        super().__init__()
        self._existing = set(existing)

    def user_by_clerk_id(self, clerk_user_id):
        return {"user_id": "usr-001"} if clerk_user_id in self._existing else None

    def next_user_number(self):
        return 7


@pytest.fixture()
def hook(monkeypatch):
    from clientapi.routers import webhooks

    read, store = UsersRead(), IngestStore()
    router = FakeRouter(read, store)
    monkeypatch.setattr(webhooks, "get_router", lambda: router)
    return router, read, store


MEMBERSHIP = {
    "clerk_organization_id": "org_1",
    "type": "organizationMembership.created",
    "data": {"public_user_data": {
        "user_id": "user_2new", "identifier": "new@b.c",
        "first_name": "Nadia", "last_name": "K"}},
}


def test_webhook_creates_a_user_with_a_freshly_minted_id(hook):
    _, _, store = hook
    with TestClient(app) as c:
        body = c.post("/webhooks/clerk", json=MEMBERSHIP).json()
    assert body == {"status": "created", "user_id": "usr-007", "organization_id": "org-1"}

    artifact, record, user_id = store.ingested[0]
    assert artifact == "users"          # Bucket 1 — via ingest_raw, never write()
    assert user_id == "usr-007"
    assert record == {"clerk_user_id": "user_2new", "email": "new@b.c",
                      "first_name": "Nadia", "last_name": "K"}


def test_webhook_updates_rather_than_minting_a_second_id(hook):
    """A repeat event must not split one person's history across two `usr-NNN`."""
    _, _, store = hook
    event = {**MEMBERSHIP, "data": {"public_user_data": {
        "user_id": "user_2abc", "identifier": "a@b.c",
        "first_name": "Ada", "last_name": "L"}}}
    with TestClient(app) as c:
        body = c.post("/webhooks/clerk", json=event).json()
    assert body["status"] == "updated"
    assert body["user_id"] == "usr-001"
    assert store.ingested[0][2] == "usr-001"


def test_webhook_picks_the_primary_email_from_a_user_event(hook):
    _, _, store = hook
    event = {
        "clerk_organization_id": "org_1",
        "type": "user.updated",
        "data": {
            "id": "user_2new",
            "primary_email_address_id": "idb",
            "email_addresses": [
                {"id": "ida", "email_address": "old@b.c"},
                {"id": "idb", "email_address": "primary@b.c"},
            ],
            "first_name": "N", "last_name": "K",
        },
    }
    with TestClient(app) as c:
        assert c.post("/webhooks/clerk", json=event).status_code == 200
    assert store.ingested[0][1]["email"] == "primary@b.c"


def test_webhook_never_deletes_a_user(hook):
    """`users` rows are FK targets for every by_user_id in the database."""
    _, _, store = hook
    with TestClient(app) as c:
        body = c.post("/webhooks/clerk", json={
            "clerk_organization_id": "org_1",
            "type": "organizationMembership.deleted",
            "data": {"public_user_data": {"user_id": "user_2abc"}},
        }).json()
    assert body["status"] == "ignored"
    assert store.ingested == []


def test_webhook_soft_deletes_an_organization(hook):
    """`organization.deleted` sets `organizations.status = 'deleted'` — never a
    DELETE, and never touches the tenant database — and invalidates the
    router's cache so the change is visible immediately, not after the TTL."""
    router, _, _ = hook
    with TestClient(app) as c:
        body = c.post("/webhooks/clerk", json={
            "clerk_organization_id": "org_1", "type": "organization.deleted", "data": {},
        }).json()
    assert body == {"status": "deleted", "organization_id": "org-1"}

    sql, params = router._control_pool.executed[0]
    assert "update organizations set status = 'deleted'" in sql
    assert params == ("org-1",)
    assert len(router.invalidated) == 1


def test_webhook_ignores_unhandled_event_types(hook):
    _, _, store = hook
    with TestClient(app) as c:
        body = c.post("/webhooks/clerk", json={
            "clerk_organization_id": "org_1", "type": "session.created", "data": {},
        }).json()
    assert body["status"] == "ignored"
    assert store.ingested == []


def test_webhook_acknowledges_an_unprovisioned_organization(monkeypatch):
    """202-shaped, not 4xx: this fires between sign-up and onboarding, and a
    4xx would make Clerk retry an event that can never succeed."""
    from clientapi.routers import webhooks
    from store import routing as R

    router = FakeRouter(UsersRead(), IngestStore(),
                        resolve_error=R.UnknownOrganization("nope"))
    monkeypatch.setattr(webhooks, "get_router", lambda: router)
    with TestClient(app) as c:
        resp = c.post("/webhooks/clerk", json=MEMBERSHIP)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"


def test_webhook_asks_clerk_to_retry_while_provisioning(monkeypatch):
    """503 so the event is redelivered — provisioning finishes in seconds, and
    dropping it would leave the member permanently absent."""
    from clientapi.routers import webhooks
    from store import routing as R

    router = FakeRouter(UsersRead(), IngestStore(),
                        resolve_error=R.OrganizationNotReady("org-1", "pending", "db"))
    monkeypatch.setattr(webhooks, "get_router", lambda: router)
    with TestClient(app) as c:
        assert c.post("/webhooks/clerk", json=MEMBERSHIP).status_code == 503


def test_organization_created_forwards_the_creators_profile(monkeypatch):
    """The Next handler attaches `creator`; without it the first member was
    seeded with a null name and email."""
    from clientapi import onboarding

    scheduled = []
    monkeypatch.setattr(onboarding, "start_provisioning",
                        lambda bg, **kw: scheduled.append(kw) or {"status": "provisioning"})
    from clientapi.routers import webhooks
    monkeypatch.setattr(webhooks, "start_provisioning", onboarding.start_provisioning)

    with TestClient(app) as c:
        resp = c.post("/webhooks/clerk", json={
            "clerk_organization_id": "org_new",
            "type": "organization.created",
            "data": {"id": "org_new", "name": "Wong & Partners", "created_by": "user_2new"},
            "creator": {"email": "w@p.c", "first_name": "Wei", "last_name": "Wong"},
        })
    assert resp.status_code == 200
    assert scheduled == [{
        "clerk_organization_id": "org_new", "organization_name": "Wong & Partners",
        "clerk_user_id": "user_2new", "email": "w@p.c",
        "first_name": "Wei", "last_name": "Wong",
    }]


# --- the internal-caller check ---------------------------------------------
#
# Every `X-Clerk-*` header is believed, so the whole trust model rests on only
# the Next server being able to call. These run the REAL check.


@pytest.fixture()
def real_internal_check(monkeypatch):
    app.dependency_overrides.pop(deps.require_internal_caller, None)
    monkeypatch.setenv("CLIENT_API_SECRET", "s3cret")


@pytest.mark.parametrize("token", [None, "wrong"])
def test_internal_caller_refuses_without_the_secret(fake, real_internal_check, token):
    """Forged identity headers — including `org:admin` — get nothing."""
    headers = {**HEADERS, "X-Clerk-Org-Role": "org:admin"}
    if token:
        headers["X-Internal-Token"] = token
    with TestClient(app) as c:
        for path in ("/cases", "/settings", "/onboarding/status?clerk_organization_id=o"):
            assert c.get(path, headers=headers).status_code == 401, path
        assert c.post("/webhooks/clerk", json=MEMBERSHIP).status_code == 401


def test_internal_caller_admits_the_secret(fake, real_internal_check):
    with TestClient(app) as c:
        resp = c.get("/cases", headers={**HEADERS, "X-Internal-Token": "s3cret"})
    assert resp.status_code == 200


def test_internal_caller_fails_closed_when_unconfigured(fake, monkeypatch):
    app.dependency_overrides.pop(deps.require_internal_caller, None)
    monkeypatch.delenv("CLIENT_API_SECRET", raising=False)
    with TestClient(app) as c:
        assert c.get("/cases", headers={**HEADERS, "X-Internal-Token": ""}).status_code == 500


# --- /members/me -------------------------------------------------------------


@pytest.fixture()
def members(monkeypatch):
    read, store = UsersRead(), IngestStore()

    def _tenant():
        return deps.Tenant(organization_id="org-1", ref=FakeRef(), store=store, read=read)

    app.dependency_overrides[deps.tenant] = _tenant
    yield read, store
    app.dependency_overrides.pop(deps.tenant, None)


def test_ensure_member_writes_a_missing_row(members):
    """A member whose membership webhook never landed was 403'd on every
    write, forever. The page gate now writes their row first."""
    _, store = members
    with TestClient(app) as c:
        body = c.post("/members/me", json={"email": "n@b.c", "first_name": "N"},
                      headers={**HEADERS, "X-Clerk-User-Id": "user_2new"}).json()
    assert body == {"status": "created", "user_id": "usr-007"}
    assert store.ingested == [("users", {"clerk_user_id": "user_2new", "email": "n@b.c",
                                         "first_name": "N", "last_name": None}, "usr-007")]


def test_ensure_member_leaves_an_existing_row_alone(members):
    _, store = members
    with TestClient(app) as c:
        body = c.post("/members/me", json={}, headers=HEADERS).json()
    assert body == {"status": "exists", "user_id": "usr-001"}
    assert store.ingested == []


def test_ensure_member_needs_a_user(members):
    with TestClient(app) as c:
        resp = c.post("/members/me", json={},
                      headers={"X-Clerk-Organization-Id": ORG})
    assert resp.status_code == 401


# --- /onboarding --------------------------------------------------------------


def test_onboarding_status_answers_ready_from_the_route_cache(monkeypatch):
    """Every page gate calls this; a ready organization must not cost a fresh
    control-plane connection."""
    from clientapi import onboarding

    router = FakeRouter(UsersRead(), IngestStore())
    monkeypatch.setattr(onboarding, "get_router", lambda: router)
    with TestClient(app) as c:
        body = c.get("/onboarding/status?clerk_organization_id=org_1").json()
    assert body["status"] == "ready"
    assert body["name"] == "Test Organization"
    assert router.resolved == ["org_1"]


def test_onboarding_status_falls_back_when_not_routable(monkeypatch):
    from clientapi import onboarding
    from store import onboarding as onboarding_store
    from store import routing as R

    router = FakeRouter(UsersRead(), IngestStore(),
                        resolve_error=R.OrganizationNotReady("org-1", "pending", "db"))
    monkeypatch.setattr(onboarding, "get_router", lambda: router)
    monkeypatch.setattr(onboarding_store, "onboarding_status",
                        lambda cid: {"status": "provisioning", "step": 2})
    with TestClient(app) as c:
        body = c.get("/onboarding/status?clerk_organization_id=org_1").json()
    assert body == {"status": "provisioning", "step": 2}


def test_onboarding_start_schedules_only_what_it_claims(monkeypatch):
    """The claim is the guard: a lost claim reports status and schedules
    nothing, because every run mints a Neon project."""
    from store import onboarding as onboarding_store

    ran = []
    monkeypatch.setattr(onboarding_store, "run_onboarding", lambda **kw: ran.append(kw))
    monkeypatch.setattr(onboarding_store, "onboarding_status",
                        lambda cid: {"status": "provisioning"})
    body = {"clerk_organization_id": "org_1", "organization_name": "Acme",
            "clerk_user_id": "user_2abc", "email": "a@b.c"}

    monkeypatch.setattr(onboarding_store, "claim_provisioning", lambda **kw: "organization-acme")
    with TestClient(app) as c:
        assert c.post("/onboarding/start", json=body).json() == {
            "status": "provisioning", "organization_id": "organization-acme"}
    assert len(ran) == 1 and ran[0]["email"] == "a@b.c"

    monkeypatch.setattr(onboarding_store, "claim_provisioning", lambda **kw: None)
    with TestClient(app) as c:
        assert c.post("/onboarding/start", json=body).json() == {"status": "provisioning"}
    assert len(ran) == 1
