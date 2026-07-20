from fastapi.testclient import TestClient

from clientapi import api as api_module
from clientapi import joins
from clientapi.api import app

client = TestClient(app)


def test_get_cases_lists_fixtures():
    resp = client.get("/cases")
    assert resp.status_code == 200
    cases = resp.json()["cases"]
    assert "chua-a-2026-02" in cases
    assert "mike-a-2024" in cases


def test_freshness_chua():
    resp = client.get("/cases/chua-a-2026-02/freshness")
    assert resp.status_code == 200
    assert "token" in resp.json()


def test_patterns_chua_status_filter():
    resp = client.get("/cases/chua-a-2026-02/patterns", params={"status": "flagged"})
    assert resp.status_code == 200
    data = resp.json()["patterns"]
    assert len(data) > 0
    assert all(p["bucket"] == "flagged" for p in data)


def test_pattern_detail_ok():
    patterns = client.get("/cases/chua-a-2026-02/patterns").json()["patterns"]
    pid = patterns[0]["pattern_id"]
    resp = client.get(f"/cases/chua-a-2026-02/patterns/{pid}")
    assert resp.status_code == 200
    assert "member_leaves" in resp.json()


def test_pattern_detail_404():
    resp = client.get("/cases/chua-a-2026-02/patterns/does-not-exist")
    assert resp.status_code == 404


def test_measures_chua_has_monetary_sums():
    resp = client.get("/cases/chua-a-2026-02/measures")
    assert resp.status_code == 200
    data = resp.json()
    monetary = [m for m in data["measures"] if m.get("value_sum") is not None]
    assert len(monetary) > 0
    assert len(data["pinned"]) == 2


def test_status_split_chua():
    resp = client.get("/cases/chua-a-2026-02/status-split")
    assert resp.status_code == 200
    counts = resp.json()["summary"]["counts"]
    assert sum(counts.values()) > 0


def test_mike_endpoints_are_sane():
    for path in (
        "/cases/mike-a-2024/patterns",
        "/cases/mike-a-2024/measures",
        "/cases/mike-a-2024/status-split",
    ):
        resp = client.get(path)
        assert resp.status_code == 200


def test_unknown_case_is_404():
    resp = client.get("/cases/does-not-exist/patterns")
    assert resp.status_code == 404


def test_case_summary_chua():
    resp = client.get("/cases/chua-a-2026-02/case-summary")
    assert resp.status_code == 200
    data = resp.json()
    assert data["records"] == 4961
    assert "token" in data


def test_case_summary_mike():
    resp = client.get("/cases/mike-a-2024/case-summary")
    assert resp.status_code == 200


def test_refresh_force_rewrites_even_when_summary_token_unchanged(tmp_path, mike_dir, monkeypatch):
    """Distinguishes POST /refresh (unconditional) from GET /status-split
    (conditional on the recorded token) — corrupt the on-disk output after
    an initial write, confirm GET leaves it alone but POST fixes it."""
    import shutil

    dest = tmp_path / "mike-refresh-copy"
    shutil.copytree(mike_dir, dest)
    monkeypatch.setattr(api_module, "_case_dir", lambda case_id: dest)

    api_module.post_refresh(case_id="mike-refresh")
    assigned_path = dest / "client" / "status" / "assigned.json"
    assigned_path.write_text("[]")

    stale_read = api_module.get_status_split(case_id="mike-refresh")
    assert stale_read["assigned"] == []

    refreshed = api_module.post_refresh(case_id="mike-refresh")
    assert refreshed["assigned"] != []


def test_recon_summary_chua():
    resp = client.get("/cases/chua-a-2026-02/recon-legacy/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ties"]["confirmed"] == 2
    assert "token" in data


def test_recon_ties_chua():
    resp = client.get("/cases/chua-a-2026-02/recon-legacy/ties")
    assert resp.status_code == 200
    assert len(resp.json()["ties"]) == 10


def test_recon_tie_detail_ok_and_404():
    resp = client.get("/cases/chua-a-2026-02/recon-legacy/ties/T-COM-001")
    assert resp.status_code == 200
    assert resp.json()["status"] == "rejected"

    resp_404 = client.get("/cases/chua-a-2026-02/recon-legacy/ties/does-not-exist")
    assert resp_404.status_code == 404


def test_recon_exceptions_chua():
    resp = client.get("/cases/chua-a-2026-02/recon-legacy/exceptions")
    assert resp.status_code == 200
    assert len(resp.json()["exceptions"]) == 1


def test_recon_coverage_chua():
    resp = client.get("/cases/chua-a-2026-02/recon-legacy/coverage")
    assert resp.status_code == 200
    assert "unusable_by_reason" in resp.json()


def test_recon_session_ok_and_404():
    resp = client.get("/cases/chua-a-2026-02/recon-legacy/sessions/R-1")
    assert resp.status_code == 200
    assert resp.json()["session_id"] == "R-1"

    resp_404 = client.get("/cases/chua-a-2026-02/recon-legacy/sessions/R-999")
    assert resp_404.status_code == 404


def test_recon_planner_session_chua():
    resp = client.get("/cases/chua-a-2026-02/recon-legacy/planner-session")
    assert resp.status_code == 200


def test_recon_mike_endpoints_are_sane():
    for path in (
        "/cases/mike-a-2024/recon-legacy/summary",
        "/cases/mike-a-2024/recon-legacy/ties",
        "/cases/mike-a-2024/recon-legacy/exceptions",
        "/cases/mike-a-2024/recon-legacy/coverage",
    ):
        resp = client.get(path)
        assert resp.status_code == 200


def test_findings_chua():
    resp = client.get("/cases/chua-a-2026-02/findings")
    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"]["total"] == len(data["findings"])
    assert len(data["findings"]) == len(data["p3_findings"]) + len(data["p4_findings"])
    assert "token" in data


def test_refresh_regenerates_findings(tmp_path, mike_dir, monkeypatch):
    import shutil

    dest = tmp_path / "mike-findings-refresh"
    shutil.copytree(mike_dir, dest)
    monkeypatch.setattr(api_module, "_case_dir", lambda case_id: dest)

    refreshed = api_module.post_refresh(case_id="mike-findings")
    assert refreshed["findings_summary"]["total"] > 0
    assert (dest / "client" / "audit" / "findings.json").exists()


def test_bugs_routes_roundtrip(tmp_path, mike_dir, monkeypatch):
    import shutil

    dest = tmp_path / "mike-bugs"
    shutil.copytree(mike_dir, dest)
    monkeypatch.setattr(api_module, "_case_dir", lambda case_id: dest)

    empty = api_module.get_bugs(case_id="mike-bugs")
    assert empty["bugs"] == []
    assert "wrong_pairing" in empty["categories"]

    pattern_id = api_module.get_patterns(case_id="mike-bugs")["patterns"][0]["pattern_id"]
    bug = api_module.post_bug(
        case_id="mike-bugs",
        payload={
            "refs": {"pattern_id": pattern_id},
            "category": "wrong_measure",
            "title": "route roundtrip",
            "description": "",
        },
    )
    assert bug["bug_id"] == "bug-1"
    assert bug["snapshot"]["pattern"]["pattern_id"] == pattern_id

    patched = api_module.patch_bug(case_id="mike-bugs", bug_id="bug-1", payload={"status": "closed"})
    assert patched["status"] == "closed"

    exported = api_module.post_bugs_export(case_id="mike-bugs", payload={"bug_ids": ["bug-1"]})
    assert f"pattern `{pattern_id}`" in exported["markdown"]
    assert (dest / exported["path"]).exists()


def test_transaction_journey_ok_and_404():
    resp = client.get("/cases/chua-a-2026-02/transactions/1d53e6f1")
    assert resp.status_code == 200
    data = resp.json()
    assert data["current"]["measure"] == "cash_on_hand.receipts"
    assert "token" in data

    resp_404 = client.get("/cases/chua-a-2026-02/transactions/does-not-exist")
    assert resp_404.status_code == 404


def test_no_p4_case_serves_all_endpoints(no_p4_dir, monkeypatch):
    """Proves the endpoint code path against a case that never ran p4 —
    the fixture isn't reachable via HTTP routing (it lives in a tmp dir,
    not under the real cases/ root), so we point _case_dir straight at it
    and call the route functions directly."""
    monkeypatch.setattr(api_module, "_case_dir", lambda case_id: no_p4_dir)

    patterns = api_module.get_patterns(case_id="no-p4")
    assert len(patterns["patterns"]) > 0

    measures = api_module.get_measures(case_id="no-p4")
    assert "measures" in measures

    split = api_module.get_status_split(case_id="no-p4")
    assert sum(split["summary"]["counts"].values()) > 0

    recon_summary = api_module.get_recon_summary(case_id="no-p4")
    assert recon_summary["ties"] == {"confirmed": 0, "rejected": 0, "insufficient": 0}

    recon_ties = api_module.get_recon_ties(case_id="no-p4")
    assert recon_ties["ties"] == []

    recon_exceptions = api_module.get_recon_exceptions(case_id="no-p4")
    assert recon_exceptions["exceptions"] == []

    recon_coverage = api_module.get_recon_coverage(case_id="no-p4")
    assert "unusable_by_reason" in recon_coverage

    any_txn_id = next(iter(joins.build_join2(no_p4_dir)))
    journey = api_module.get_transaction_journey(case_id="no-p4", txn_id=any_txn_id)
    assert journey["ties"] == []

    findings = api_module.get_findings(case_id="no-p4")
    p4_kinds = {f["kind"] for f in findings["p4_findings"]}
    assert findings["p3_findings"]  # p3 ran, so p3 findings exist
    # p4 never ran: no p4 finding may fire off missing artifacts
    assert p4_kinds == set()
