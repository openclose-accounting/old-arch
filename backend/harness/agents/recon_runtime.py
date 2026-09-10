"""recon_runtime.py — file-role matching and cell access for the live recon
path.

WHAT THIS IS NOW. Only four things in here are reachable, all of them imported by
`recon_adapter.py` (the live worker `orch/run.py` dispatches to): `FILE_NAMES`,
`match_file_roles()`, `_cellstore()` and `_gate_detail()`. There is no runtime
loop left in this module despite the name — see "what was removed" below.

  - `FILE_NAMES` / `match_file_roles()` map a case's real uploaded filenames
    onto the four roles (SS/SPA/CIH/CCR) the CellStore is keyed by.
  - `_cellstore()` builds a CellStore from `case_workbooks` through the Store
    port, so it runs identically against Postgres and a JsonStore root.
  - `_gate_detail()` expands harness.run_subA's terse exit_name into what the
    gate actually checked, derived from the HarnessResult transcript.

`TIE_CATALOG` and `CROSS_TIE_CATALOG` used to live here too and are GONE. They
were seven hand-mapped ties for one case, compiled into the application, which
made the constant both the plan and the only executable description of it: a
recon it did not name could not run, and every case got the same seven. The
coordinates now ride on each recon's own `recon_data.spec`, seeded per case from
a spec pack (`pipeline/recon_specs.py`) and read back through
`contracts/recon_spec.py`. The deleted constants are preserved verbatim at
`archive/backend/tie-catalogue/recon_runtime_tie_catalog.py`.

WHAT WAS REMOVED, and why it is not a behaviour change. This module used to also
hold the v2 event-driven runtime: `handle()`, `_ToolContext` (the eight tools
agent_recon's loop called), `session_digest()`, `_bootstrap()`, and the
`_append_jsonl`/`_write_json`/`_write_tie_stage` writers for the
`cases/<id>/p3/session-N/` tree. Every one of those was reached through exactly
one caller — `session_loop.drain_session`, driven by the old disk-backed session
surface. That surface is archived, so the whole set became unreachable: 767 of
998 lines with no path from any live entry point.

`recon_adapter.py` had already stopped using it deliberately (see its own note:
it does NOT go through `_ToolContext`, precisely because that wrote the legacy
tree). So the live recon path never ran this code; removing it changes nothing
that executes.

The full original is preserved at
`archive/backend/agents-legacy-v1/recon_runtime_full.py` — read that, not git
history, if you need the v2 tool loop back.

The name is now a misnomer and a rename is warranted; it is kept only because
`recon_adapter.py` and a guard test import this path, and a rename is churn
better spent in one deliberate commit.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "services" / "p3-reconciliation"))
sys.path.insert(0, str(ROOT / "backend" / "harness" / "agents"))

from contracts.dispatch import Anchor, Selector, SideSpec, Tie, Transform  # noqa: E402
from contracts.outcome import VERDICT_REQUIRED_FIELDS  # noqa: E402

from cellstore import CellStore  # noqa: E402

from pipeline.db_runner import fetch_workbook, list_workbooks  # noqa: E402


CASE_ID = "chua-a-2026-02"
FILE_NAMES = {
    "SS": "chua-a-Sales-Summary-Feb'26.xlsx",
    "SPA": "chua-a-Sales-Payment-Analysis-Feb'26.xlsx",
    "CIH": "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx",
    "CCR": "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx",
}


# ------------------------------------------------------------- file matching
# A live case's real uploaded filenames diverge from FILE_NAMES's exact demo
# strings (different prefix, punctuation, casing) while still describing the
# same four documents — matched by keyword instead of exact string so a
# case's own uploads resolve to the same four roles `_cellstore` needs.

_ROLE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "CCR": ("credit", "card"),
    "CIH": ("cash", "hand"),
    "SPA": ("sales", "payment"),
    "SS": ("sales", "summary"),
}


def match_file_roles(filenames: dict[str, str]) -> dict[str, str]:
    """`{file_id: filename}` -> `{role: file_id}` for the four tie-catalogue
    roles (SS/SPA/CIH/CCR).

    A role matches a filename when every one of its keywords appears in the
    lowercased name — e.g. "CREDIT CARD RECONCILITION 2026 - CBSB" matches
    CCR. A filename matching more than one role, or a role matched by more
    than one filename, is DROPPED rather than guessed: a wrong role
    assignment would silently point a tie at the wrong workbook, which is
    worse than reporting the role as still missing.
    """
    by_role: dict[str, list[str]] = {role: [] for role in _ROLE_KEYWORDS}
    for file_id, filename in filenames.items():
        norm = filename.lower()
        for role, keywords in _ROLE_KEYWORDS.items():
            if all(kw in norm for kw in keywords):
                by_role[role].append(file_id)
    return {role: ids[0] for role, ids in by_role.items() if len(ids) == 1}


# ------------------------------------------------------------------ gate detail

def _gate_detail(result, *, reexecuted: bool = True) -> dict:
    """Expands harness.run_subA's terse exit_name into what the gate
    actually checked and why, derived from the HarnessResult transcript it
    already produces.

    `reexecuted` is what the caller passed as `run_subA`'s `reexecute_fn`:
    True for a real `verifier.reexecute`, False for `NOT_APPLICABLE`. It has
    to be told, because the transcript records only that the gate accepted —
    not which of its checks ran. Reporting a skipped re-execution as "pass"
    is exactly the kind of check-that-never-ran R-56 was raised to kill, so a
    kind with no two-sided day grid to re-derive — `internal_consistency`
    (single-file targets, no counterpart side), `lag` (a same-file sum at
    day offsets, not a `Tie`), `cross_tie_resolve` (compares OTHER RECONS,
    not cells) — reports `not_applicable` instead.
    """
    proposed = next((t["proposed_outcome"] for t in result.transcript if "proposed_outcome" in t), None)
    detail = {"gate_function": "agents.harness.run_subA (design.md sec 7.4's mediated exit loop)",
              "exit": result.exit_name, "exit_code": result.exit_code, "checks": []}
    if proposed is None:
        detail["checks"].append({
            "check": "schema", "result": "skipped",
            "note": f"worker exited via {result.exit_name!r} before proposing an outcome — the "
                    "gate's schema check only runs once a worker returns a proposed outcome"})
        return detail

    verdict = proposed["verdict"]
    rejected = any(t.get("exit") == "gate_rejected" for t in result.transcript)
    schema_check = {
        "check": "schema",
        "description": "verdict-conditional required fields present (contracts/outcome.py VERDICT_REQUIRED_FIELDS)",
        "verdict_checked": verdict,
        "required_fields": list(VERDICT_REQUIRED_FIELDS.get(verdict, ())),
        "result": "fail" if rejected else "pass"}
    if rejected:
        schema_check["errors"] = next(t["errors"] for t in result.transcript if t.get("exit") == "gate_rejected")
    detail["checks"].append(schema_check)

    numeric_verdicts = ("MATCHED", "MATCHED_WITH_EXPLANATIONS", "LABEL_MISMATCH_RESOLVED",
                        "STRUCTURAL_MISPARSE_RESOLVED")
    if not rejected and verdict in numeric_verdicts and not reexecuted:
        detail["checks"].append({
            "check": "reexecution",
            "description": "re-run reported numbers against source cells (harness.py's reexecute_fn), "
                            "numeric verdicts only",
            "result": "not_applicable",
            "note": "this dispatch had no two-sided day grid to re-derive (no executable `Tie`), "
                    "so run_subA was passed NOT_APPLICABLE and the check did not run"})
    elif not rejected and verdict in numeric_verdicts:
        detail["checks"].append({
            "check": "reexecution",
            "description": "re-run reported numbers against source cells (harness.py's reexecute_fn), "
                            "numeric verdicts only",
            # R-56: this used to read "not_configured" because recon_runtime
            # passed reexecute_fn=None and the check had never once executed.
            # It is wired now — kinds with a Tie get verifier.reexecute, kinds
            # without get the explicit NOT_APPLICABLE sentinel — so reaching
            # this branch un-rejected means the numbers were re-derived from
            # the source cells and agreed.
            "result": "pass",
            "note": "re-executed against source cells via verifier.reexecute"})
    return detail


# ------------------------------------------------------------------- cell layer

def _cellstore(store, case_id: str = CASE_ID) -> CellStore:
    """The workbooks, out of `case_workbooks` — never off disk.

    This used to read `tests/fixtures/input/*.xlsx` directly, which made the
    recon runtime depend on a checkout rather than on the case it was handed.
    The bytes now come through the port, so this works identically against
    Postgres and against a JsonStore root (`case_workbooks` is Bucket 1 in both,
    `b1-raw/input/{id}` on disk).

    Matched by FILENAME rather than by `file_profiles.key`: `file_profiles` is
    empty on a freshly seeded organization — nothing mints it yet
    (`dashboard.md` P-01) — so keying off it would break on exactly the cases
    this is meant to run against. `case_workbooks.filename` is written by
    `put_workbook` at upload and is always there.
    """
    fetched: dict[str, tuple[str, bytes]] = {
        file_id: fetch_workbook(store, case_id=case_id, file_id=file_id)
        for file_id in list_workbooks(store, case_id=case_id)
    }
    roles = match_file_roles({fid: name for fid, (name, _blob) in fetched.items()})

    missing = sorted(set(FILE_NAMES) - set(roles))
    if missing:
        # Loudly, and here. A CellStore built without SS fails later inside
        # `index_range` with a KeyError that says nothing about the real cause.
        raise FileNotFoundError(
            f"case {case_id!r} is missing workbooks for roles {missing} — matched "
            f"{sorted(roles)} out of uploaded filenames "
            f"{sorted(name for _fid, (name, _b) in fetched.items())}; "
            f"upload them with pipeline.db_runner.put_workbook()"
        )

    blobs = {role: fetched[file_id][1] for role, file_id in roles.items()}
    cs = CellStore(blobs)
    cs.index_range("SS", "Sheet1", "P9:AN36")
    cs.index_range("CCR", "MBB MERCHANT STATEMENT", "C675:N702")
    cs.index_range("CCR", "SINOPAY MERCHANT STATEMENT", "C675:T702")
    cs.index_range("CCR", "SUMMARY ", "A1:E22")
    return cs
