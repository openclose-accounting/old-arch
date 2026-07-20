# p4 Audit UI — Frontend Spec (proposal)

**Status:** proposal, not built. Companion to `p3-audit-ui-spec.md`; shared
shell, Transaction Journey, findings schema, and refresh semantics live in
`audit-ui-shared.md` — this doc only defines the Reconciliation tab's
screens and the p4 findings taxonomy.

## The problem

p4's final artifact, `7_recon_report.json`, says `status: "recon_complete"`
and `matched: 55/55`. Read literally, that's a clean bill of health. The
actual chua-a-2026-02 run behind those numbers (snapshot 2026-07-13 ~10:54,
same live-drift caveat as the p3 spec):

- **10 ties planned → 2 confirmed, 3 rejected, 5 insufficient.** The 55/55
  "matched" counts *only the two confirmed ties' instances* — the 83
  mismatched instances inside the three rejected ties are excluded from the
  headline by design (a rejected tie means "wrong pairing", not "83real
  discrepancies"), but a human reading `matched: 55/55` doesn't know that.
- **The tie the design doc predicted would confirm, failed.** `p4-spec.md`
  §4 predicted completeness would confirm 22/28 with rounding; the real
  planner paired completeness LHS to the **CBSB credit-card recon file's**
  measures instead of the payment-analysis file, and it rejected 0/28 with
  diffs like 1,943.60. Whether that's a planner bug, a catalogue gap, or a
  genuinely untieable case is exactly the judgment a human needs the UI for.
- **Every derivation graph is empty.** 0 formula edges case-wide (p2a2's
  `5_formula_edges.json` carries none), heuristic pass verified nothing →
  210 unplaced aggregate candidates, and §5's backward walk can never
  descend below tie grain.
- **2,269 of 4,961 facts are unusable** (1,100 null values, 1,169 carrying
  unresolved p3 flags) and 1,909 are out of period — none of them were ever
  *in* the reconciliation.

So the p4 audit question is different from p3's. p3 asks "did each pattern
get the right measure?" p4 asks **"what fraction of this case's numbers
were actually checked, did the checks pass, and what exactly is the story
behind each miss?"** — a funnel audit, not a row audit. The UI's job is to
render that funnel honestly (goal 1), let every stage of it open down to a
single transaction's full history (goal 2), and compile every leak in the
funnel into `client/audit/p4_findings.json` (goal 3).

## The audit unit is the tie, then the instance, then the exception

The volume story is even friendlier than p3's: chua has **10 ties**, **~85
alignable instances**, **1 exception**, **1 client question**. A human can
read every tie row. What they can't do without the UI is *connect* the
layers — tie → the 28 daily instances behind its score → the transaction
ids behind one day's lhs/rhs → what p1–p3 did to those transactions. Every
join key already exists on disk (`instances[].lhs_ids/rhs_ids`,
`exceptions[].isolated_to`, `edit_log[].by: "agent:R-1"`).

## Data sources (all read-only)

| File | Used for |
|---|---|
| `cases/<id>/p4/1_fact_table.json` | coverage denominators: `stats.unusable_by_reason`, `out_of_period`, per source×measure counts; per-fact `usable`/`in_period`/`node_role` for journeys |
| `cases/<id>/p4/2_derivation_graph_<file>.json` | edges/roots/`unplaced`/`rejected_edges` per source file — Coverage Board + journey graph card |
| `cases/<id>/p4/3_tie_plan.json` | the tie rows: lhs/rhs (file + measures + agg + period_shift_days), align_on, tolerance, **`rationale`** (planner's own words), `unmatched_measures`, `rejected_at_validation` |
| `cases/<id>/p4/3_run/*` | planner dispatch + transcript — Tie Detail's "why did the planner pair these" provenance |
| `cases/<id>/p4/4_tie_results.json` | scores + full `instances[]` (dims, lhs_value, rhs_value, diff, status, explained_by, lhs_ids, rhs_ids, lag_offset), `retry` |
| `cases/<id>/p4/5_exceptions.json` | exceptions + detector_hits + clusters |
| `cases/<id>/p4/6_outcome_maps.json` | Sub-R resolutions/flags/client_questions/evidence per exception_id — **the join source for interpretations, not `6_runs/`** (see caveat) |
| `cases/<id>/p4/6_runs/R-n/*` | session transcripts + `3_report.json` (status incl. `force_flagged`, turns) — linked from exceptions, never enumerated as current state |
| `cases/<id>/p4/7_recon_report.json` | summary block, merged exceptions, `client_questions`, `coverage` |
| `cases/<id>/p4/7_case_all_transactions.json` | final per-record state incl. p4 flag write-backs + `edit_log` |
| **`cases/<id>/client/audit/p4_findings.json` (new, generated)** | goal 3's output — see §Findings feed |

**A live caveat, found while writing this — stale session dirs.** chua's
`6_runs/` currently holds **12** session directories (R-1…R-12), but the
current run produced only **one** cluster/session: R-1 (mtime 10:54).
R-2…R-12 (mtime 10:44) reference exception ids x-003…x-223 from a previous
run whose `5_exceptions.json` no longer exists. Two implications, both
binding on the build:

1. **Current state joins come from `6_outcome_maps.json` + `5_exceptions.json`
   only.** `6_runs/` is an archive; a session dir is shown only when an
   exception's `by: "agent:R-n"` (or a findings entry) points at it.
2. Orphaned run dirs are themselves worth surfacing — they're a `stale_run_dirs`
   finding (info severity), because a Claude Code session pointed at `6_runs/`
   cold would otherwise reconstruct a phantom 224-exception case.

---

## Recon Summary — the honest funnel, at the top of every p4 screen

The analog of p3's Case Summary: computed once server-side, rendered on
every Reconciliation screen, **every segment is a click-to-filter** (same
interaction rule as p3's summary bar). Its job is to un-hide what
`recon_report.summary` compresses:

```
┌ chua-a-2026-02 ── reconciliation summary ─────────────────────────────────┐
│  status: recon_complete · 1 client question · needs_human: 1              │
│                                                                            │
│  FACTS INTO THE FUNNEL                                                     │
│  4,961 records → 2,269 unusable (1,100 null value · 1,169 p3-flagged)     │
│               → 1,909 out of period                                        │
│               → 783 facts actually reconcilable (15.8%)  ⚠                │
│                                                                            │
│  TIES        ██ confirmed 2   ██ rejected 3   ░░ insufficient 5           │
│  INSTANCES   matched 55 · within_tolerance 0 · mismatched 0*              │
│              *inside confirmed ties — rejected ties held 83 mismatches    │
│  EXCEPTIONS  needs_human 1 · auto_explained 0                             │
│  COVERAGE    unmatched measures 11 · unplaced aggregates 210 ·            │
│              empty graphs 4/4 files  ⚠                                    │
└────────────────────────────────────────────────────────────────────────┘
```

**The "facts into the funnel" line is the number that answers goal 1.**
`recon_complete` + `matched 55/55` reads as "all good"; *"only 15.8% of the
case's records were ever reconcilable"* reads as what actually happened.
Every figure is a straight tally over `1_fact_table.json.stats` and
`4_tie_results.json` — no new computation, just no hiding. The `*` footnote
rule is mandatory: any instance count shown case-wide must say which tie
statuses it includes.

**Sources:** `fact_table.stats` (funnel line), `tie_results` (tie/instance
lines), `recon_report.summary` + `exceptions` (exception line),
`recon_report.coverage` + graph files (coverage line).

---

## Screen R1 — Tie Board (landing page of the Reconciliation tab)

One row per tie instance from `3_tie_plan.json ⋈ 4_tie_results.json`. Ten
rows for chua — the whole reconciliation on one screen, in plain language.

```
┌ ties ──────────────── [ status: All ▾ ] [ type: All ▾ ] [ file: All ▾ ] ──┐
│ STATUS        TIE        TYPE          WHAT IT CHECKS                SCORE │
│ ● confirmed   T-CAS-004  cash_custody  POS cash ↔ cashier cash       27/28 │
│                                        (payment-analysis ↔ cash-in-hand)  ⚑1│
│ ● confirmed   T-CAS-005  cash_custody  …                             28/28 │
│ ✕ rejected    T-COM-001  completeness  tenders ↔ net sales+svc        0/28 │
│                                        re-planned once, rejected again     │
│ ✕ rejected    T-COM-002  completeness  …                              0/27 │
│ ✕ rejected    T-CAS-003  cash_custody  …                              0/28 │
│ ◌ insufficient T-AGG-006 aggregation   day sums ↔ month total          1 ✓0│
│ ... 4 more insufficient                                                    │
└────────────────────────────────────────────────────────────────────────┘
```

**Columns:** status (`confirmed`/`rejected`/`insufficient` from §4), tie_id,
tie_type, a **plain-language "what it checks" line** rendered from
lhs/rhs — `"<lhs measures> in <lhs file> should equal <rhs measures> in
<rhs file>, per <align_on>"` — plus the score as `matched/checked` (never
the bare 0-1 float; `27/28` communicates, `0.964` doesn't), the `retry`
string verbatim when present, a `⚑N` chip when exceptions hang off the tie,
and a one_sided count when non-zero.

**Sort:** rejected first, then insufficient, then confirmed (mirror of p3's
flagged-first rule — the broken thing is the reason you opened the tab).
**Filters:** status, tie_type, source file (either side), has-exceptions.

**Why rejected ties rank above confirmed:** a rejected tie is either a
planner mistake (fix the catalogue/prompt) or a real systemic break in the
client's books — both are exactly the "areas of improvement" the user wants
compiled. They are never noise.

---

## Screen R2 — Tie Detail (the day-by-day evidence)

Click a tie row → the instance grid. This is p4's equivalent of p3's
Screen 2c insight: the evidence is *daily rows*, so render it as the
spreadsheet the accountant would have built by hand.

```
┌ T-COM-001 · completeness · ✕ rejected (re-planned once, rejected again) ──┐
│                                                                             │
│  LHS  Σ clearing.{card.amex, card.debit, cash, ewallet.grab, ewallet.tng,  │
│         online_transfer, voucher}                                           │
│       from chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx                  │
│  RHS  sales.net + sales.service_charges                                     │
│       from chua-a-Sales-Summary-Feb'26.xlsx                                 │
│  align on: period · tolerance: cash_rounding (|diff| ≤ 0.05 × cash txns)   │
│                                                                             │
│  planner's rationale (verbatim): "Every payment tender collected should    │
│  sum to the reported net sales plus service charges — nothing tendered     │
│  should be missing from the top-line sales figure."                        │
│  ⚠ audit note: the LHS is the CBSB bank-recon file, not the POS            │
│    payment-analysis file — is that the pairing the rationale describes?    │
│                                                                             │
│  period       lhs Σ        rhs Σ        diff       status                  │
│  2026-02      108,844.05   —            —          one_sided               │
│  2026-02-01     7,202.70    5,259.10    1,943.60   ✕ mismatch              │
│  2026-02-02     3,819.80    3,157.40      662.40   ✕ mismatch              │
│  ...28 rows, all mismatch                                                   │
│                                                                             │
│  [ planner session transcript → ]   [ 🐛 flag as bug ]                     │
└─────────────────────────────────────────────────────────────────────────┘
```

Rules, each earning its place:

- **Both sides fully spelled out** (file + measures + agg +
  `period_shift_days` when non-zero) — the T-COM-001 failure is only
  diagnosable because the reader can *see* the planner picked the CBSB file
  as LHS. A tie detail that showed only `tie_type: completeness` would hide
  the one fact that matters.
- **The planner's `rationale` renders verbatim, labeled as the model's own
  words** — same voice-separation rule as p3's `flag_description` vs.
  code-generated hints. When the rationale describes a different pairing
  than the lhs/rhs fields encode (as here), that gap is the finding.
- **Tolerance policy in plain language**, from a fixed dictionary keyed on
  policy name (`exact` → "|diff| ≤ 0.01", `cash_rounding` → "≤ RM0.05 ×
  cash-transaction count", `lag_window` → "±k days, best offset kept",
  `lag_and_fee` → "lag plus fitted fee ≤3.5%"). `lag_offset` and
  `explained_by` display per instance when set.
- **Every lhs Σ / rhs Σ cell is clickable** → a popover listing the
  `lhs_ids`/`rhs_ids` behind it with each fact's `source_infile_path` and
  value (from fact_table), each id linking to its **Transaction Journey**
  (shared spec). For T-COM-001's LHS that's 7 tender facts per day — the
  popover *is* the "which cells does this number come from" answer.
- **one_sided rows render prominently, not as blanks** — chua's only real
  exception (x-001) is a one_sided day; a grid that greyed them out would
  bury the most interesting row type.
- `[ planner session transcript → ]` opens `3_run/2_transcript.json`
  rendered turn-by-turn (dispatch → completion; re-prompt turns labeled) —
  the "why did the model do this" trail without leaving the app.

**Insufficient ties get the same panel** with a banner explaining the
verdict in words: *"only 1 aligned instance (need ≥3) — LHS is day grain,
RHS month grain, and 28 day-side instances found no month-side counterpart
(one_sided: 28). Likely cause: the month total sits in a pattern that p3
skipped or that carries no `agg` path."* All of that sentence is computable
from fields already present (`checked`, `one_sided`, both sides' grains).

---

## Screen R3 — Exceptions & Client Questions

The human-judgment residue: everything §5/§6 could not auto-explain, joined
`5_exceptions.json ⋈ 6_outcome_maps.json ⋈ clusters ⋈ 6_runs/R-n/3_report.json`.

```
┌ exceptions (1) ─────────────────────── [ status: All ▾ ] [ tie: All ▾ ] ──┐
│ x-001 · tie T-CAS-004 · 2026-02-01 · PAV                                   │
│   what: one_sided — RM280.20 recorded by cashier (rhs 1d53e6f1), no POS    │
│         counterpart found on the lhs for that day                          │
│   detectors: none fired                                                    │
│   Sub-R (agent:R-1, 1 turn, complete): flag requires_more_information —    │
│   "no lhs counterpart at all for tie T-CAS-004 at 2026-02-01/PAV"          │
│   evidence: get_tie_results(T-CAS-004)                                     │
│   ❓ client question: "We could not find a matching figure … Was this      │
│      period's source data captured?"                                       │
│   [ txn 1d53e6f1 journey → ] [ tie T-CAS-004 → ] [ session R-1 → ] [ 🐛 ] │
├────────────────────────────────────────────────────────────────────────────┤
│ CLIENT QUESTIONS (1) — the case's deliverable to the client                │
│  1. "We could not find a matching figure on the lhs side of tie            │
│     T-CAS-004 for 2026-02-01/PAV. Was this period's source data            │
│     captured?"                        from: x-001    [ copy all ]          │
└────────────────────────────────────────────────────────────────────────┘
```

- **The "what" line is composed, not copied**: dims + diff (or "one_sided" +
  the present side's value + measure) + the isolated ids' human labels —
  because `diff: null` and a bare id list is what the JSON says, and "RM280.20
  recorded by cashier, nothing on the POS side" is what a human needs (goal 1).
- **Client questions are pinned as a first-class list** — they are p4's
  user-facing product (feeds the eventual send-to-client flow, out of scope
  now; `[copy all]` is the v1 affordance). Rendered dims are prettified
  (`2026-02-01 / PAV`), never the Python-dict-repr strings currently
  embedded in the generated text — and that repr leak (`{'period':
  '2026-02-01', 'outlet': 'PAV'}` inside a client-facing question) is
  itself a findings entry (`unpolished_client_question`, medium), because
  the fix belongs in Sub-R's prompt/template, not in UI patching.
- **Session chip shows harness health**: R-n's `3_report.json` `status` and
  `turns`. `force_flagged` sessions (an agent that hit the turn cap and got
  its leftovers force-flagged — 3 of the 12 archived chua sessions ended
  that way) render with a warning chip; those flags are harness verdicts,
  not model judgments, and the reader must be able to tell.
- Each exception links: implicated transactions (journey), the tie, the
  session transcript, and Bug Board.

---

## Screen R4 — Coverage Board (what was never checked)

The rest of `recon_report.coverage`, plus fact-table exclusions — the
areas-of-improvement surface. Four collapsible sections, each row expandable
to the facts behind it:

```
▾ unmatched measures (11) — planner found no catalogue tie for these
   chua-a-Sales-Summary-Feb'26.xlsx · clearing.card.amex
     "no counterpart measure found in inventory for any catalogue tie_type"
     → but Sales-Payment-Analysis also carries clearing.card.amex — why no
       aggregation/completeness pairing? [28 facts →]
   ... 10 more
▾ unplaced aggregates (210) — totals the derivation graphs never verified
   grouped by file; chua: 83 + 126 + 1 + 0 — see empty-graph finding
▾ unusable facts (2,269)
   null_value 1,100 · p3_flag:conflict 562 · p3_flag:other 393 ·
   p3_flag:requires_more_information 214
   → each p3_flag row deep-links to the Categorization tab filtered to that
     flag_type — closing the loop: p4's coverage debt IS p3's open review
▾ out of period (1,909)  ·  insufficient ties (5, see Tie Board)
```

The `unusable facts` section is the bridge between the two tabs: p4's
biggest coverage hole is unresolved p3 flags, so the row links straight into
p3's Pattern Board pre-filtered — one click from "recon couldn't use 562
conflicted facts" to the 562 facts' patterns.

---

## The click-through chain, end to end (real ids)

Goal 2, traced through actual chua data:

```
Recon Summary: click "needs_human 1"
  → Screen R3 filtered to x-001
    → "tie T-CAS-004 →"  → Screen R2: 27 matched days + the one_sided
       2026-02-01 row highlighted
      → click the rhs value 280.20 → popover: 1d53e6f1 ·
         "…DEBIT.CASHIER (RM)" · CASH COLLECTION!E8
        → "journey →" → Transaction Journey (shared spec):
           p1 extraction → p2a2 dims/value → pattern e04547c2 →
           p3 cash_on_hand.receipts by agent:C-3 →
           p4 tie T-CAS-004 rhs → exception x-001 →
           flag by agent:R-1 → the client question, verbatim
```

Every step is a click, no typing, and the terminus shows the whole pipeline
history for that one cell — the one-stop shop.

---

## Findings feed — `client/audit/p4_findings.json`

Schema and regeneration rules in `audit-ui-shared.md`. The p4 kind
taxonomy, every one grounded in something the current chua run actually
exhibits, with the deterministic rule that emits it:

| kind | severity | fires when (rule over artifacts) | chua now |
|---|---|---|---|
| `rejected_tie` | high | `tie_results` status=rejected (include lhs/rhs spec, score, 3 sample diffs, retry) | 3 |
| `needs_human_exception` | high | exception with `resolution: null` (include flag, client_question, isolated ids) | 1 |
| `empty_derivation_graph` | high | a graph file with 0 edges and >0 unplaced | 4/4 files |
| `low_reconcilable_share` | high | reconcilable facts ÷ total < threshold (default 50%) | 15.8% |
| `insufficient_tie` | medium | status=insufficient (include checked, one_sided, both grains) | 5 |
| `unmatched_measure` | medium | each `tie_plan.unmatched_measures[]` entry; escalate the description when the same measure exists in ≥2 files (a pairing the planner *could* have made) | 11 |
| `unusable_facts` | medium | one finding per `unusable_by_reason` key over a floor (default 50) | 4 reasons |
| `out_of_period_facts` | medium | `stats.out_of_period` over floor | 1,909 |
| `unpolished_client_question` | medium | client_question text contains raw dict-repr / internal ids | 1 |
| `force_flagged_session` | medium | any *current-run* R-n `3_report.json` status=force_flagged | 0 current (3 archived) |
| `plan_validation_rejects` | medium | `tie_plan.rejected_at_validation` non-empty | 0 |
| `stale_run_dirs` | info | `6_runs/R-n` dirs whose session ids appear nowhere in current `6_outcome_maps.json` | 11 |
| `unplaced_aggregates` | info | per file, count from graph `unplaced` (info because it's subsumed by `empty_derivation_graph` when total) | 210 |

`suggested_action` strings are template-per-kind (e.g. `rejected_tie` →
"Read the planner transcript at 3_run/2_transcript.json; decide whether the
pairing, the catalogue tie_type, or the client's books are at fault; if
pairing, this is a §3 prompt/catalogue fix in backend/p4-reconciliation").

---

## Non-goals (scope fence)

- **Read-only** — no re-running p4, no editing ties/exceptions/transactions
  (per the 2026-07-13 scope decision; the only writes are `client/bugs.json`
  and the generated `client/status/*` + `client/audit/*`).
- **No client-question sending** — the questions list is rendered and
  copyable; mailing/portal delivery is a later feature.
- **No tie-catalogue editing** — same rule as p3's registry fence.
- **Single user, no auth** — dev mode.
- **No p5** — the report's `needs_human` gate is displayed, never acted on.

## Suggested build order

1. **Recon Summary + Tie Board + Tie Detail (read-only)** — plan ⋈ results
   join plus the instance grid; delivers the funnel and the day-by-day
   evidence with zero write risk. Includes the `GET /recon/*` endpoints.
2. **Transaction Journey** (shared) — it's the terminus of every chain in
   both tabs, and p4's screens are where it pays off first (lhs/rhs id
   popovers are shallow without it).
3. **Exceptions & Client Questions + Coverage Board** — including the
   cross-tab deep link into p3's flag-filtered Pattern Board.
4. **`client/audit/` findings generator + CLI + Refresh wiring** — after the
   screens, because every finding kind above must render somewhere in the
   UI first (the feed is the screens' exception list, serialized).
5. **Bug Board refs generalization** (pattern → pattern|tie|exception).

Ship-check each step against chua-a-2026-02 *and* mike-a-2024.

## Open questions

1. **Should rejected-tie instance diffs count toward any headline number?**
   This spec says no (they're pairing errors) but renders the footnote. If
   a rejected tie is later judged "right pairing, broken books," someone
   has to be able to promote it — is that a bug-ticket workflow (v1 answer)
   or a first-class "re-judge tie" action (write path, deferred)?
2. **`low_reconcilable_share` threshold** — 50% is a guess; chua's 15.8%
   would fire at any plausible value, but where should "normal" sit once
   real cases accumulate?
3. **Journey card for archived `6_runs/` sessions** — worth rendering
   stale-run history for a transaction that appeared in a *previous* run's
   exceptions, or strictly current-run only? (v1: current-run only.)
