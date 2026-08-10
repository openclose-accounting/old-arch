# Design — Client (Audit UI)

Companion to the three spec docs: [`audit-ui-shared.md`](./audit-ui-shared.md)
(shell, Transaction Journey, findings schema, refresh),
[`p3-audit-ui-spec.md`](./p3-audit-ui-spec.md) (Categorization tab), and
[`p4-audit-ui-spec.md`](./p4-audit-ui-spec.md) (Reconciliation tab). The specs
define the screens and artifact contracts; this document shows **how the
pieces gel into one system** — what the backend actually computes (few joins,
many views), how the UI survives the on-disk realities the pipeline exhibits
today, and where every byte it writes lives.

```
cases/<id>/{case.json, p1/, p2a2/, p3/, p4/}      input/registry/*.json
        │  (pipeline-owned, READ ONLY)              (read only)
        ▼
backend/client-api/          FastAPI read layer + client/-dir writer
        │   JSON over localhost (next.config rewrite)
        ▼
frontend/                    Next.js (App Router) + React + shadcn/ui + Tailwind
        │
        ▼ writes (via the API only)
cases/<id>/client/           UI-owned: bugs.json, exports/, status/, audit/
```

**Scope (what this design does NOT cover):** no pipeline changes of any kind
(p1–p5 untouched); **no transaction editing in v1** — `review.py:
review_action()` integration is deferred (seam noted, not built); no auth
(dev mode); no client-question delivery; no registry/catalogue editing.

---

## Trust and ownership seam — the one hard rule

`cases/<id>/client/` is the **only** directory this system ever writes, and
no pipeline stage ever reads it. Mirrors how `p2a2/`/`p3/`/`p4/` are separate
directories for separate owners:

| Path | Owner | Client may |
|---|---|---|
| `cases/<id>/{p1,p2a2,p3,p4}/`, `case.json` | pipeline | read |
| `input/registry/`, `input/tie_catalogue/` | human, versioned | read |
| `cases/<id>/client/bugs.json`, `exports/` | UI (human-authored state) | read/write |
| `cases/<id>/client/status/`, `audit/` | UI (derived, regenerable) | read/write/delete |

Corollaries: a p4 rerun can never corrupt UI state; `rm -rf cases/<id>/client`
loses only bug tickets (findings/status regenerate on next refresh); and the
deferred write path, when it lands, goes exclusively through p3's existing
`review_action()` — the API never gains its own pipeline-file writer.

---

## What reuses from the pipeline builds, what's new

Nothing here forks pipeline code; the reuse is patterns and, in two places,
direct imports:

| Source | Fate here |
|---|---|
| p3 `categorize/review.py` (`review_action`, `is_review_complete`) | **Imported, not reimplemented** — but only when the deferred write phase unlocks; v1 imports nothing |
| p3/p4 `runs/` persistence convention (`1_dispatch`, `2_transcript`, `2.1/2.2_llm_*`) | **Read and rendered** — transcript viewer is one component that works for `p3/3_runs/C-n`, `p4/3_run`, `p4/6_runs/R-n` alike, since all three follow the same file shapes |
| `input/registry/` loading pattern (versioned config, loud error) | Reused for the measure badge/`kind` lookups (`registry.py`-style loader in the API) |
| `python -m <module> cases/<id>` standalone-CLI pattern | Reused twice: `status_split` and `audit_findings` both run serverless after `make run` |
| Everything else (API, joins, indexes, Next.js app) | New |

---

## The backend is four joins — every screen is a view over them

The design mistake to avoid: one endpoint per screen, each re-reading files.
Instead the API computes **four case-level structures**, memoized per
freshness token (below); all ~14 GET endpoints are reshapes of these:

1. **Pattern join** — `folded_shape ⋈ pattern_decisions ⋈ repair_hints ⋈
   repair_suggestions`, keyed `pattern_id`. Feeds: Pattern Board, Pattern
   Detail, status split, Measure Board (pivoted), p3 findings, journey's
   p3 card.
2. **Record map** — `7_case_all_transactions.json` (fallback `p3/6_*`) keyed
   `transaction_id`, plus `p4/1_fact_table.json`'s per-fact tags when p4 has
   run. Feeds: Case Summary tallies, leaf tables, cell inspector, grid view
   (2c), journey's identity/dims/value/edit_log cards.
3. **Tie join** — `3_tie_plan ⋈ 4_tie_results` keyed `tie_id`, exceptions
   (`5_exceptions ⋈ 6_outcome_maps ⋈ clusters ⋈ current R-n reports`) keyed
   `exception_id`. Feeds: Recon Summary, Tie Board/Detail, Exceptions board,
   p4 findings.
4. **Reverse indexes for the journey** — built once per case load because the
   journey's questions are all inverted lookups the raw files don't support:
   `transaction_id → [tie instances containing it in lhs_ids/rhs_ids]`,
   `→ [exceptions via isolated_to]`, `→ [graph edges as parent/child]`,
   `→ pattern_id (via folded member_ids)`. One linear scan over structures
   1–3 builds all four maps (~5k ids per case — trivially in-memory).

`GET /cases/{id}/transactions/{txn_id}` then assembles the journey by
walking p2a2's numbered files for that one id (cheap targeted reads) plus
the reverse-index hits — one request, one JSON, per the shared spec.

**The status split is computed inside join 1** and serialized to
`client/status/*` — the p3 spec's rule ("one computation, several views")
holds: Case Summary, Screen 1 filters, Measure Board pinned buckets, and the
on-disk split are the same partition.

---

## Freshness model — how the UI survives live reruns

Both spec-writing sessions hit mid-session drift (p3 counts changed between
reads; p4's `6_runs/` held 11 stale session dirs). The design response, one
mechanism end to end:

- **Freshness token** = the tuple of mtimes of every pipeline file a case's
  joins read. Computed by `stat()` only — cheap. All four joins memoize on
  it; a changed token drops the whole case's memo. **Nothing is ever cached
  across a token change, and no count is ever stored** — this is the p3
  spec's "compute live from disk" rule as an implementation.
- **`GET /cases/{id}/freshness`** returns the token; the frontend polls it
  (~10s) and shows the staleness banner when it differs from the token its
  data came with (every aggregate response carries the token it was computed
  under).
- **`POST /cases/{id}/refresh`** = drop memo → recompute joins → regenerate
  `client/status/*` + `client/audit/*` (each `summary.json` records the
  token) → return fresh summaries. The generated files also auto-regenerate
  on read when their recorded token is stale — the button is for humans, the
  read-time check is the safety net, and the CLI covers the no-server case.
- **Stale-session guard**: join 3 takes current state from
  `6_outcome_maps.json` + `5_exceptions.json` only; `6_runs/R-n` dirs are
  resolved on demand when something points at them, and orphans (ids absent
  from current outcome maps) surface only as the `stale_run_dirs` finding.

---

## On-disk realities the design is built against (verified 2026-07-13)

These are not hypotheticals — each was observed in the committed cases and
shaped a design decision above:

| Reality | Where seen | Design consequence |
|---|---|---|
| Cases re-run mid-session; counts drift | chua p3 counts changed between two reads minutes apart | freshness token + no stored counts |
| `6_runs/` accumulates dirs across reruns | chua: 12 dirs, 1 current (R-2…R-12 reference exceptions x-003…x-223 that no longer exist) | outcome-maps-only joins; `stale_run_dirs` finding |
| Headline stats can mislead | `recon_report`: `matched: 55/55` counts only confirmed ties; 83 mismatches inside rejected ties invisible | Recon Summary funnel + mandatory footnote rule (p4 spec) |
| Whole subsystems can be structurally empty | 0 formula edges case-wide → 4/4 empty derivation graphs, 210 unplaced | journey renders "no edges" explicitly; `empty_derivation_graph` finding, high |
| LLM output leaks internals into client-facing text | client question embeds Python dict-repr `{'period': …}` | UI renders prettified dims; `unpolished_client_question` finding routes the fix to Sub-R's template, not UI patching |
| `review_complete: false` while p4 has already run | chua today (1,169 unresolved p3 flags, yet `p4/` exists) | UI never assumes phase ordering: each tab renders whatever artifacts exist, and absence is a rendered state ("p4 not run"), never a crash |
| Fallback filenames per phase | `5_folded_shape.json` vs `4_*`; `6_case_all_transactions` vs `4_*`; `7_*` vs p3's `6_*` | one `resolve_artifact(case, name)` helper owns every fallback chain; no endpoint hand-codes paths |

---

## Findings generator — a pure function, twice exposed

`findings = f(pipeline artifacts)` — no state, no LLM, no resolve-workflow.
The kind tables live with their screens (p3 spec §Findings feed: 6 kinds;
p4 spec §Findings feed: 13 kinds); the generator is one module per phase
emitting the shared schema (`audit-ui-shared.md`), merged and written to
`client/audit/`. Deterministic `finding_id`s (`<phase>:<kind>:<primary ref>`)
make reruns diffable and let an agent mark ids addressed. Exposed as (a) part
of every refresh, and (b) `python -m client_audit cases/<id>` for the
serverless post-`make run` workflow. Human judgment stays in `bugs.json`
(snapshot-carrying, durable) — the two files deliberately never merge.

---

## Frontend shape

Next.js App Router, all data client-side fetched (live-from-disk rule makes
server components pointless), URL as the only filter state so every filtered
view is shareable:

```
frontend/app/
  page.tsx                          # case picker (GET /cases)
  case/[id]/
    layout.tsx                      # shell: header (case, freshness banner,
                                    # ⟳ Refresh), tabs, ?tab=&status=&file=…
    page.tsx                        # Overview (CaseSummary + ReconSummary)
    @overlay/(.)txn/[txnId]/page.tsx  # Transaction Journey slide-over
                                      # (intercepting route → deep-linkable)
    txn/[txnId]/page.tsx            # journey full-page (direct load)
components/
  case-summary.tsx  recon-summary.tsx      # the two clickable filter bars
  pattern-board.tsx measure-board.tsx      # p3 tab (+ pattern-detail, grid-2c)
  tie-board.tsx tie-detail.tsx             # p4 tab (+ exceptions, coverage)
  journey.tsx transcript-viewer.tsx        # shared: journey cards, runs/ viewer
  bug-board.tsx findings-badge.tsx
```

shadcn/ui gives Table (sortable/filterable boards), Sheet (detail panels +
journey slide-over), Badge/Tooltip (status dots, measure kinds), Dialog
(bug form), Collapsible (journey cards, coverage sections). The one
non-library component is Screen 2c's spreadsheet grid — plain CSS grid over
the pattern-sibling reshape, per the p3 spec (client-side reshape, no new
endpoint).

The **click-through invariant** is a component rule, not a convention: any
component rendering a `transaction_id`, `pattern_id`, `tie_id`, or
`exception_id` must render it as the corresponding link (`<TxnLink>`,
`<PatternLink>`, …) — that's what makes "open and open and open" hold
globally instead of screen by screen.

---

## Layout on disk (proposed)

```
backend/client-api/
  run.py                    # uvicorn entry: serve cases/ root from CLI arg
  clientapi/
    resolve.py              # artifact path resolution + fallback chains + freshness token
    joins.py                # the four case-level joins + memo
    status_split.py         # partition → client/status/* (+ __main__)
    findings_p3.py          # p3 kind rules
    findings_p4.py          # p4 kind rules
    findings.py             # schema, merge, write client/audit/* (+ __main__ as client_audit)
    journey.py              # per-txn assembly over joins + reverse indexes
    bugs.py                 # ticket CRUD + snapshot + markdown export
    api.py                  # FastAPI routes (thin — every handler ≤ a few lines over joins.py)
  tests/
frontend/                   # Next.js app as sketched above
Makefile                    # + client-api / client-web / client targets
```

`backend/client-api/` follows the `backend/<component>/` convention but is
the one component that reads *across* phases — hence its own directory
rather than living inside `p3-categorization/` (where the p3 spec originally
sketched it; superseded by the shared-shell decision).

---

## Design risks / open items

1. **Fact-table size** — chua's `7_case_all_transactions.json` is 4.5 MB;
   joins are fine in memory, but journey cold-load re-reading p2a2's numbered
   files per request should stay targeted (indexed offsets or per-id dict
   built with join 2) — measure before optimizing.
2. **Screen 2c reshape on 320 patterns** — client-side is per spec; if the
   sibling-grouping scan is felt on load, it moves behind
   `GET /cases/{id}/patterns` as a precomputed `grid_groups` field (same
   data, no new concept).
3. **Findings threshold defaults** (`low_reconcilable_share` 50%,
   `low_file_assignment` 75%, `unusable_facts` floor 50) — seeded guesses,
   same calibration posture as p4's confirmation thresholds; keep them in
   one constants block.
4. **The deferred write path** — when it unlocks, the only design change is
   `POST /review-action` calling p3's `review_action()` and the freshness
   token naturally invalidating everything after the write. Nothing in v1
   should need rework; that's the point of routing all state through the
   joins + token.
