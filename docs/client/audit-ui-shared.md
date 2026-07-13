# Audit UI — Shared Shell, Transaction Journey, Findings Feed (proposal)

**Status:** proposal, not built. This doc holds everything that is shared
between the per-phase audit specs — read it first, then the phase specs:

- `p3-audit-ui-spec.md` — pattern/measure audit (categorization)
- `p4-audit-ui-spec.md` — tie/exception audit (reconciliation)

It exists so the two phase specs don't each re-define the app shell, the
cross-phase transaction drill-down, the machine-readable findings files, or
the refresh semantics — one definition, two consumers.

## The three product goals (from the 2026-07-13 scope discussion)

1. **Easy for users to understand** — plain-language rendering, counts that
   don't lie, spreadsheet-shaped views where the source was a spreadsheet.
2. **Click open, and open, and open** — every number, id, and status chip is
   a link one level deeper, ending at a single transaction's full history
   from p1 extraction to the latest p4 flag. The human never has to open a
   JSON file or a second tool. One-stop shop.
3. **Easy for AI to audit** — every "area of improvement" the UI can show a
   human is *also* compiled into JSON files on disk, so a Claude Code
   session can read one findings file instead of re-deriving problems from
   seven pipeline artifacts.

**Scope fence for v1 (user decision, 2026-07-13):** dev mode — no user
accounts, no auth. **No editing of transactions** — the review-action write
path (p3's override/resolve/accept-suggestion) is spec'd but deferred; v1 is
read-only everywhere except the UI-owned `client/` directory (bugs, findings,
status split).

---

## App shell — one app, one case, phase tabs

```
┌ tax audit ── case: [ chua-a-2026-02 ▾ ] ──────────────── [ ⟳ Refresh ] ┐
│                                                                          │
│  [ Overview ]  [ Categorization (p3) ]  [ Reconciliation (p4) ]  [ Bugs ]│
│  ───────────                                                             │
│  ...active tab content...                                                │
└──────────────────────────────────────────────────────────────────────┘
```

- **Overview** = p3's Case Summary + p4's Recon Summary stacked — the two
  header components the phase specs define, shown together so "how healthy
  is this case" is one screen. Each segment click jumps into the owning tab
  with that filter applied.
- **Categorization** = `p3-audit-ui-spec.md`'s screens (Pattern Board,
  Measure Board, Pattern Detail, grid view).
- **Reconciliation** = `p4-audit-ui-spec.md`'s screens (Tie Board, Tie
  Detail, Exceptions & Client Questions, Coverage Board).
- **Bugs** = p3 spec's Bug Board, now case-wide: a bug can reference a
  `pattern_id` (p3) *or* a `tie_id`/`exception_id` (p4) — same
  `client/bugs.json` file, `refs` object instead of a bare `pattern_id`
  field (see p3 spec §Bug Board; the schema change is one field rename).
- **Transaction Journey** (below) is not a tab — it's a slide-over panel
  reachable from *any* transaction_id rendered anywhere in any tab.

---

## Refresh — the one button that makes everything current

Cases are re-run out from under the UI constantly — both phase specs hit
live mid-session drift while being written (p3: pattern counts changed
between reads; p4: `6_runs/` contains 11 stale session dirs from a run ten
minutes before the current one). The rule that follows:

1. **Nothing is ever cached across a pipeline rerun.** Every count in every
   screen is computed from disk at load time.
2. **The header shows a staleness banner** when any source file's `mtime` is
   newer than what the current view was computed from (the backend returns
   `source_mtimes` with every aggregate response; the UI polls a cheap
   `GET /cases/{id}/freshness` every ~10s, no data re-fetch until you ask).
3. **The ⟳ Refresh button** does one thing:
   `POST /cases/{id}/refresh` → the backend re-reads all pipeline artifacts,
   **regenerates every UI-owned output file** (`client/status/*`,
   `client/audit/*` — see Findings Feed below), and returns the new
   summaries. The UI then re-fetches whatever the active tab shows. So the
   on-disk JSON outputs are never staler than the last thing the human saw —
   goal 3's files and goal 1's screens update on the same click.

`client/audit/summary.json` and `client/status/summary.json` both record the
`mtime` of every source file they were computed from, and the backend also
auto-regenerates on read when a source is newer (same cheap-check pattern as
p3 spec's status split) — the button is for humans; the mtime check is the
safety net.

---

## Transaction Journey — the "open and open and open" terminus

Every drill-down chain in both phase specs bottoms out here. Given one
`transaction_id`, show **everything the pipeline ever did to it**, stage by
stage, newest state first summarized at top. This works because the
pipeline already keys everything on `transaction_id` from p2a2 §1 onward,
and each stage's numbered file carries the same id progressively enriched —
verified against the real chua record `1d53e6f1`:

```
┌ Transaction 1d53e6f1 ──────────────────────────────────── [× close] ┐
│ RM 280.20 · cash_on_hand.receipts · 2026-02-01 · PAV                 │
│ ⚑ requires_more_information (p4 recon, agent:R-1)                    │
│                                                                       │
│ ── WHERE IT LIVES ────────────────────────────────────────────────  │
│  file   chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx                 │
│  tab    CASH COLLECTION          cell  E8                            │
│  path   Sun Feb 01 2026 ... .DEBIT.CASHIER (RM)                      │
│                                                                       │
│ ── TIMELINE (one card per pipeline stage) ────────────────────────  │
│  p1   extracted            → r_chua-a-CASH-IN-HAND.../3_result.json  │
│  p2a2 §1 identity minted   → 1_records.json                          │
│  p2a2 §2 dims parsed       → period=2026-02-01 grain=day outlet=PAV  │
│  p2a2 §3 value attached    → 280.2 ("280.20")                        │
│  p2a2 §4 folded            → pattern e04547c2  [open pattern →]      │
│  p3   categorized          → cash_on_hand.receipts, by agent:C-3     │
│       (hints? suggestion?) → sections shown only if present          │
│  p4   fact table           → usable ✓ · in_period ✓ · role: leaf     │
│  p4   derivation graph     → no edges (this file's graph is empty)   │
│  p4   ties                 → rhs of T-CAS-004 (cash_custody,         │
│                              confirmed 27/28)  [open tie →]          │
│  p4   exception            → x-001: one_sided on 2026-02-01 — no lhs │
│                              counterpart  [open exception →]         │
│  p4   flagged              → requires_more_information, by agent:R-1 │
│       client question      → "…Was this period's source data         │
│                               captured?"                             │
│                                                                       │
│ ── EDIT LOG (verbatim) ───────────────────────────────────────────  │
│  agent:C-3  2026-07-12T18:35:33Z  categorize                         │
│  agent:R-1  2026-07-13T02:54:30Z  p4_recon_flag                      │
└───────────────────────────────────────────────────────────────────┘
```

**Where each card's data comes from — all files that already exist:**

| Stage card | Source | Join key |
|---|---|---|
| p1 extraction | `cases/<id>/p1/r_<file>/3_result.json` (+ `1_fidelity.json` for extraction confidence) | provenance (`source_file_name`/`tab`/`cell`) — p1 predates transaction_ids |
| p2a2 identity / dims / value | `p2a2/1_records.json`, `2_records_dims.json`, `3_records_values.json` | `transaction_id` |
| pattern membership | `p2a2/5_folded_shape.json` `member_ids` | `transaction_id` → `pattern_id` |
| p3 decision, hints, suggestion | `p3/4_pattern_decisions.json`, `2_repair_hints.json`, `5_repair_suggestions.json` | `pattern_id` |
| p4 fact row | `p4/1_fact_table.json` | `transaction_id` (`usable`, `unusable_reason`, `in_period`, `node_role`) |
| p4 graph edges | `p4/2_derivation_graph_<file>.json` | id in `edges[].parent`/`children` |
| p4 tie participation | `p4/4_tie_results.json` | id in any `instances[].lhs_ids`/`rhs_ids` |
| p4 exception | `p4/5_exceptions.json` + `6_outcome_maps.json` | id in `isolated_to` |
| final state + edit log | `p4/7_case_all_transactions.json` (fallback `p3/6_*`) | `transaction_id` |

**Rules:**

- The panel is **assembled server-side** (`GET
  /cases/{id}/transactions/{txn_id}`) — one request, one JSON, because the
  tie-participation lookup (scan all `instances[].lhs_ids/rhs_ids`) is the
  kind of join the frontend shouldn't re-implement. The backend indexes it
  once per load.
- Every id inside the panel is itself a link: `pattern` opens p3's Pattern
  Detail, `tie` opens p4's Tie Detail, `exception` opens p4's exception row,
  sibling member ids open *their* journeys. The chain never dead-ends.
- Stages that didn't touch the transaction (no hint, no suggestion, no
  exception) collapse — same rule as p3 spec's detail panel.
- The `edit_log` array is rendered verbatim at the bottom — it is the
  ground-truth spine the timeline cards decorate, and when a card and the
  edit log disagree, that disagreement is itself a finding (see below).

---

## Findings Feed — goal 3's output files

Everything wrong, incomplete, or suspicious that the UI can *show* is also
*written* to `cases/<case_id>/client/audit/` as structured JSON, regenerated
by every Refresh (and by the mtime safety net, and by a standalone CLI —
`python -m client_audit cases/<case_id>` — so it works right after
`make run` with no server, same pattern as p3 spec's status split).

```
cases/<case_id>/client/audit/
  summary.json        ← counts by phase × severity + generated_at + source mtimes
  p3_findings.json    ← categorization findings (kinds listed in p3 spec)
  p4_findings.json    ← reconciliation findings (kinds listed in p4 spec)
  findings.json       ← the merge, sorted severity-first — point Claude Code here
```

**One finding, one object — the schema both phase specs' generators emit:**

```json
{
  "finding_id": "p4:empty_derivation_graph:chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx",
  "phase": "p4",
  "kind": "empty_derivation_graph",
  "severity": "high",
  "title": "Derivation graph has zero edges (83 aggregate candidates unplaced)",
  "description": "p2a2 5_formula_edges.json carries 0 edges for the whole case and the heuristic pass verified nothing, so §5's backward walk cannot descend below tie grain for this file.",
  "refs": {
    "files": ["chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx"],
    "pattern_ids": [],
    "tie_ids": [],
    "transaction_ids": []
  },
  "for_agent": {
    "read": [
      "cases/chua-a-2026-02/p4/2_derivation_graph_chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx.json",
      "cases/chua-a-2026-02/p2a2/5_formula_edges.json"
    ],
    "suspect_code": ["backend/p2a2-case-prep (§3 formula extraction)", "backend/p4-reconciliation (§2 heuristic pass)"]
  },
  "suggested_action": "Determine whether the source .xlsx genuinely has no formulas or whether p2a2 §3 failed to extract them; if genuine, the §2 heuristic pass needs a label/adjacency rule for this sheet shape."
}
```

Schema rules:

- **`finding_id` is deterministic** — `<phase>:<kind>:<primary ref>` — so two
  Refreshes of the same state produce byte-identical findings, a rerun that
  fixes something makes its finding *disappear* (diffable with `git diff` /
  `jq`), and a Claude Code session can mark specific ids as addressed.
- **`severity`**: `high` (a result a human would call wrong or unusable),
  `medium` (coverage gap / unchecked area), `info` (deliberate but worth a
  glance — e.g. p3 skips). `summary.json` counts by phase × severity so "is
  this run OK" is a 10-line read.
- **`refs`** carries every id the finding implicates — each one resolvable
  through the UI (and through the journey endpoint) *and* through the raw
  files listed in `for_agent.read`.
- **`for_agent`** is the Claude-Code-facing half: exactly which artifacts to
  read and which component is the likely owner. `suggested_action` is one
  sentence, written by the generator's deterministic rules — never an LLM.
- The **kind taxonomies are owned by the phase specs** (p3 spec
  §Findings feed, p4 spec §Findings feed) so they version with the screens
  that render them.
- Findings are **derived, not stored** — the generator is a pure function of
  the pipeline artifacts, so there is no "resolve" state to manage in v1.
  Human-authored judgments live in `client/bugs.json` (Bug Board), which is
  the durable, snapshot-carrying complement to this derived feed.

**Relationship to p3's `client/status/` split:** unchanged and kept — the
status split is the *complete partition* of all patterns (good for "list
everything assigned"); the findings feed is the *exception report* (only
what needs attention, cross-phase, severity-ranked). Both regenerate on the
same Refresh.

---

## Architecture & API (consolidated)

Backend: one thin FastAPI service (grows from the ~150–250 lines in the p3
spec to maybe double with p4 + journey — still a read layer plus UI-owned
file writers, no database; the JSON files on disk are the database).
Frontend: **Next.js (App Router) + React + Tailwind + shadcn/ui** — the
user's default stack (decided 2026-07-13, closing the p3 spec's tooling
question). Routes: `/case/[id]` with tab state in the URL
(`?tab=recon&status=flagged` so any filtered view is shareable), journey as
an overlay route `/case/[id]/txn/[txnId]` (intercepting route rendering the
slide-over above the current tab) so a journey is deep-linkable. Dev mode:
`next dev` alongside `uvicorn`, API reached via a `next.config` rewrite to
`localhost:8000` — no CORS config, no server components needed for v1 (all
data is fetched client-side because every count must be computed live from
disk; see §Refresh).

```
# shell
GET  /cases                                   → case ids under cases/
GET  /cases/{id}/freshness                    → source mtimes (staleness banner poll)
POST /cases/{id}/refresh                      → regenerate client/status/* + client/audit/*, return summaries

# cross-phase
GET  /cases/{id}/transactions/{txn_id}        → Transaction Journey (assembled server-side)
GET  /cases/{id}/findings?phase=&severity=    → client/audit/findings.json (auto-regen if stale)

# p3 (unchanged from p3 spec)
GET  /cases/{id}/patterns                     GET  /cases/{id}/patterns/{pattern_id}
GET  /cases/{id}/measures                     GET  /cases/{id}/status-split
POST /cases/{id}/status-split/refresh         (subsumed by POST /refresh, kept for CLI parity)

# p4 (defined in p4 spec)
GET  /cases/{id}/recon/summary                GET  /cases/{id}/recon/ties
GET  /cases/{id}/recon/ties/{tie_id}          GET  /cases/{id}/recon/exceptions
GET  /cases/{id}/recon/coverage               GET  /cases/{id}/recon/sessions/{r_id}

# bugs (p3 spec's Bug Board, refs generalized to pattern|tie|exception)
GET/POST /cases/{id}/bugs                     PATCH /cases/{id}/bugs/{bug_id}
POST /cases/{id}/bugs/export

# deferred (write path — spec'd in p3 spec, NOT built in v1 per scope fence)
# POST /cases/{id}/review-action
```

Ship-check every increment against both real cases (`chua-a-2026-02`,
`mike-a-2024`) per repo discipline.
