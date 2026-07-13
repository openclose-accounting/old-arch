# p3 Audit UI — Frontend Spec (proposal)

**Status:** proposal, not built. This is the "recommend before you build" deliverable —
review it, tell me what to change, then I implement.

**Companions:** `audit-ui-shared.md` (app shell with phase tabs, the
Transaction Journey panel, the `client/audit/` findings schema, and the
Refresh button — all shared with p4) and `p4-audit-ui-spec.md`
(reconciliation screens). This doc owns only the Categorization tab.

**Scope change (2026-07-13):** v1 is **read-only** — no editing of
transactions. The review-action write path (§Screen 2 Actions) stays spec'd
but moves to a deferred build phase; see §Non-goals and §Suggested build
order.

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
| **`cases/<id>/client/bugs.json` (new)** | bug tickets the UI creates — see §Bug Board |
| **`cases/<id>/client/status/{summary,assigned,flagged,skipped}.json` (new, generated)** | on-disk status split for debugging outside the UI — see §On-disk status split |
| **`cases/<id>/client/audit/p3_findings.json` (new, generated)** | machine-readable areas-of-improvement feed for Claude Code — see §Findings feed |

Nothing here is invented — every field above exists in the files I read for
this spec (chua-a-2026-02 and mike-a-2024).

**A live caveat, found while writing this:** chua's `p3/6_case_all_transactions.json`
changed mid-session between two reads a few minutes apart (case-level counts
shifted from 320/117/130/73/12 to 320/151/108/61/12) — the case is under
active agent iteration right now, most likely from a live `ai`-backend rerun.
Every number below is therefore a **snapshot as of 2026-07-13 ~02:35**, not a
fixed fact about chua. The implication for the build: the UI must compute
every count live from disk on each load — nothing below should ever be
hardcoded or cached across a p3 rerun.

---

## Case Summary — assigned vs. not, the number that answers "is this run trustworthy"

The thing you actually want before you drill into anything: **how much of
this case is done, and how much still needs a human.** This is a header
component shown at the top of every screen (Pattern Board, Measure Board,
Detail), computed once from `case_all_transactions.json` and reused
everywhere rather than re-derived per screen.

```
┌ chua-a-2026-02 ── case summary ───────────────────────────────────────────┐
│  4,961 records · 4 files · review_complete: false                        │
│                                                                            │
│  ● assigned   4,127  (83.2%)   ▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓░░░░                     │
│  ⚑ flagged      428  ( 8.6%)   other: 393 · requires_more_info: 31 ·      │
│                                 conflict: 4                               │
│  ○ skipped      406  ( 8.2%)   deliberate — measure genuinely N/A         │
│                                                                            │
│  by file:                                                                 │
│  Sales-Summary-Feb'26.xlsx                931 recs   63.3% assigned  ⚠   │
│  Sales-Payment-Analysis-Feb'26.xlsx       607 recs   86.8% assigned      │
│  CASH-IN-HAND-REPORT-(PAV)-022026.xlsx    226 recs   74.3% assigned      │
│  CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx 3197 recs  88.9% assigned      │
└────────────────────────────────────────────────────────────────────────┘
```

**Why per-file, not just case-total:** the case-level 83.2% hides that
`Sales-Summary-Feb'26.xlsx` is at 63.3% — the file most worth opening first.
A single case-wide percentage would never tell you *which* file is dragging
the number down; the per-file breakdown does, in one glance, before you've
opened a single pattern.

**Source:** `flag_type` breakdown and skip/assign counts are a straight
tally over `case_all_transactions.json` records (`measure` set → assigned;
`flag_type` set → flagged, sub-grouped by type; neither → skipped). `files`
and per-file totals come from grouping the same records by
`source_file_name`. `review_complete` is read verbatim from `stats`. No new
computation exists anywhere else — Screen 1's summary bar and Screen 1b's
pinned buckets (below) are this same component, just re-rendered at
different sizes.

**Every segment is a filter, not just a readout.** Clicking `assigned`,
`flagged`, or `skipped` in the bar toggles it as an active status filter on
whichever pattern/measure list is showing beneath it — this is the *same*
control as Screen 1's `status` dropdown (§Screen 1 below), just exposed as
one click instead of a menu. Multi-select: click `flagged` and `skipped`
together to see everything still needing attention and hide the noise of
151 already-clean patterns. Clicking a per-file row filters to that file the
same way. There's no separate "filter mode" to switch into — the summary
you're already looking at *is* the filter UI.

---

## On-disk status split — the same three buckets, as files you can grep without opening the UI

The in-app filter above is the interactive form of this; this is the
**file form**, for debugging when you don't want to run the frontend at
all — diffing two runs, piping into `jq`, or pointing a Claude Code session
straight at one bucket instead of asking it to re-derive the split from
`case_all_transactions.json` itself.

```
cases/<case_id>/client/status/
  summary.json     ← counts + generated_at + which source mtimes it reflects
  assigned.json    ← every assigned pattern, one row each
  flagged.json     ← every flagged pattern, one row each (sortable by flag_type)
  skipped.json     ← every deliberately-skipped pattern, one row each
```

Each of `assigned.json` / `flagged.json` / `skipped.json` is a flat array,
one entry per pattern, carrying exactly what you'd want in a debug dump —
no leaf-level bloat (that's still `case_all_transactions.json`'s job):

```json
[
  {
    "pattern_id": "5b80cc4d",
    "template": "{period}.AIRASIA",
    "source_file_name": "chua-a-Sales-Summary-Feb'26.xlsx",
    "source_tab": "Sheet1",
    "leaf_count": 28,
    "flag_type": "other",
    "flag_description": "AIRASIA is not a recognized tender or sales measure in the registry.",
    "hinted": false,
    "decided_by": "agent:C-1",
    "has_suggestion": true
  }
]
```

`assigned.json` rows carry `measure` + `hinted` instead of the flag fields;
`skipped.json` rows carry neither — same shape logic as the Bug Board's
category split, just at the pattern-decision level instead of the
bug-ticket level.

**Why this belongs in `client/`, not `p3/`:** it's a pure reshape of
`4_pattern_decisions.json` (partition by status, zero new judgment) so it
*could* live in `p3/` as a mechanical stage output — but keeping it in
`client/` means adding or changing it never touches the p3 pipeline you
already have tested and working, and it stays consistent with this spec's
one hard rule: `client/` is UI/debug-owned, `p3/` is pipeline-owned, and
nothing downstream of p3 writes into p3's own directory.

**Freshness, given the drift I hit while writing this doc:** `summary.json`
records the `mtime` of `4_pattern_decisions.json` and
`6_case_all_transactions.json` at generation time. The backend regenerates
the split automatically whenever either source file's mtime is newer than
what `summary.json` recorded (cheap check, no polling) — so a stale split
from before a `make run` rerun can't silently linger. `POST
/cases/{id}/status-split/refresh` forces it manually, and the shell's
**⟳ Refresh button** (`audit-ui-shared.md` §Refresh) does the same as part
of its case-wide regenerate — one click re-reads every pipeline artifact,
rewrites `client/status/*` *and* `client/audit/*`, and re-renders whatever
the human is looking at, so the on-disk files are never staler than the
screens.

**Usable without the API running, too:** a standalone entry point,
`python -m categorize.status_split cases/<case_id>`, writes the same three
files directly — useful right after `make run` when you just want to `jq
'. | length' cases/<case_id>/client/status/flagged.json` from a terminal,
no server needed.

---

## Findings feed — `client/audit/p3_findings.json` (the AI-audit output)

The status split above is the *complete partition* (every pattern, one of
three buckets). The findings feed is the *exception report*: only what
needs attention, normalized into the cross-phase schema defined in
`audit-ui-shared.md` §Findings Feed (deterministic `finding_id`s, `refs`,
`for_agent.read` paths, template `suggested_action`s), regenerated by the
same Refresh. This is the file a Claude Code session reads instead of
re-deriving problems from five p3 artifacts. The p3 kind taxonomy — every
kind is something a screen in this spec already renders, serialized:

| kind | severity | fires when | chua now (snapshot) |
|---|---|---|---|
| `flagged_pattern` | high | `flag_type` non-null — one finding per pattern, carrying flag_type, `flag_description` verbatim, leaf_count, suggestion presence | 61 |
| `hinted_still_flagged` | high | `hinted: true` and still flagged — §2 evidence existed and didn't land (the d2019620 case) | subset of 12 hinted |
| `vacuous_suggestion` | high | §5 suggestion whose members are all zero-valued (the AIRASIA `0 == 0` failure mode) or whose per-member diffs are uniformly 0 against a zero sum | 1 known |
| `low_file_assignment` | medium | a source file's assigned% below threshold (default 75%) | Sales-Summary at 63.3% |
| `review_incomplete` | medium | `stats.review_complete: false` — the p4 gate is closed | true |
| `skipped_pattern` | info | deliberate skips, grouped into one finding per file (counts + templates) — deliberate but worth a periodic glance, esp. since skips carry no LLM rationale (see §LLM commentary) | 108 patterns |

Bug tickets (§Bug Board) stay separate and human-authored with frozen
snapshots; findings are derived and vanish when a rerun fixes them — the
two files answer "what did a human judge" vs. "what does the data show
right now."

---

## Screen 1 — Pattern Board (landing page)

One row per pattern, the whole case at a glance.

```
┌ chua-a-2026-02 ── p3 audit ─────────────────────────────────────────────────────────────┐
│ 320 patterns · 4,961 leaves · 151 clean · 108 skip · 61 flagged · 12 hinted              │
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
(chua's `acct-1.0` has 30, 23 currently used); grouping by measure caps the audit
surface at 30 buckets regardless of whether the case has 320 patterns or
4,961 leaves. It's a **toggle on Screen 1** ("Group by: Pattern | Measure"),
not a separate page — same filters, same underlying join, just pivoted.

```
┌ chua-a-2026-02 ── p3 audit ─── Group by: [ Pattern ] [●Measure] ─────────┐
│                                                                            │
│  ⚑ unassigned / flagged              428 leaves  (8.6% of case)  ⚠       │
│  ○ skipped (deliberate)              406 leaves  (8.2% of case)          │
│                                                                            │
│  clearing.ewallet.tng                27 patterns  1,240 leaves $103,729.74│
│  clearing.card.debit                 15 patterns    549 leaves  $91,649.18│
│  stats.trans_count                   46 patterns    307 leaves   $3,451.00│
│  clearing.card.amex                  12 patterns    307 leaves  $17,532.49│
│  clearing.online_transfer             9 patterns    244 leaves $317,028.05│
│  clearing.card.visa                  11 patterns    244 leaves $262,878.81│
│  clearing.cash                        7 patterns    120 leaves $226,298.45│
│  clearing.voucher                     7 patterns    121 leaves   $8,890.00│
│  expenses.professional_fees           3 patterns    183 leaves   $2,504.56│
│  sales.net                            2 patterns     56 leaves $124,523.75│
│  ... (12 more measures)                                                  │
└────────────────────────────────────────────────────────────────────────┘
```

These are real numbers pulled from chua-a-2026-02's current output (a live
snapshot — see the caveat above; exact figures will drift on rerun, the
shape of what this view surfaces won't). Two things this grouping shows that
Screen 1 (pattern-ordered) hides:

- **`flagged` + `skipped` is 16.8% of the case.** That single number is what
  actually tells you whether a run is trustworthy at a glance, and it's
  invisible when scrolling pattern rows in file order — you'd have to hold a
  running count in your head across 320 rows to reconstruct it. (This is the
  same figure as the Case Summary header above — Screen 1b's pinned buckets
  and the Case Summary component are the same computation, just placed in
  two different spots.)
- **`stats.trans_count` has 46 patterns for 307 leaves; `clearing.card.amex`
  has 12 patterns for the identical 307 leaves.** Same leaf count, 4x the
  pattern count — worth a look: is `trans_count` legitimately fragmented
  across more source columns/files, or did something that should have
  folded into fewer patterns not fold? You only ask that question by seeing
  the two rows stacked with matching leaf counts; pattern order would put
  them 30+ rows apart with no shared context.

**Row = measure.** Columns: measure path, `kind`/`normal_side` badge (from
the registry — lets you sanity-check e.g. a `debit`-side measure isn't
holding an implausible sign), pattern count, leaf count, **sum of `value`
across all member leaves** (monetary measures only — `kind: "count"`
measures like `stats.trans_count` show a leaf count, not a currency sum,
since summing counts is meaningless). The value sum is the thing you'd
naturally do by hand anyway if this were a paper ledger — "does
`sales.net` for the month look like $124,523.75? plausible" — so surface it
instead of making you compute it.

**Expand a measure row** → the contributing patterns, each showing
`template`, `source_file_name`, `leaf_count`, and its own value sum — i.e.
Screen 1's row shape, just scoped to that one measure instead of the whole
case:

```
▾ clearing.card.amex — 12 patterns, 307 leaves, $17,532.49
   {period}.AMEX                    Sales-Summary-Feb'26.xlsx        28 leaves  $1,234.00
   {period}.AMEX Local Tender       Sales-Payment-Analysis-Feb'26     28 leaves  $1,478.60
   SUMMARY.{period}.AMEX            CREDIT-CARD-RECON-2026-CBSB        2 leaves  $  167.00
   ... 9 more
```

This is where a real mis-grouping jumps out: if a pattern that's obviously
"cash tips" ended up filed under `clearing.card.amex`, it's sitting right
next to seven AMEX-labeled patterns and looks wrong immediately — no
column-scanning needed, just "does this row belong with its neighbors."

**Unassigned/flagged and skipped are their own pinned buckets** at the top,
always visible regardless of the measure list — they're not a measure, but
they're exactly where you spend most of your review time, so they shouldn't
require scrolling past the measure rows to reach.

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

**Actions → write path — DEFERRED, not in v1.** Per the 2026-07-13 scope
decision (no transaction editing yet), these buttons are not built in v1;
the panel ships read-only and the only in-app action is `[ 🐛 Flag as bug ]`
(which writes UI-owned `client/bugs.json`, never pipeline files). The
mapping below is kept because it's the agreed design for when the edit
scope unlocks — every button maps directly to
`categorize/review.py:review_action()`, no new write logic, the UI is a
thin client over code that already exists and is tested:

| Button | `action.type` | Notes |
|---|---|---|
| Accept | *(no-op)* | Clean/hinted patterns need no write — "silence is acceptance" per spec |
| Override measure | `override` | measure picker constrained to registry leaves; can also set a flag |
| Resolve flag | `resolve_flag` | clears flag, optionally sets measure |
| Accept suggestion | `accept_suggestion` | only shown if a §5 suggestion exists; requires `suggestions` artifact passed to `review_action` |
| Reject suggestion | `reject_suggestion` | suggestion → `status: rejected`, pattern stays flagged |

When the write path lands, every action re-runs `is_review_complete()` and
updates the top-bar stats live; when it flips true the UI should surface
"ready for p4" clearly (that flag currently gates whether `finalize()` even
runs). In read-only v1 the top bar still shows `review_complete` verbatim —
it just can't change it.

---

## Screen 2c — the grid you actually remember (rows × columns)

Screen 2's source/result panel above is correct but abstract — it shows one
pattern in isolation. When you looked at the client's actual file, you saw
**a spreadsheet**: rows of dates down the side, columns of payment types and
stats across the top. This screen rebuilds that, because that's the shape a
human audits fastest — not because the underlying data changed, but because
recognizing "this is the AMEX column" is faster than reading a `template`
string.

```
period       Trans.Count  Guest Count  AMEX    VISA    MASTER  MYDEBIT  CASH    TNG     AIRASIA
2026-02-01       30           49       116.60  828.70  677.20  106.40   280.20  120.00    0.00
2026-02-02       27           27       101.20  436.60  129.80   55.00   151.40   19.80    0.00
2026-02-03       31           33        80.30  239.65  577.50    0.00    83.50    0.00    0.00
2026-02-04       22           30         0.00  439.95  173.25   39.60   134.20  294.80    0.00
2026-02-05       29           39         0.00 1509.90  328.55  241.35   313.00   97.25    0.00
...              stats·       stats·    clear-  clear-  clear-  clear-   clear-  clear-   ⚑ NOT
                 trans_count  guest_ct  ing.    ing.    ing.    ing.     ing.    ing.     assigned
                              amex      visa    card.   card.   cash    ewal-
                                        master  debit           let.tng
```

**The rule: one source column = one pattern = one measure.** Clicking a
column header selects the whole column (exactly like Excel) and opens a
panel below with that column's `pattern_id`, `template`
(`{period}.<column header>`), `leaf_count`, `decided_by`, and the resulting
measure — or the flag, if it has one. `AIRASIA` renders in the danger color
and stays unhighlighted-measure specifically because it's a real column that
got no measure, sitting one column away from seven that resolved cleanly —
that adjacency is the whole point of building this as a grid instead of a
list.

**Clicking an individual cell (not just the header) drills one level
deeper.** The column click answers "what measure did this whole pattern
get"; the cell click answers "what exactly is *this* value, and where did
it come from" — the two are different questions and both need to be one
click away. Clicking any data cell opens a small inspector anchored to that
cell:

```
┌ 2026-02-01 · CREDIT ───────────────────────────────────────────┐
│ file      chua-a-Sales-Summary-Feb'26.xlsx                     │
│ tab       Sheet1                                                │
│ cell      U9                                                    │
│ path      2026-02-01.CREDIT                                     │
│ value     0                                                     │
│ pattern   04833698 → flagged: other                             │
│ comment   "CREDIT is ambiguous; could refer to multiple card    │
│            types or credit sales, not directly mapped in        │
│            registry." — agent:C-1                                │
│ [ open full pattern detail → ]  [ transaction journey → ]       │
└──────────────────────────────────────────────────────────────┘
```

`file` + `tab` + `cell` are read straight off that leaf's
`case_all_transactions` record (`source_file_name`, `source_tab`,
`source_cell`) — this is the literal answer to "which sheet it's from and
which cell I just clicked on." The inspector is deliberately lightweight
(no actions here — override/resolve/flag-as-bug stay on the full pattern
panel) since a cell is never the unit of decision; it's a `[ open full
pattern detail ]` link away from the same Screen 2 panel the column header
click already opens, and a `[ transaction journey ]` link away from the
cross-phase one-stop view (`audit-ui-shared.md` §Transaction Journey): that
same transaction's p1 extraction, p2a2 dims/value/fold, this p3 decision,
and — once p4 has run — every tie, exception, and recon flag that ever
touched it. Every leaf id rendered anywhere in this spec (member tables,
suggestion diff rows, sample lists) gets the same link.

**Where this view comes from, mechanically — no new backend field:**
Screen 2c groups sibling patterns that share `source_file_name` +
`source_tab` + identical `dims_coverage` except for the `period` dim, and
lays them out as columns; rows are the union of `period` values across
those siblings, read from each pattern's member leaves in
`case_all_transactions.json`. This is a client-side reshape of data Screen 1
and Screen 2 already fetch — not a new artifact, not a new upstream
concept.

### Why "Screen 2c," not "the" pattern detail view — and what happens when it doesn't apply

Every case built so far (chua, mike-a) is a `.xlsx` **report-shaped** file —
literally the only shape `p1-sheet-extractor` extracts today. There is no
`source_file_type` field anywhere in the data model; every pattern currently
*is* a spreadsheet column, which is exactly why the grid works as the
default. But `docs/general-ard.md` §3.0 already flags that this won't stay
true: **listing-shaped** files (bank statement exports, invoice registers —
row-per-transaction, where the *description* is the semantic key, not a
column header) don't fold into columns at all. p2a2's fold degrades to
near-singletons for those, and `general-ard.md` proposes a future
**document type** tag (report-shaped vs. listing-shaped, and whatever a PDF
extractor eventually produces) to let both coexist.

Two consequences for this spec, kept deliberately small since nothing
listing-shaped exists in the repo to build against yet:

- **The grid is a rendering mode, not a rewrite of Screen 2.** The selection
  rule above ("≥2 sibling patterns under the same tab, varying only by
  `period`") is a structural check over fields p2a2 already emits — it's not
  gated on a `source_file_type` tag that doesn't exist. If a future
  listing-shaped file produces patterns that don't share that shape (mostly
  singletons, no common `period` axis), the check simply fails and Screen 2
  falls back to its plain source/result panel unmodified — no separate
  build, no crash, no special-casing a document type the pipeline doesn't
  emit yet.
- **When `general-ard.md`'s document-type tag does land**, swap the
  structural heuristic for reading that tag directly (`report` → grid,
  `listing` → a description-keyed table: one row per transaction, a
  `description` column instead of a header row, closer to a bank feed than
  a pivoted sheet). That's a small, contained change to the mode-selection
  logic in Screen 2c, not a new screen.

---

## The click-through chain, end to end

This is what ties every screen above into one path instead of separate
features. Starting from "click `flagged`" on the Case Summary bar:

```
Case Summary: click "flagged"
  → Screen 1 list filters to the 428 flagged records' 61 patterns
    → click a pattern row, e.g. "{period}.CREDIT"
      → Screen 2c opens: chua-a-Sales-Summary-Feb'26.xlsx, Sheet1,
        the CREDIT column highlighted among its siblings
        → click any cell in that column, e.g. 2026-02-01
          → cell inspector: file, tab, source_cell=U9, value=0,
            pattern outcome, and the agent's comment verbatim
            → "open full pattern detail" → back to Screen 2's full panel
              (hints, §5 suggestion if any, flag-as-bug)
              → "transaction journey" → the cross-phase terminus
                (audit-ui-shared.md): p1 extraction → p2a2 dims/value/fold
                → this p3 decision → p4 fact/tie/exception/flag, with the
                record's edit_log rendered verbatim as the spine
```

Every step down this chain is a **click, not a search** — you never type a
pattern_id or a cell reference to get here; you land on it by recognizing it
visually, the same way you would in the original spreadsheet. And the chain
never dead-ends at p3: the journey panel is the shared bottom of *every*
drill path in both tabs, so "open, and open, and open" always terminates at
one transaction's full pipeline history.

---

## LLM commentary — what's actually captured, and what isn't

You asked to "dig out" LLM comments on flagged and skipped patterns and
surface them. I checked what's actually in the real chua data (both the
parsed `outcome_maps.json` and the pre-parse raw `2.2_llm_out.json` per
`3_runs/C-n/`) before writing this, rather than assume — the honest answer
differs by status:

| Status | What's captured | Where |
|---|---|---|
| **flagged** | Yes — `flag_description` is a genuine one-line LLM comment, e.g. `"CREDIT is ambiguous; could refer to multiple card types or credit sales, not directly mapped in registry."` | `case_all_transactions.json` per record, already spec'd into Screen 2's "Agent decision" block |
| **assigned (clean)** | No comment by design — a clean assignment is silent, `flag_description: null` | n/a |
| **skipped** | **Nothing exists to dig out.** I checked chua's actual `2.2_llm_out.json` (the raw, pre-validation completion) — deliberate skips come back from the model as `{"measure": null, "flag_type": null, "flag_description": null}` with no free text anywhere, not even in the unparsed wire-level response. This isn't a UI gap; there's no reasoning captured at any layer to surface. | — |
| **hint hypotheses** (§2, shown on hinted patterns) | Not an LLM comment — these are **code-generated** evidence strings from `repair_hints.json`, computed before the agent ever runs. Worth keeping visually distinct from `flag_description` so it's clear which is the model talking and which is arithmetic. | `2_repair_hints.json` |
| **harness diagnostics** | When present: `reprompt_reason` and `rejected` entries per turn in `2_transcript.json` — e.g. a validation rejection ("pattern_id outside dispatch scope") that forced a re-prompt. In chua's current run every session resolved in one clean turn, so these are empty, but the field exists and should render as a collapsible "session diagnostics" block on the pattern panel whenever non-empty — this is genuinely useful for the bug-report loop when a session *did* struggle. | `3_runs/C-n/2_transcript.json` |

**Recommendation, not something this spec builds:** if skip rationale
matters to you for auditing (and it's a reasonable thing to want — "why did
the agent decide this column was safely omittable" is a real question), that
requires a small change to p3's own Sub-C prompt/schema (`categorize/agent.py`
/ `harness.py`) to ask for and validate a short `note` on skip outcomes — the
schema already has a `note` field reserved on the record (per
`p3-design.md` §4), it's just never populated today. That's a p3 pipeline
change, out of scope for this audit-UI spec, but worth flagging as a
candidate bug/enhancement ticket once the UI exists, since it'd flow through
the exact Bug Board mechanism already spec'd above.

---

## Screen 3 — Bug Board (the fix-p3 loop)

The part of the ask that's about *improving* p3, not just checking today's
run. Any pattern (flagged, hinted, or even "clean" if you distrust it) can
be flagged as a bug from the detail panel. Bugs are **not** part of the p3
spec's own artifacts and are **not stored under `p3/`** — they live in a
sibling directory, `cases/<case_id>/client/`, alongside (not inside) the
pipeline's own numbered output. That separation is deliberate: `client/` is
entirely UI-owned state that p3 itself never reads, mirroring how `p2a2/`
and `p3/` are already separate directories for separate owners — a `make
clean` or a p3 rerun should never have any reason to touch it, and nothing
in `client/` should ever be able to affect p3's output.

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
itself: `cases/<case_id>/client/bugs.json`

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

**Cross-phase note:** the Bug Board is shared with the p4 tab
(`audit-ui-shared.md` §App shell) — a ticket can also reference a `tie_id`
or `exception_id`. Concretely, `pattern_id` above generalizes to a `refs`
object (`{ "pattern_id": … }` or `{ "tie_id": …, "exception_id": … }`);
the p4 spec adds its own `category` values. Everything else — snapshot,
export, storage location — is unchanged.

`snapshot` matters because case files get re-run out from under you — this
isn't hypothetical: while writing this spec, chua's own
`4_pattern_decisions.json` changed mid-session (pattern `d2019620`,
`(uncaptured cells).(M40)`, went from flagged `other` to a clean
`sales.adjustments` between two reads a few minutes apart, almost certainly
a live `ai`-backend rerun). If a bug ticket only stored a `pattern_id` and
you opened it later, you'd land on a pattern that no longer reproduces the
problem and have no record of what you actually saw. `snapshot` freezes the
evidence at flag time regardless of what the pipeline does afterward.

**Export → Claude Code prompt.** Selecting bugs and hitting export does two
things: (1) returns the markdown checklist below for copy-paste into a
Claude Code turn, and (2) persists that same markdown to
`cases/<case_id>/client/exports/<timestamp>-bugs.md` — so a Claude Code
session can `Read` the file directly (no clipboard dependency) and you keep
a dated paper trail of every fix-request batch you've sent, across however
many iteration rounds it takes:

```markdown
## p3 bugs — chua-a-2026-02 (2 open)

- [ ] **pattern `5b80cc4d`** (`chua-a-Sales-Summary-Feb'26.xlsx`,
  `{period}.AIRASIA`, 28 leaves) — category: bad_suggestion.
  §5 proposed `sales.service_charges` at confidence:high, but every member
  value is 0.0 and the "match" is `0.0 == 0.0` — vacuous, not evidence.
  Confidence scoring in `categorize/residual.py` should discount or reject
  matches where the member value is zero.
  See `cases/chua-a-2026-02/p3/5_repair_suggestions.json` (pattern_id=5b80cc4d).

- [ ] **pattern `d2019620`** (`chua-a-Sales-Summary-Feb'26.xlsx`,
  `(uncaptured cells).(M40)`, 1 leaf) — category: missing_registry_measure
  (snapshot taken while flagged `other`, before a later rerun resolved it
  to `sales.adjustments` — kept as a ticket anyway since the earlier
  behavior on the *same hint evidence* is itself worth understanding: why
  did an identical numeric_identity hint sometimes not resolve it?).
  See snapshot in this bug's `snapshot` field, not the live pattern file.
```

This is deliberately just Markdown, not an API call — you paste it (or
point Claude Code at the persisted file) into whatever session you want to
fix p3 with, and that session has zero dependency on the UI staying open.

---

## Non-goals (scope fence)

- **No transaction editing in v1** (scope decision 2026-07-13) — the only
  write target anywhere is the UI-owned `cases/<id>/client/` directory
  (`bugs.json`, `exports/`, `status/`, `audit/`). When the edit scope
  unlocks later, writes go exclusively through p3's existing
  `review_action()` path into `6_case_all_transactions.json` — never
  anything else inside `p2a2/` or `p3/`.
- **No editing of source `.xlsx` files** or re-running p1/p2a2 — this tool
  only reads/audits p3's output.
- **Not multi-user** — single reviewer, no auth, no concurrent-edit locking
  beyond what the Operator already guarantees on the backend.
- **Doesn't write into p4/p5** — p4's artifacts are read (by the shared
  Transaction Journey and the p4 spec's screens) but never written.
- **Not a registry editor** — override is constrained to *existing* registry
  leaves; adding a new measure to `input/registry/*.json` stays a manual,
  versioned, human-in-a-text-editor action per p3's own scope fence ("no
  registry growth by agents").
- **No dedicated non-sheet renderer** — every case built so far is a
  `.xlsx` report-shaped file, the only shape `p1-sheet-extractor` produces
  today. Screen 2c's grid degrades gracefully (falls back to Screen 2's
  plain panel) if it ever meets a pattern shape that isn't columnar; see
  Screen 2c for the reasoning. Building a listing-shaped or PDF-origin
  renderer is out of scope until `general-ard.md`'s document-type work
  actually lands upstream.

---

## Suggested architecture

**Backend:** one thin FastAPI service shared with the p4 tab — the full
consolidated endpoint table (shell, refresh, journey, findings, recon)
lives in `audit-ui-shared.md` §Architecture; below is just the p3 slice. It
does not reimplement anything — it's a read layer over the JSON files above
plus a new (equally small) `bugs.py` for the ticket CRUD, and later (when
the edit scope unlocks) a wrapper around `review.py:review_action()`. No
database — the JSON files on disk *are* the database, consistent with how
every other stage in this pipeline works.

```
GET  /cases/{id}/patterns                      → joined view: folded_shape ⋈ pattern_decisions ⋈ hints ⋈ suggestions
GET  /cases/{id}/patterns/{pattern_id}         → single pattern detail incl. resolved member leaves
GET  /cases/{id}/measures                      → Screen 1b aggregation: per-measure pattern/leaf count + value sum, + pinned flagged/skipped buckets
GET  /cases/{id}/bugs?status=open              → list bugs, reads cases/<id>/client/bugs.json
POST /cases/{id}/bugs                          → create bug (snapshot taken server-side), writes cases/<id>/client/bugs.json
PATCH /cases/{id}/bugs/{bug_id}                → status transitions
POST /cases/{id}/bugs/export                   → { bug_ids: [...] } → markdown string, also persists cases/<id>/client/exports/<timestamp>-bugs.md
GET  /cases/{id}/status-split                  → { summary, assigned, flagged, skipped }, auto-refreshing cases/<id>/client/status/*.json if stale
POST /cases/{id}/status-split/refresh          → force-regenerate (also part of the shell's case-wide POST /cases/{id}/refresh)

# deferred until the edit scope unlocks:
# POST /cases/{id}/review-action               → { pattern_id, action } → review_action() → writes 6_case_all_transactions.json
```

`cases/<id>/client/` is created on first write from any of the above,
sibling to `p2a2/` and `p3/` under the same case directory — never nested
inside either. `GET /cases/{id}/patterns` and `/measures` are both built by
grouping `status-split`'s three arrays differently, so the status split is
the one aggregation the rest of the API (and the Case Summary bar / Screen
1's status filter) all sit on top of — one computation, several views.

**Frontend:** Next.js (App Router) + React + Tailwind + shadcn/ui — the
default stack, settled 2026-07-13 (shadcn's table/dialog/badge primitives
are exactly what the filtering, side-panel, and forms here need). Routing
and dev-mode wiring (rewrite to the FastAPI service, journey overlay route)
are defined once in `audit-ui-shared.md` §Architecture. No auth, localhost
only, `next dev` alongside `uvicorn categorize.api:app`.

**Why a framework at all (vs. plain HTML+fetch)?** Considered — the data
itself is static JSON. But the detail panel has real interaction state
(expand/collapse member tables, the suggestion diff view, the multi-step
bug form) that's meaningfully less code with components than hand-rolled
DOM manipulation, and you'll be staring at this tool across many audit
sessions, so the setup pays for itself.

---

## Suggested build order

1. **Status split + Case Summary + Read-only Pattern Board + Measure Board +
   Detail + grid view** (Screens 1, 1b, 2, 2c minus the action buttons) —
   build the `status-split` aggregation first since Case Summary, Screen 1's
   filters, and Screen 1b's pinned buckets all sit on top of it; everything
   else here is a client-side reshape of that same data. Gets you full audit
   capability with zero write-path risk.
2. **Findings feed generator + Refresh wiring** — serialize what the boards
   already show into `client/audit/p3_findings.json` (goal 3), wired into
   the shell's ⟳ Refresh alongside the status split.
3. **Bug Board + export** — the fix-p3 loop.
4. *(deferred until the edit scope unlocks)* **Review actions wired to
   `review_action()`** — accept/override/resolve/accept-suggestion/
   reject-suggestion, live stats.

Cross-phase pieces (app shell, Transaction Journey) are sequenced in
`audit-ui-shared.md` and the p4 spec's build order — the journey lands
right after p4's Tie Board, and this tab's leaf links light up then.

Ship-check after each phase against the real chua-a-2026-02 and mike-a-2024
cases before moving on, per this repo's usual test discipline.

---

## Open questions for you

1. ~~Build-tooling call (framework vs. no-build vanilla JS)~~ — **resolved
   2026-07-13: Next.js + React + shadcn/ui + Tailwind (the user's default
   stack).**
2. Should "Accept" (silent, clean patterns) still write an `edit_log` entry
   (`by: "<you>", action: "reviewed"`) so there's an audit trail of *what
   you looked at*, not just what you changed? Spec's current write path
   only logs mutations. *(Moot until the deferred write path lands, but
   worth deciding before it does.)*
3. Bug tickets are stored per-case (`cases/<id>/client/bugs.json`, settled
   per your last message) — do you also want a cross-case bug dashboard once
   you're auditing multiple clients (an aggregator reading every case's
   `client/bugs.json`, no change to where each one is stored), or is
   per-case export enough for now?
