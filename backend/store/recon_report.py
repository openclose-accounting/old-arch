"""recon_report.py — `recon_data_report` for the stores that have no views.

Postgres derives this in SQL (`001_init.sql`, `create view recon_data_report`)
and `PgStore.read` returns the view's rows. `JsonStore` has no views, and the
artifact is registered `read_only=True` for **every** store (`layout.py:96`),
so `project._project_recon_report` skips writing it on disk as well — which
left `query_recons` reading a file nothing writes, and coming back empty on
every JSON-backed run.

The same pattern `findings.build_findings_log` already uses: a view the
relational store computes in SQL is a pure function everywhere else. One
builder, so the two definitions of a directory row cannot drift — and where
they must agree exactly is the pair of residual fields:

    residual_days  — WHICH days are off
    residuals      — the signed {day, diff} objects behind them

Netting one recon's residual against another's is arithmetic on those diffs.
With days alone the directory cannot tell a swap (+1736.00 against -1736.00 on
one day) from two unrelated variances, so every cross-family question meant
fetching each recon in full to reassemble what the directory already held.
"""

from __future__ import annotations


def build_recon_report(store, case_id: str) -> list[dict]:
    """One row per recon, folded with its LATEST attempt.

    `latest = results[-1]` mirrors the view's `order by attempt desc limit 1`
    deliberately: the directory row and the detail behind it must agree about
    which attempt is current, and two definitions of "latest" is how they stop
    agreeing (`read_model.get_recon` says the same in SQL).

    A recon with no result yet is a real state, not an omission — it keeps its
    row with nulls and empty lists, which is the LEFT JOIN in the view.
    """
    rows = []
    for rid in store.list_ids("recon_data_definition", case_id=case_id):
        defn = store.read("recon_data_definition", case_id=case_id, id=rid)
        results = store.read("recon_data_results", case_id=case_id, id=rid)
        latest = results[-1] if results else None
        residuals = (latest or {}).get("residuals") or []
        rows.append({
            "id": rid,
            "about": defn.get("about"),
            "recon_type": defn.get("recon_type"),
            "attempts": len(results),
            "latest_verdict": latest.get("verdict") if latest else None,
            "matched": latest.get("matched") if latest else None,
            "residual_days": [r.get("day") for r in residuals],
            "residuals": residuals,
        })
    return rows
