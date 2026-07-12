# p3 Audit UI — Frontend Spec (proposal)

**Status:** proposal, not built. This is the "recommend before you build" deliverable —
review it, tell me what to change, then I implement.

## The problem

p3 turns ~5,000 raw leaf transactions into 320 patterns (chua-a-2026-02) or a
handful (mike-a-2024), each stamped with a `measure` or a `flag_type`. You
can't eyeball 3,000+ JSON rows to check the LLM got it right, but you also
can't just trust `stats.review_complete: true` — §5's own suggestions can be
wrong (see the AIRASIA example below, found by reading the actual output
files for this spec). You need a tool that lets you:

1. See **source → result** side by side, at the grain that's actually
   auditable (pattern, not leaf).
2. **Filter/sort** across 320 patterns instead of scrolling.
3. Turn something you spot as wrong into a **structured bug**, and later pull
   all open bugs as a ready-made prompt for Claude Code to go fix p3 with.

Everything below is read from the real p3/p2a2 output on disk — no invented
fields.

## The audit unit is the pattern, not the leaf

p3 already made this call (`p3-design.md` §6: "review at pattern grain, 26
rows for chua, not 2,114" — the real chua run has 320 patterns / 4,961
leaves, same ratio logic). The UI inherits it:

- **One row per `pattern_id`** in the main list — `4_pattern_decisions.json`
  is already this shape.
- Drilling into a pattern shows **every member leaf** (`member_ids` from
  `folded_shape.json`, resolved against `case_all_transactions.json`) — this
  is the "all the rows under that header" view.
- Fold correctness (p2a2's guarantee) means every member of a pattern got
  the *same* measure — so if one leaf is wrong, the whole pattern is wrong.
  You never need to check leaves individually unless you suspect a fold bug.

## Data sources (all read-only except where noted)

| File | Used for |
|---|---|
| `cases/<id>/p2a2/0_case.json` | client_id, entity_type, country, period, files[], notes |
| `cases/<id>/p2a2/5_folded_shape.json` (`4_*` if `5_*` absent) | pattern → `template`, `source_file_name`, `source_tab`, `leaf_count`, `dims_coverage`, `member_ids`, `samples` |
| `cases/<id>/p3/2_repair_hints.json` | hint hypotheses + evidence strings per pattern, and the unhinted-junk list |
| `cases/<id>/p3/4_pattern_decisions.json` | the row list itself: outcome, `decided_by`, `hinted` |
| `cases/<id>/p3/5_repair_suggestions.json` | proposed measure + per-member evidence for still-flagged patterns; `status: proposed/accepted/rejected` |
| `cases/<id>/p3/6_case_all_transactions.json` (fallback `4_*`) | leaf-grain drill-down: `source_infile_path`, `source_cell`, `value`, `dims`, `edit_log` |
| `input/registry/<mode-version>.json` | measure picker for override actions, `kind`/`normal_side` badges |
| **`cases/<id>/p3/7_review_bugs.json` (new)** | bug tickets the UI creates — see §Bug Board |

Nothing here is invented — every field above exists in the files I read for
this spec (chua-a-2026-02 and mike-a-2024).

---

## Screen 1 — Pattern Board (landing page)

One row per pattern, the whole case at a glance.

```
┌ chua-a-2026-02 ── p3 audit ─────────────────────────────────────────────────────────────┐
│ 320 patterns · 4,961 leaves · 117 clean · 130 skip · 73 flagged · 12 hinted              │
│                                                                                            │
│ [ file: All ▾ ] [ status: All ▾ ] [ hinted: All ▾ ] [ has suggestion: All ▾ ]  🔍 search  │
│                                                                                            │
│  STATUS   TEMPLATE                          FILE                    LEAVES  MEASURE       │
│  ●clean   {period}.Trans· Count              Sales-Summary-Feb'26     28    stats.trans_c…│
│  ⚑hinted  (uncaptured cells).(M40)           Sales-Summary-Feb'26      1    — flagged —    │
│  ⚑flag    {period}.AIRASIA                   Sales-Summary-Feb'26     28    — flagged — 💡 │
│  ○skip    {period}.Guest Count               Sales-Summary-Feb'26     28    (deliberate)   │
│  ...                                                                                       │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

**Columns:** status dot, template, source file, source tab (hidden by
default, filterable), leaf count, measure (or `— flagged —`), a 💡 icon if a
§5 suggestion exists, a bug-count badge if any bugs are logged against it.

**Status values** (derived, no new logic — straight from `outcome` +
`hinted` + suggestion presence):

| Dot | Meaning | Source |
|---|---|---|
| ● clean | `measure` set, `flag_type` null, not hinted | §4 |
| ⚑ hinted | `hinted: true` — regardless of outcome, always worth a glance | §4 |
| ⚑ flagged | `flag_type` non-null | §4 |
| ○ skip | `measure` null, `flag_type` null (deliberate skip) | §4 |
| 💡 suggested | flagged pattern with a §5 proposed suggestion | §5 |
| 🐛 N | N open bugs logged | new, §Bug Board |

**Filters:** file (from `case.files[]`), status (the dots above), hinted
(yes/no), has-suggestion (yes/no), measure (typeahead over registry paths),
free-text search over `template` + `source_infile_path` samples.

**Sort:** default = flagged-first, then hinted, then leaf_count desc (biggest
patterns first — a wrong measure on a 28-leaf pattern matters more than on a
1-leaf one).

**Why this and not the raw pattern_decisions table:** the summary counts bar
at top is exactly `4_pattern_decisions.json["summary"]`. Filtering to
`hinted: true` alone gets you from 320 rows to 12 — the set worth reading
first every single run.

**This is still one row per pattern (320 for chua) — it does not answer
"which things got assigned to measure X."** That's a different question and
needs a different grouping, not more scrolling. See Screen 1b.

---

## Screen 1b — Measure Board (the same data, grouped by measure instead of pattern)

This is the answer to "how do I check which thing is assigned to which
measure without reading every row." A registry has at most ~30 measures
(chua's `acct-1.0` has 30, 21 used); grouping by measure caps the audit
surface at 30 buckets regardless of whether the case has 320 patterns or
4,961 leaves. It's a **toggle on Screen 1** ("Group by: Pattern | Measure"),
not a separate page — same filters, same underlying join, just pivoted.

```
┌ chua-a-2026-02 ── p3 audit ─── Group by: [ Pattern ] [●Measure] ─────────┐
│                                                                            │
│  ⚑ unassigned / flagged            2,853 leaves  (58% of case)  ⚠         │
│  ○ skipped (deliberate)              449 leaves                          │
│                                                                            │
│  bank.settlements.card.amex          8 patterns   250 leaves  $50,240.34 │
│  bank.settlements.ewallet.tng        5 patterns   250 leaves  $41,063.94 │
│  bank.deposits.cash                  3 patterns   184 leaves  $253,736.37│
│  stats.trans_count                   7 patterns    87 leaves  $14,305.20 │
│  sales.tax_collected                 3 patterns    84 leaves  $0.00      │
│  sales.service_charges               3 patterns    84 leaves  $6,681.18  │
│  clearing.card.amex                 10 patterns    62 leaves  $2,879.60  │
│  clearing.cash                      10 patterns    62 leaves  $17,231.70 │
│  clearing.card.master               10 patterns    62 leaves  $20,132.20 │
│  clearing.card.debit                10 patterns    62 leaves  $11,836.10 │
│  clearing.online_transfer           10 patterns    62 leaves  $24,169.40 │
│  clearing.ewallet.tng                10 patterns    62 leaves  $11,160.70 │
│  clearing.card.visa                  10 patterns    62 leaves  $34,970.50│
│  clearing.voucher                   10 patterns    62 leaves  $4,310.00  │
│  ... (7 more measures, each 1 pattern / 28 leaves)                       │
└────────────────────────────────────────────────────────────────────────┘
```

These are the real numbers from chua-a-2026-02. Two things this view
surfaces that Screen 1 (pattern-ordered) hides:

- **`flagged` is 58% of the case.** That's the number that actually tells
  you whether this run is trustworthy, and it's invisible when you're
  scrolling pattern rows in file order — you'd have to hold a running count
  in your head across 320 rows.
- **Seven `clearing.*` measures each have exactly `patterns=10, leaves=62`.**
  Could be a real structural fact (matching tender-type columns recur across
  the same files), could be a copy-paste categorization bug. You only notice
  a coincidence like this by seeing the rows stacked — pattern order buries
  it 40+ rows apart.

**Row = measure.** Columns: measure path, `kind`/`normal_side` badge (from
the registry — lets you sanity-check e.g. a `debit`-side measure isn't
holding an implausible sign), pattern count, leaf count, **sum of `value`
across all member leaves** (monetary measures only — `kind: "count"`
measures like `stats.trans_count` show a leaf count, not a currency sum,
since summing counts is meaningless). The value sum is the thing you'd
naturally do by hand anyway if this were a paper ledger — "does
`sales.net` for the month look like $60,591.60? plausible" — so surface it
instead of making you compute it.

**Expand a measure row** → the contributing patterns, each showing
`template`, `source_file_name`, `leaf_count`, and its own value sum — i.e.
Screen 1's row shape, just scoped to that one measure instead of the whole
case:

```
▾ clearing.card.amex — 10 patterns, 62 leaves, $2,879.60
   {period}.AMEX                    Sales-Summary-Feb'26.xlsx        28 leaves  $1,234.00
   {period}.AMEX Local Tender       Sales-Payment-Analysis-Feb'26     28 leaves  $1,478.60
   SUMMARY.{period}.AMEX            CREDIT-CARD-RECON-2026-CBSB        2 leaves  $  167.00
   ... 7 more
```

This is where a real mis-grouping jumps out: if a pattern that's obviously
"cash tips" ended up filed under `clearing.card.amex`, it's sitting right
next to seven AMEX-labeled patterns and looks wrong immediately — no
column-scanning needed, just "does this row belong with its neighbors."

**Unassigned/flagged and skipped are their own pinned buckets** at the top,
always visible regardless of the measure list — they're not a measure, but
they're exactly where you spend most of your review time, so they shouldn't
require scrolling past 21 measure rows to reach.

**Backend:** one new aggregation endpoint, since the leaf-value sum needs
`case_all_transactions` records, not just the pattern list —
`GET /cases/{id}/measures` returns
`[{measure, kind, normal_side, pattern_count, leaf_count, value_sum, patterns: [...]}]`
plus the two pinned buckets. Pure aggregation over existing files, no new
state, nothing written.

---

## Screen 2 — Pattern Detail (source ⟷ result compare)

Click a row (or it opens a right-hand panel, your call) → this is the actual
audit surface.

```
┌ Pattern d2019620 ─ (uncaptured cells).(M40) ───────────────────── [× close] ┐
│ chua-a-Sales-Summary-Feb'26.xlsx · Sheet1 · 1 leaf                          │
│                                                                              │
│ ── SOURCE (what p1/p2a2 extracted) ─────────────────────────────────────    │
│  source_infile_path        source_cell   value   dims                      │
│  (uncaptured cells).(M40)  —             1478.60 period=2026-02(?)         │
│                                                                              │
│ ── §2 HINT (code, evidence strings only — no raw amounts shown to agent) ── │
│  junk_signals: structural_anomaly, paren_wrapped, short_label, no_alpha_core│
│  hypothesis 1 (medium): numeric_identity → 0a3892e7 "Subtotal Net Total",  │
│    cash_rounding, 1/1 instances, no contradiction                          │
│  hypothesis 2 (medium): numeric_identity → c4bae6f0 "Grand Total Net Total"│
│  hypothesis 3 (medium): numeric_identity → 8f654694 "Business Dates Tender"│
│                                                                              │
│ ── §3 AGENT DECISION ────────────────────────────────────────────────────  │
│  decided_by: agent:C-1        outcome: flag_type=other                     │
│  flag_description: "no registry measure covers '(uncaptured cells).(M40)'" │
│  ⚠ agent saw 3 hint hypotheses and still flagged — worth a bug ticket      │
│                                                                              │
│ ── §5 RESIDUAL REPAIR ───────────────────────────────────────────────────  │
│  no consistent numeric identity found → status: unrepaired                 │
│                                                                              │
│ ── ACTIONS ──────────────────────────────────────────────────────────────  │
│  [ Accept ]  [ Override measure ▾ ]  [ Resolve flag ]  [ 🐛 Flag as bug ]  │
└──────────────────────────────────────────────────────────────────────────┘
```

**Layout rule:** always source-then-result, top to bottom, so the eye
naturally does the comparison. Sections that don't apply to a given pattern
(no hint, no suggestion) collapse rather than showing empty boxes.

**A second worked example — where the suggestion is the bug.** Pattern
`5b80cc4d` / `{period}.AIRASIA` in the real chua data: not hinted by §2,
flagged `other` by the agent, then §5 proposes `sales.service_charges` at
`confidence: high` — but every one of its 28 members has `value: 0.0`, and
the "match" is `sum(sales.service_charges, period=...) = 0.0`. That's `0 ==
0`, which is true against *any* zero-valued measure — the suggestion is
vacuous, not evidence. This is exactly the failure mode the audit UI exists
to catch, and exactly why §5 suggestions are `status: proposed` and require
a human, not an autopilot accept. The detail panel should render suggestion
evidence with the **diff shown per member row**, not just the confidence
badge, so a reviewer can see "28/28 diffs are 0.0 because everything is
0.0" at a glance instead of trusting the `high` label:

```
│ ── §5 SUGGESTION (status: proposed) ─────────────────────────────────────  │
│  suggested_measure: sales.service_charges     confidence: high  ⚠ inspect  │
│  member          value   matched                              diff        │
│  2026-02-01      0.0     sum(sales.service_charges,...)=0.0    0.0         │
│  2026-02-02      0.0     sum(sales.service_charges,...)=0.0    0.0         │
│  ... (28 rows, all value=0.0 — click to expand)                            │
│  [ Accept suggestion ]  [ Reject suggestion ]  [ 🐛 Flag as bug ]          │
```

**Leaf table** (below the fold, or a tab): every `member_id` resolved to its
`case_all_transactions` record — `source_infile_path`, `source_cell`,
`value_formatted`, `dims`, `edit_log`. This is the literal "all the rows
under that header" ask. For a 28-leaf pattern this is a 28-row table; for a
206-leaf singleton pattern (chua has 206 singleton patterns) it's one row and
the leaf table is redundant with the source section above, so it's hidden
when `leaf_count == 1`.

**Actions → write path.** Every button maps directly to
`categorize/review.py:review_action()` — no new write logic, the UI is a
thin client over code that already exists and is tested:

| Button | `action.type` | Notes |
|---|---|---|
| Accept | *(no-op)* | Clean/hinted patterns need no write — "silence is acceptance" per spec |
| Override measure | `override` | measure picker constrained to registry leaves; can also set a flag |
| Resolve flag | `resolve_flag` | clears flag, optionally sets measure |
| Accept suggestion | `accept_suggestion` | only shown if a §5 suggestion exists; requires `suggestions` artifact passed to `review_action` |
| Reject suggestion | `reject_suggestion` | suggestion → `status: rejected`, pattern stays flagged |

Every action re-runs `is_review_complete()` and updates the top-bar stats
live; when it flips true the UI should surface "ready for p4" clearly (that
flag currently gates whether `finalize()` even runs).

---

## Screen 3 — Bug Board (the fix-p3 loop)

The part of the ask that's about *improving* p3, not just checking today's
run. Any pattern (flagged, hinted, or even "clean" if you distrust it) can
be flagged as a bug from the detail panel. Bugs are **not** part of the p3
spec's own artifacts — this is new, UI-owned state, kept separate from p3's
review write-path so it never contaminates `case_all_transactions.json`.

```
┌ Bugs — chua-a-2026-02 ───────────────────────────────────────────────────┐
│ [ status: open ▾ ] [ category: All ▾ ]           3 open · 1 exported     │
│                                                                            │
│  d2019620  missing_registry_measure  "3 numeric-identity hints, agent    │
│            still flagged — hint should have been enough"                 │
│  5b80cc4d  bad_suggestion            "§5 accepted a 0==0 vacuous match,  │
│            confidence:high is misleading here"                          │
│  ...                                                                      │
│                                                                            │
│  [ Export selected as Claude Code prompt ]                               │
└────────────────────────────────────────────────────────────────────────┘
```

**Bug ticket schema** — new file, written by the UI, never read by p3
itself: `cases/<case_id>/p3/7_review_bugs.json`

```json
{
  "case_id": "chua-a-2026-02",
  "bugs": [
    {
      "bug_id": "bug-1",
      "pattern_id": "d2019620",
      "category": "missing_registry_measure",
      "title": "Hinted pattern still flagged despite 3 identity hypotheses",
      "description": "All three §2 hypotheses point at Net Total measures; agent flagged 'other' anyway. Either the hint isn't reaching the prompt clearly or the registry lacks the right leaf.",
      "snapshot": { "...": "copy of the pattern_decisions row + hint entry, frozen at flag time" },
      "status": "open",
      "created_by": "shannon",
      "created_at": "2026-07-13T00:00:00Z",
      "exported_at": null
    }
  ]
}
```

`category` is a closed enum so the export can group bugs:
`wrong_measure | missing_registry_measure | bad_hint | bad_suggestion | structural | other`.

`snapshot` matters because case files get re-run — if `make run` regenerates
`4_pattern_decisions.json` before you get to the bug, you still have the
exact evidence that made you flag it.

**Export → Claude Code prompt.** Selecting bugs and hitting export produces
a markdown checklist, copyable straight into a Claude Code turn:

```markdown
## p3 bugs — chua-a-2026-02 (2 open)

- [ ] **pattern `d2019620`** (`chua-a-Sales-Summary-Feb'26.xlsx`,
  `(uncaptured cells).(M40)`, 1 leaf) — category: missing_registry_measure.
  Hinted with 3 numeric_identity hypotheses (→ 0a3892e7, c4bae6f0, 8f654694,
  all cash_rounding matches), agent still flagged `other`. Either the hint
  isn't reaching Sub-C's prompt or the registry lacks the right leaf.
  See `cases/chua-a-2026-02/p3/2_repair_hints.json` (pattern_id=d2019620)
  and `cases/chua-a-2026-02/p3/3_runs/C-1/2.1_llm_in.json`.

- [ ] **pattern `5b80cc4d`** (`chua-a-Sales-Summary-Feb'26.xlsx`,
  `{period}.AIRASIA`, 28 leaves) — category: bad_suggestion.
  §5 proposed `sales.service_charges` at confidence:high, but every member
  value is 0.0 and the "match" is `0.0 == 0.0` — vacuous, not evidence.
  Confidence scoring in `categorize/residual.py` should discount or reject
  matches where the member value is zero.
```

This is deliberately just Markdown, not an API call — you paste it into
whatever Claude Code session you want to fix p3 with, and that session has
zero dependency on the UI staying open.

---

## Non-goals (scope fence)

- **No editing of source `.xlsx` files** or re-running p1/p2a2 — this tool
  only reads/audits/reviews p3's output and writes through p3's existing
  `review_action()` path.
- **Not multi-user** — single reviewer, no auth, no concurrent-edit locking
  beyond what the Operator already guarantees on the backend.
- **Doesn't touch p4/p5** — the only write target is
  `cases/<id>/p3/6_case_all_transactions.json` (or `4_*` before review) plus
  the new `7_review_bugs.json`.
- **Not a registry editor** — override is constrained to *existing* registry
  leaves; adding a new measure to `input/registry/*.json` stays a manual,
  versioned, human-in-a-text-editor action per p3's own scope fence ("no
  registry growth by agents").

---

## Suggested architecture

**Backend:** a thin FastAPI service (~150–250 lines) inside
`backend/p3-categorization/`, e.g. `categorize/api.py`. It does not
reimplement anything — it's a read layer over the JSON files above plus a
wrapper around `review.py:review_action()` and a new (equally small)
`bugs.py` for the ticket CRUD. No database — the JSON files on disk *are*
the database, consistent with how every other stage in this pipeline works.

```
GET  /cases                                    → list case_ids under cases/
GET  /cases/{id}/patterns                      → joined view: folded_shape ⋈ pattern_decisions ⋈ hints ⋈ suggestions
GET  /cases/{id}/patterns/{pattern_id}         → single pattern detail incl. resolved member leaves
GET  /cases/{id}/measures                      → Screen 1b aggregation: per-measure pattern/leaf count + value sum, + pinned flagged/skipped buckets
POST /cases/{id}/review-action                 → { pattern_id, action } → review_action() → writes 6_case_all_transactions.json
GET  /cases/{id}/bugs?status=open              → list bugs
POST /cases/{id}/bugs                          → create bug (snapshot taken server-side)
PATCH /cases/{id}/bugs/{bug_id}                → status transitions
POST /cases/{id}/bugs/export                   → { bug_ids: [...] } → markdown string
```

**Frontend:** React + Vite + Tailwind (shadcn/ui for the table/dialog/badge
primitives — table filtering, side-panel, and forms are exactly what it's
built for). Single page, three routes (`/`, `/case/:id`, `/case/:id/bugs`).
No auth, runs on localhost only, started with `npm run dev` alongside
`uvicorn categorize.api:app`.

**Why not simpler (plain HTML+fetch, no build step)?** Considered — the
data itself is static JSON and doesn't need a framework. But the detail
panel has real interaction state (expand/collapse member tables, the
suggestion diff view, the multi-step bug form) that's meaningfully less
code with components than hand-rolled DOM manipulation, and you'll be
staring at this tool across many audit sessions, so the extra ~30 minutes
of setup pays for itself. If you'd rather skip the build tooling entirely,
say so and I'll spec a single-file vanilla-JS version instead — the API
above doesn't change either way.

---

## Suggested build order

1. **Read-only Pattern Board + Measure Board + Detail** (Screens 1, 1b, 2
   minus the action buttons) — gets you full audit capability with zero
   write-path risk. Measure Board is cheap to build alongside Pattern Board
   since it's the same fetched data, just grouped differently.
2. **Review actions wired to `review_action()`** — accept/override/resolve/
   accept-suggestion/reject-suggestion, live stats.
3. **Bug Board + export** — the fix-p3 loop.

Ship-check after each phase against the real chua-a-2026-02 and mike-a-2024
cases before moving on, per this repo's usual test discipline.

---

## Open questions for you

1. Build-tooling call above (React+Vite+shadcn vs. no-build vanilla JS) —
   which do you want?
2. Should "Accept" (silent, clean patterns) still write an `edit_log` entry
   (`by: "<you>", action: "reviewed"`) so there's an audit trail of *what
   you looked at*, not just what you changed? Spec's current write path
   only logs mutations.
3. Bug tickets — case-scoped only (`cases/<id>/p3/7_review_bugs.json`), or
   do you also want a cross-case bug view once you're auditing multiple
   clients?
