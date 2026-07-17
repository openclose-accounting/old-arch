# Recon Agent Harness — Design Notes

Status: draft, for revision. Revised 2026-07-17 after a full simulated run against `chua-a-2026-02` (§7) — the run confirmed the core design bet, reproduced all four §8 worked examples, and surfaced eight concrete vulnerabilities in the harness as previously specced (§9). All vulnerabilities are agreed but **unfixed**; §9 carries the specific variables, options, and risks for each mitigation so they can be firmed into the build.

Scope: reconciliation only. Categorization agent, journal entry builder, and posting/integration are explicitly deferred — see "Out of scope" at the bottom.

## 1. Motivation

Current pipeline is P1 (extract) → P2 (reformat) → P3 (categorize) → P4 (reconcile), in that order. Two problems drove this redesign:

- **Categorization burden**: asking a human (or an LLM guessing alone) to assign a GL category to every transaction, before anything is cross-checked, is heavy and error-prone.
- **Parent/child double counting**: a sheet can contain e.g. 100 line-item transactions that roll up into 1 total row. Categorizing both the total and its children into the same measure double-counts. Today this is only caught by label heuristics inside P3 (`_is_total()`), and the real arithmetic parent/child graph is built in P4 — after categorization already ran, too late to prevent the mistake.

Key insight from working through a real case (`chua-a-2026-02`, a restaurant on a POS system with Sales Summary, Sales Payment Analysis, Cash In Hand Report, and Credit Card Reconciliation sheets): **most categorization is a byproduct of reconciliation, not a prerequisite for it.** If you know a sheet's CASH tender ties to the cash book, and a sheet's card tender ties to the bank settlement, the GL category falls out of *which* tie matched — you don't need to categorize first to know what to reconcile.

The §7 simulation validated this quantitatively: every tender column in the case ended up classified by which tie it participated in, and only ~RM 3,787 across two days (out of RM 63,932.15 monthly sales) needed a human.

Exception: source-only lines with no counterpart to reconcile against (e.g. a Sales Summary's own Net Sales / Discount / Service Charge / Tax split) still need direct labeling. That's out of scope for this doc — see bottom.

## 2. What stays from the current pipeline

- **P1 (extraction)** — unchanged.
- **P2 (case_prep)** — kept. Its outputs remain the substrate for recon:
  - `case_all_transactions.json` — flat transaction records with source coordinates and dims
  - `case_shape.json` — human-recognizable spreadsheet shape
  - `formula_edges.json` — intra-sheet parent/child links from actual spreadsheet formulas
  - **Known gap, now confirmed empirically**: `formula_edges.json` is a no-op because P1 doesn't emit formula text from source cells. Verified against the case: `cases/chua-a-2026-02/p2a2/5_formula_edges.json` contains `edges: []`, `stats.cells_with_formulas: 0` — while the actual workbooks are full of load-bearing formulas (`SUMMARY !J16 = 'MBB MERCHANT STATEMENT'!C703`, the `=ROUND(F668*0.005,2)` fee columns, SINOPAY's `R = C+F+I+L+O` wallet-total column, Cash In Hand's `H8: =E8` banked-mirror column). Every formula chain the §7 simulation needed had to come from raw `openpyxl` access. This moves the raw-cell/formula tool to build-order step 1 (§5).
- **P3 (categorization)** — mostly removed from the critical path for this phase. Its registry/measure vocabulary may still be useful later as a target taxonomy once we scope the categorization-derivation work.
- **P4 (reconciliation)** — its verifier logic is the seed for the new Verifier component. Code-level inventory of what's reusable vs. what must change:
  - **Keep as-is** (`recon/ties.py`):
    - The per-key instance loop in `_execute()` (ties.py:60) — walks every aligned dim key, produces a `TieInstanceResult` per day with `match / within_tolerance / mismatch / one_sided` status, and accounts for unclaimed RHS keys (ties.py:112) so nothing vanishes silently.
    - `_apply_tolerance()` (ties.py:214) — the policy-kind dispatch (`exact` with `abs_tolerance` default 0.01, `cash_rounding` with `unit=0.05 × txn_count`, `lag_window` / `lag_and_fee` with `max_fee_rate` default 0.035). Needs extension, not replacement — see §9 V6.
    - `_best_offset_key()` (ties.py:189) — the ±`max_offset_days` (default 3) lag search over the `period` dim.
    - The scoring constants `_MIN_CHECKED = 3` / `_CONFIRM_SCORE = 0.8` (ties.py:16-17) as starting points, though composite sides need a higher bar (§9 V1).
  - **Must change**:
    - `_resolve_side()` (ties.py:142) keys sides on `f["source_file_name"] == side["source_file_name"] and f.get("measure") in side["measures"]` (ties.py:145-146) — i.e. a side is *a set of pre-assigned P3 measures*. The whole point of the redesign is that measures don't exist yet at recon time. New side spec in §4.4.
    - `confirm_ties()`'s one-shot `replan_fn` retry (ties.py:20-57, "re-planned once, rejected again") is replaced by the agent-driven inner loop (§4.5). `_execute()` survives as the pure verifier core; the retry choreography moves out.
    - `recon/catalogue.py`'s closed tie-type world (`Catalogue`, loaded from `input/tie_catalogue/<version>.json`, "never generated, never agent-writable") and `recon/planner.py`'s prefix matching (`_heuristic_plan` at planner.py:337, `_match_prefixes` at planner.py:445) stop being the *only* source of proposals. The catalogue survives as prior knowledge in the Matching Agent's prompt (it already renders itself via `Catalogue.as_prompt_text()`, catalogue.py:52) and as the registry of named tolerance policies. `validate_tie_instances()` (planner.py:475) survives as the schema gate on agent proposals.

## 3. Design principle

The closer a component gets to being "true" (confirmed, actionable), the less LLM judgment it should carry and the more deterministic/auditable it should be. The agent proposes; nothing is confirmed without a code path that checks arithmetic, not vibes.

Corollary added after the simulation: **auto-resolution is for matching, not for silence.** The inner loop routing around a client-file defect (a `#REF!`, a mislabelled year) must still emit a finding — see §9 V5.

## 4. Harness shape: a loop, not a pipeline

Earlier drafts of this had matching happen once, get verified once, get reviewed by a human once — a fixed pipeline. That's the wrong shape: it means human feedback only helps *future* cases (via memory), not the case currently being worked. The corrected design uses one shared, mutable state object that the agent, the verifier, and the human all read and write together, across as many iterations as needed.

### 4.1 Recon Session (shared state)

- `pool` — patterns not yet disposed of
- `confirmed` — ties the human has accepted
- `rejected` — ties the human declined, with reason (so the agent doesn't repeat the mistake)
- `hints` — standing steering instructions from the human (e.g. "this client's card settlement lags one day, match with +1 day offset"; "ignore the Sales Payment Analysis sheet, it duplicates Sales Summary"). **Now structured records, not free text — schema and validation rules in §9 V3.**
- `findings` — client-file defects noticed en route (broken formulas, label typos, suspect formulas) with severities; separate channel from ties. Added per §9 V5.
- `working_hypotheses` — agent-scoped inferences with support counters (§4.5.1); distinct from `hints` (human-authored) and never auto-promoted to hints.
- `audit_log` — every proposal, verification result, and human action, in order. Append-only — see §9 V8.

Every entry in `pool` carries a `proposal_revision` integer; human verbs carry the revision they saw (§9 V8).

### 4.2 Sheet Profiles (new artifact on top of P2)

Compact per-pattern semantic summary — sheet name, column headers, row labels, date range, value magnitude stats, sample rows. The agent reasons over these, not raw cell dumps. Keeps proposals cheap and grounded in what's actually structurally present.

Simulation lesson: profiles must record **cell datatype anomalies**, not just headers — the chua case has dates stored as text strings (`Sun Feb 01 2026 08:00:00 GMT+0800 (Malaysia Time)` in Cash In Hand column A; `1/2/2026` text in Sales Payment Analysis column B), numbers stored as text (`'1,478.60'` across Sales Summary row 38, `'691'` in C37), and display-format-vs-value traps (MBB `A703` holds the real date value 2026-03-01 but *displays* "1-Mar-26" via its `d-mmm-yy` number format). A profile that only says "column A: dates" hides all of this from the proposer.

**Decision (2026-07-17): data is NOT normalized upstream.** P2 keeps storing what the file actually contains; the profile carries an anomaly note per affected column/cell, and normalization happens transiently inside `verify_tie`'s resolver (§9 V6). Rationale: normalizing in P2 would bake parse guesses into the database (a `1/2/2026` mis-read as Jan 2 corrupts every downstream tie while looking clean), and it can't fix the meaning-level traps anyway (`A703`'s date is already a valid date — the problem is a March-dated row holding February's total, which stays with the agent's `LABEL_MISMATCH` loop regardless).

Anomaly note shape, per column (or single cell) where storage ≠ presentation:

```
{
  "target": {"column": "A"} | {"cell": "A703"},
  "stored_as": "text | number | date",
  "presents_as": "date | currency | ...",
  "parse_rule": "d/m/y" | "strip-commas" | "tz-suffixed datetime" | null,
  "parse_confidence": "unambiguous | inferred | ambiguous",
  "evidence": "rows with day>12 (e.g. 28/2/2026) prove d/m ordering"
}
```

`parse_confidence` semantics: `unambiguous` — every row proves the rule; `inferred` — rule chosen from context, no counterexample; `ambiguous` — no disambiguating row exists (e.g. a date column where every day value is ≤ 12) → the profile-builder emits a `warning` finding (§9 V5) and `verify_tie` refuses date-keyed alignment on that column until a human or a corroborating tie settles the rule. The agent reads these notes and adapts the proposal (position-based alignment instead of date-keyed, etc.) — this is exactly what happened in §7 TIE-1, where Cash In Hand's text dates forced positional alignment.

### 4.2b Coverage plan (propose → agree → start)

Decision 2026-07-17. Before any matching runs, the agent drafts a **high-level coverage plan** from the Sheet Profiles and the human agrees to it. This is the only blocking gate in the session — everything after it streams.

- **Altitude: tie families, not tie instances.** Plan entries are of the form "source pattern → expected counterpart kind", e.g. for `chua-a-2026-02`: SS CASH → cash book (CIH present ✓); SS card tenders (AMEX/VISA/MASTER/MYDEBIT) → acquirer statement (CCR MBB present ✓); SS TNG → wallet statement (SINOPAY present ✓); SS ONLINETRANSFER (column AC) → **bank statement — not among the four uploads, flagged `missing_document` at plan time**. The plan is where "we can't reconcile this because the document isn't here" gets said *before* work starts, instead of surfacing as a mysterious late failure. It's also the cheap first question for gaps like §7's Feb 5/11 escalations — "is there another terminal / delivery-platform statement not uploaded yet?" is a plan-level question, and a missing document is the most likely explanation for both days.
- **One approval, up front, then no re-gating.** The human confirms/edits the plan once (add an expectation, waive one — a waived entry is a `suppressive` hint and gets §9 V3's audit treatment). After that, matching starts and **deviations proceed without re-approval**: agent-initiated ties outside the plan (like §7's TIE-7 decoding the SUMMARY hardcodes) and mid-flight hypotheses (the Alipay lag) just run, get logged to `audit_log`, and appear on the map as unplanned-but-done. The human reacts through the normal outer-loop verbs if they care. Rationale: the valuable discoveries in the simulation were exactly the ones not plannable up front — re-gating them would reintroduce the pipeline shape §4 exists to kill.
- **Entry statuses**: `planned → tied | waived | missing_document | open_exception`. Every entry must land in a terminal status for the session to be "done" (see §4.7).
- **Naming**: this is the *coverage plan*, deliberately not "planner" — `recon/planner.py` already exists and means catalogue-driven tie-instance generation (planner.py:337). Different altitude, different name, or code and doc will fight.

### 4.3 Matching Agent (proposer)

Tool-calling LLM agent. Given Sheet Profiles + current Recon Session state, proposes candidate ties:

```
{
  pattern_a, pattern_b,
  relationship_type,     // e.g. revenue-tender<->cash, tender<->card-clearing, card-clearing<->bank-settlement
  dim_alignment,          // e.g. match by date, +1 day offset
  confidence,
  rationale
}
```

Sees the whole case at once (all uploaded documents), not just document pairs — cross-document ties are the point.

**Trust boundary (added per §9 V3): spreadsheet content is data, never instructions.** Client workbooks flow straight into this agent's context; a cell containing instruction-like text must have no steering effect. Hints enter only through the human action API.

### 4.4 `verify_tie` (deterministic tool, generalized from existing code)

Generalizes `recon/ties.py` / `recon/planner.py`: given a candidate tie, sums both sides by the proposed dim alignment, compares within tolerance. No LLM.

Code-level shape of the change. Today a side is:

```python
# ties.py:142 _resolve_side — requires P3 to have run
side = {"source_file_name": ..., "measures": [...], "agg": ..., "period_shift_days": ...}
```

New side spec — semantic anchor + selector, no measure dependency:

```python
side = {
  "anchor": {                      # survives re-uploads; see §9 V4
    "file_sha256": ...,            # exact content this tie was verified against
    "sheet_name": ...,             # plus normalized form ('SUMMARY ' has a trailing space in the real file)
    "header_lineage": [...],       # e.g. ["row 7", "T7 = 'CASH'"] or two-tier ["row 8: 'AMEX-American Express'", "row 9: 'Local Tender'"]
    "date_axis": {"column": "B", "value_kind": "date|text_date|text_datetime"}
  },
  "selector": {                    # one of:
    "columns": ["T"], "rows": {"date_range": ["2026-02-01", "2026-02-28"]}
    # or "cells": ["C17"] for point ties
  },
  "transform": {"agg": "none|sum_over_period", "period_shift_days": 0,
                 "combine": ["AL", "Z"]}   # composite sides — gated by §9 V1
}
```

`_execute()`'s instance loop, one-sided accounting, `_best_offset_key` lag search, and `_apply_tolerance` all survive unchanged behind the new resolver. The resolver gains a **normalization pass** (text-number parsing, float-dust rounding to 2dp currency) — §9 V6.

Critically, on failure it does not just return `NO_MATCH` — it returns one of the diagnoses in 4.5.2, because "no match" collapses several very different problems into one useless signal. And on *success* it returns the evidence quality: match fraction at the finest grain checked, non-zero instance count, and how many candidate bundles were tried before this one (§9 V1).

### 4.5 Inner loop — agent self-correction

The agent calls `verify_tie` on its own proposals before surfacing anything to a human. This needs to be a real diagnostic loop, not a retry-with-different-parameters loop — see the worked examples in §8 and the full trace in §7, where solving reconciliations required dropping to raw formulas, cross-checking stray numbers against the rest of the case, noticing that rows' own labels didn't match their content, and forming a cross-sheet settlement-lag hypothesis. None of that is "try a different dim_alignment." A design that only lets the agent retry alignment/grouping will escalate everything solvable to the human, defeating the point of the loop.

The loop is **budgeted** — per-candidate and per-session tool-call ceilings, with `BUDGET_EXHAUSTED` as an explicit escalation class distinct from `TAXONOMY_GAP` (§9 V7).

#### 4.5.1 Diagnostic toolkit the agent needs

- **Raw cell/formula access.** Sheet Profiles (4.2) are enough to *propose* a tie, but not enough to *diagnose* a failed one. The agent needs a tool to drop from the profile down to the underlying raw cells — actual addresses, formulas, number formats, and cross-tab references — and to recursively resolve formula chains across tabs (e.g. follow `='MBB MERCHANT STATEMENT'!C703` to the actual value and its own formula `=SUM(C675:C702)`). Simulation note: even the *cleanest* tie in the case (TIE-1, cash) needed this tool, because Cash In Hand's date column is text, not dates — the "clean" path and the diagnostic path share the same floor.
- **Reverse lookup: "does this number match anything else in the case?"** Different from `verify_tie`, which checks two *proposed* sides against each other. This takes one stray value and searches every other pattern/total in the case for an exact or near-exact match. This is the move that resolves label/date mismatches — a row stamped with one period can be discovered to actually contain another period's numbers by matching its content, not trusting its label. **Must be scoped and corroborated** — an unscoped exact-match search over a workbook carrying two years of history produces stale-year collisions (observed: searching for 253.00 hit both `MBB MERCHANT STATEMENT!L262`, a 2024 row, and `SINOPAY!C679`, the true Feb 2026 hit). Scoping variables in §9 V2.
- **Working-hypothesis memory, scoped to one investigation.** Once the agent establishes something like "this bank statement labels rows by posting month, lagging the actual sales month" or "POS-recorded TNG settles partly in SINOPAY's ALIPAY column one day later," that inference should be reused automatically against the rest of the pool, not rediscovered from scratch each time. Hypotheses carry an explicit support counter (`n_of_m` days explained) and are demoted on any new contradiction; testing active hypotheses is the *mandatory first step* of any new diagnosis (cheap, deterministic) before fresh exploration spends budget (§9 V7).
- **Falsification discipline.** The agent must actively try to disprove its own match, not confirm it. A candidate only counts as matched if it's exact or within an explicit, justified tolerance — near-misses get reported as a `TAXONOMY_GAP` with the actual gap amount, never rounded up into a false positive. A confidently wrong match is worse than an honest escalation, because it produces a wrong journal entry downstream instead of a question.

#### 4.5.2 Diagnosis taxonomy (what `verify_tie` failure actually means)

- **`STRUCTURAL_MISPARSE`** — signal: result is mostly null/text where numbers were expected. Response: re-parse with a different header/row offset using the raw-cell tool; this never needs to reach a human *as a blocker* — but it does emit an `info` finding (§9 V5).
- **`LABEL_MISMATCH`** — signal: content lines up with a *different* period/entity than its stated label. Response: run the reverse-lookup tool against neighboring rows/periods instead of trusting the label. Auto-resolution requires corroboration beyond a single exact hit (§9 V2); emits a finding so mislabelled client files still get reported.
- **`TAXONOMY_GAP`** — signal: cells are read correctly, labels are trustworthy, but no combination of known categories reconciles after reasonable attempts. This is the one genuinely irreducible case — escalate to the human, but with a scoped question ("what does DCARD map to?"), not a vague "these don't match." Day-level localization first: a monthly-total gap must be decomposed to its divergent days before escalating (§7 TIE-4 shrank a vague monthly +1,684.40 into six specific days, then three, then two).
- **`GENUINE_VARIANCE`** — signal: everything above checks out, the gap is small and consistent with a plausible, explainable cause (fee %, known lag). Response: accept with the explanation attached, surface for a lightweight human confirm rather than treating it as unresolved. "Explained" means attributed to a specific named cause/cell where possible, not merely under an epsilon (§9 V6).
- **`BUDGET_EXHAUSTED`** — added per §9 V7: the diagnostic budget ran out with partial findings. Escalates *with* the partial trace. Never silently reclassified as `TAXONOMY_GAP` — the human response differs ("give it more budget / a hint" vs. "answer a domain question").

### 4.6 Outer loop — human feedback, streamed and continuous

Only what survives the inner loop reaches the human: `TAXONOMY_GAP` items as scoped questions, and `GENUINE_VARIANCE` items as lightweight confirms. `STRUCTURAL_MISPARSE` and `LABEL_MISMATCH` should already be resolved by 4.5.1's toolkit before anything streams out — if either of those is regularly reaching the human in practice, that's a signal the inner loop's toolkit is under-equipped, not that the case is unusually hard. Candidates stream to the human as they're ready, not batched at the end. For each, or unprompted at any time, the human can:

- **confirm** → moves to `confirmed` (carries `expected_revision`; stale confirms are rejected and re-presented — §9 V8)
- **reject** (+ optional reason) → moves to `rejected`
- **redirect** — "match this against the merchant statement instead" → new proposal target for the agent
- **hint** — a standing instruction, not tied to one candidate → appended to `hints` as a structured record (§9 V3), applies going forward

After any human action, the agent is re-invoked on the still-open part of `pool`, with updated `rejected`/`hints` in context. No fixed number of passes — it keeps narrowing until the human is satisfied or stops.

Interaction surface (decided 2026-07-17): these verbs are captured through a **chat rail beside the dashboard** (the Cursor model — agent edits the workspace, human steers by talking; see notes-design.md §2/§6.9). Chat compiles to the same four verbs through the same validation; it is a frontend to the loop, not a change to it. Only one-click confirm survives as a button.

### 4.7 Termination

"Done" is defined against the coverage plan (§4.2b), not the pool: the session is complete when **every plan entry has a terminal status** — `tied`, `waived`, `missing_document`, or `open_exception` — which is the checklist view an accountant actually thinks in. The human can still stop at any point; whatever remains in `pool` becomes a reportable open exception, not a failure state — same as today's P4 exception concept. Budget-exhausted items terminate the same way, labelled distinctly.

### 4.8 Output

`confirmed` ties + `findings` + full `audit_log`. This becomes the substrate for categorization-derivation / JE-building / posting work later (all deferred, not designed here).

### 4.9 Cross-case memory (later, optional)

Confirmed/rejected ties and hints, keyed by a client's structural fingerprint (sheet-name pattern + headers), bias the agent's proposals on the next period's upload for the same client — this is where "it learns your preference over time" actually lives. Inherited hints re-validate on a schedule and on fingerprint change (§9 V3); confirmed ties re-anchor semantically, never by raw coordinates (§9 V4).

## 5. Build order

Revised after the simulation — the raw-cell/formula tool moved from buried-in-step-3 to step 1, because (a) `5_formula_edges.json` is confirmed empty so nothing downstream can lean on P2 for formulas, and (b) even the cleanest tie in the case needed raw-cell access to get past text-typed dates.

1. **`verify_tie` as a standalone tool + raw cell/formula access tool** — generalize `ties.py` to take the §4.4 anchor/selector side spec instead of catalogue-defined measure pairs (`_resolve_side` at ties.py:142 is the seam; `_execute`, `_apply_tolerance`, `_best_offset_key` are kept). The raw-cell tool ships in the same step because `verify_tie`'s resolver needs it anyway (text-number normalization, formula-aware reads); building them together avoids a second resolver later. Lowest risk, reuses proven code, unblocks everything else.
2. **Sheet Profiles** — needed before the agent can propose anything grounded. Must capture datatype anomalies (§4.2), not just headers.
3. **Agent inner loop, tested standalone** — includes the coverage-plan draft (§4.2b) as the loop's first output, auto-approved at this stage since there's no human yet (expected fixture for chua: 4 planned families + 1 `missing_document` flag on ONLINETRANSFER). Run propose→verify→self-correct against `chua-a-2026-02` and check output against §7, which now serves as the acceptance fixture: TIE-1 through TIE-6 outcomes, the two genuine escalations (Feb 5 / Feb 11), and the four findings are all known-correct targets. Includes reverse lookup (scoped per §9 V2), hypothesis memory, and budgets (§9 V7). No human loop yet at this stage.
4. **Human action API** — four verbs (`confirm`, `reject`, `redirect`, `hint`) that mutate Recon Session state and re-trigger the agent on the affected slice of `pool`, plus the one-time coverage-plan approval (§4.2b) as the session's opening interaction — plan edits ride the `hint` verb (a waived entry is a suppressive hint), so it's a screen, not a fifth verb. Optimistic revision check from day one (§9 V8) — retrofitting locking after the UI exists is much harder. Simple polling for new candidates is enough before building live streaming.
5. **Audit log view + findings channel** — mostly a read-only rendering of `audit_log` and `findings`; useful for debugging the agent and as the accountant's paper trail.

## 6. Out of scope (deferred, not designed in this doc)

- **Categorization-derivation agent** — deriving GL category from confirmed tie `relationship_type`, plus a lightweight labeler for source-only lines with no counterpart (Sales Summary's Net Sales / Discount / Service Charge / Tax).
- **Journal Entry Builder** — deterministic, template-driven, chart-of-accounts-mapped, hard debits=credits check.
- **Posting/integration layer** — pushing JEs to Xero/QuickBooks/AutoCount, always human-gated, idempotent.

## 7. Simulation record — full run against `chua-a-2026-02` (2026-07-17)

A hand-executed simulation of the harness: Sheet Profiles built per §4.2, ties proposed per §4.3, `verify_tie` executed deterministically in Python (openpyxl, both `data_only=True` values and raw formulas), inner loop run per §4.5 until only genuine escalations remained. Every figure below was checked by scripted assertion against the actual files (34/34 passed). Source workbooks, all under `input/`:

- `chua-a-Sales-Summary-Feb'26.xlsx` (below: **SS**)
- `chua-a-Sales-Payment-Analysis-Feb'26.xlsx` (**SPA**)
- `chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx` (**CIH**)
- `chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx` (**CCR**)

### 7.1 Sheet Profiles (step 0)

**SS → tab `Sheet1`.** A1 = "Bill Summary Listing", A8 = "Outlet: PAVILION-Harriston Chocolatier Cafe". Header row 7; daily rows 9–36 cover Feb 1–28 (dates in column B). Tender columns spread across P7:AN7; the ones carrying money: AMEX=R, CASH=T, CV50=V, MASTER=Z, MYDEBIT=AA, ONLINETRANSFER=AC, TNG=AH, VISA=AL. Row 37 = "Subtotal", row 38 = "Grand Total". Parser traps: row 37 mixes types — C37 is the text string `'691'` while O37 is the number 63,932.15; row 38 is almost entirely *formatted text* (`'1,478.60'`, `'62,087.00'`). Stray cell M40 holds `=G37+K37` = 63,932.19.

**SPA → tab `Sheet1`.** Rows 1–5 are banner junk: A4 = `Printed On: 30/3/2026 2:08 PM`, A5 = the filter-description string. Real structure is a two-tier header: tender names in row 8 (C8 = `AMEX-American Express` … Q8 = `CV50-RM50 Cash Voucher`), alternating `Trans. Count` / `Local Tender` subheaders in row 9. Daily rows 10–37 with dates in column B *as text* (`1/2/2026` … `28/2/2026`); totals row 38.

**CIH → tab `CASH COLLECTION`.** C3 = `FEBRAUARY'26` (typo is in the file). Header E6 = `CASHIER (RM)`. Daily rows 8–35 = Feb 1–28; column A holds dates as text strings like `Sun Feb 01 2026 08:00:00 GMT+0800 (Malaysia Time)` — not date values. Column H mirrors E via formula (H8: `=E8`) — every day's cash recorded as banked in full. L40 contains a broken formula `=#REF!`.

**CCR → five tabs.** `SUMMARY ` (note the trailing space in the tab name) holds small per-month blocks. `MBB MERCHANT STATEMENT` starts April 2024 (row 3) and runs ~1,000 rows; headers row 1: C1 = `AMEX (AX)`, F1 = `DEBIT CARD (DR)`, L1 = `CREDIT CARD (CR)`; the February 2026 block is rows 675–702 with a totals row 703; fee columns are live formulas, e.g. G668 `=ROUND(F668*0.005,2)` — a 0.5% debit-card fee. `SINOPAY MERCHANT STATEMENT`: C1 = `ALIPAY - WALLET`, F1 = `TnG-Wallet (EDC)`, O1 = `GrabPay-eWallet (EDC)`, R1 = `Alipay+ - Wallet (EDC)` — but column R is actually the all-wallet daily total (formula `=C+F+I+L+O`); Feb 2026 is also rows 675–702, totals rows 704–705. `CBSB - CIH` and `CR` are older working tabs (CR's populated block is Jan 2026).

### 7.2 The loop, proposal by proposal

**TIE-1 — SS CASH ↔ CIH CASHIER (RM), aligned by date.** `verify_tie` summed SS column T rows 9–36 = **8,637.45** and CIH column E rows 8–35 = **8,637.45**, then compared all 28 day pairs: **28/28 exact**. Spot checks: Feb 1 → SS `T9` = 280.20 vs CIH `E8` = 280.20; Feb 2 → `T10` = 151.40 vs `E9` = 151.40. → `MATCHED`, streamed as a one-click confirm. Caveat: even this clean tie needed the raw-cell tool, because CIH's date column is text — alignment fell back to position/parse. A mini `STRUCTURAL_MISPARSE` that never reached the human.

**TIE-2 — SS ↔ SPA (same-POS cross-check).** First verify with a naive "header = first row" parse returns nulls (the rows 1–5 banner). Diagnosis: `STRUCTURAL_MISPARSE` — the §8 worked example #2, reproduced. Re-parse from the two-tier header rows 8–9, re-verify: 28 days × 9 columns (8 tenders + daily total) tie exactly. E.g. Feb 2 CASH: SPA `F11` = 151.40 = SS `T10`; monthly AMEX: SPA `D38` = 1,478.60 with `C38` = 20 transactions = SS `R37` = 1,478.60. → `MATCHED` after self-correction; never surfaced as a blocker.

**TIE-3 — SS AMEX ↔ MBB AMEX column.** SS column R rows 9–36 vs MBB column C rows 675–702: **28/28 exact**, and the statement's own total `MBB MERCHANT STATEMENT!C703` = 1,478.60 (formula `=SUM(C675:C702)`) equals `R37`. The label problem (§8 example #3): `A703` holds the real date value **2026-03-01**, displayed as "1-Mar-26" by its `d-mmm-yy` format — a March-labelled row whose content is the February total, because the bank stamps the month-total row with the next posting day. Reverse lookup on 1,478.60 lands on SS `R37` and SPA `D38`: content wins over label. → `LABEL_MISMATCH`, auto-resolved; inference "MBB totals row is dated by posting day, one slot after the block" stored in working-hypothesis memory. **Bonus finding not in §8**: on `SUMMARY `, the February block is anchored at `A17` = 2025-02-01 displayed as "Feb-25" (`mmm-yy` format) — a year typo. The block's own formula proves it's Feb-2026: `J16` (beside `H16` = 2026-02-01) is `='MBB MERCHANT STATEMENT'!C703` = 1,478.60. Same class, `LABEL_MISMATCH`, resolved by content; emitted as a cosmetic finding.

**TIE-4 — SS VISA+MASTER ↔ MBB CREDIT CARD (CR) column L.** Monthly: `AL37` + `Z37` = 17,703.10 + 10,290.70 = **27,993.80** vs `L703` = **29,678.20** — gap **+1,684.40**, the §8 worked example #4 (the `SUMMARY ` tab pulls this via `J18` `='MBB MERCHANT STATEMENT'!L703`). Day-level run localizes it: **22 of 28 days tie exactly** (Feb 1: `AL9`+`Z9` = 828.70+677.20 = 1,505.90 = `L675`; Feb 2: 566.40 = `L676`; Feb 3: 817.15 = `L677`). Divergent days:

| Day | SS VISA+MASTER | MBB col L | statement excess |
|---|---|---|---|
| Feb 5 | 1,838.45 | `L679` = 2,359.45 | +521.00 |
| Feb 6 | 1,217.90 | `L680` = 1,336.70 | +118.80 |
| Feb 7 | 715.70 | `L681` = 788.30 | +72.60 |
| Feb 11 | 901.70 | `L685` = 1,848.70 | +947.00 |
| Feb 16 | 710.20 | `L690` = 734.20 | +24.00 |
| Feb 18 | 1,613.50 | `L692` = 1,614.50 | +1.00 |

**TIE-5 — SS MYDEBIT ↔ MBB debit columns F+I.** Monthly gap **+322.60** (`AA37` = 5,895.25 vs `F703`+`I703` = 2,899.60+3,318.25 = 6,217.85). Divergent days: Feb 5 (+253.00), Feb 6 (−118.80), Feb 7 (−72.60), Feb 11 (+275.00), Feb 14 (+10.00), Feb 16 (−24.00). **Diagnostic breakthrough**: Feb 6, 7, and 16 are equal-and-opposite with TIE-4's excesses (±118.80, ±72.60, ±24.00) — on those days a card the POS recorded as MYDEBIT settled in MBB's credit column (or vice versa). Netting the card family resolves three of TIE-4's six days with zero human involvement — a cross-tie diagnosis neither tie could see alone.

**TIE-6 — SS TNG ↔ SINOPAY TnG-Wallet (EDC) column F.** Naive same-day match fails on 13 of 28 days. Reverse lookup on the largest gap (Feb 19: `AH27` = 1,295.00 vs SINOPAY `F693` = 121.00, missing 1,174.00) finds exactly one live hit in the case: `SINOPAY MERCHANT STATEMENT!C694` = 1,174.00 — the ALIPAY column, on **Feb 20**. Hypothesis stored: sales rung as TNG on the POS but paid by an Alipay-family wallet settle in SINOPAY's ALIPAY column one day later. Generalized test — `SS.TNG(d) = SINO.TnG(d) + SINO.Alipay(d+1) + SINO.GrabPay(d)` — explains **26 of 28 days exactly** (Feb 2's 19.80 gap = `C677` on Feb 3; Feb 4's 253.00 = `C679` on Feb 5; Feb 13 needs GrabPay `O687` = 125.00 plus Alipay `C688` = 40.00). This is §4.5.1's working-hypothesis memory doing real work: one discovery, applied mechanically to the rest of the pool. Survivors: Feb 5 (+962.00 statement excess) and Feb 11 (+829.00).

**TIE-7 (agent-initiated) — decoding `SUMMARY `'s hardcoded numbers.** The Feb block holds four hardcoded values with no formulas. Reverse lookup resolves every one to month-end in-transit settlements (sales taken in Feb, not yet banked by month close):

- `C17` = 477.13 (label `B17` = AMEX) = MBB `E700+E701+E702` (net AMEX, Feb 26–28 — AMEX settles slowest)
- `C18` = 134.32 (DCARD) = MBB `H701+K701+H702+K702` (net debit, Feb 27–28)
- `C19` = 1,078.25 (`B19` is **blank** — missing CCARD label) = MBB `N701+N702`
- `C20` = 194.24 (TNG) = SINOPAY `H701+H702`

Their sum `D21` = 1,883.94. But `E22` `=D5-D21` = **−363.15** compares this against `D5` = 1,520.79 — the sum of the *December 2025* block (`A2` = 2025-12-01, cells C2:C4). Comparing December's in-transit against February's has no accounting meaning constructible from the file; `E13` `=D5-D12` does the same to the January block — likely a copy-paste bug in the client's own workbook. → surfaced as a scoped human question, not silently "fixed".

### 7.3 Final session state

**confirmed (pending one-click confirms):** TIE-1 (cash, 28/28 exact); TIE-2 (SPA cross-check, exact); TIE-3 (AMEX, 28/28 exact incl. the Mar-labelled `C703`); TIE-4/5 card family for 25 of 28 days after swap-netting; TIE-6 TNG for 26 of 28 days under the Alipay-lag hypothesis.

**GENUINE_VARIANCE (lightweight confirms):** Feb 18 credit +1.00 (`L692` = 1,614.50 vs 1,613.50); Feb 14 debit +10.00; SS's stray `M40` `=G37+K37` = 63,932.19 vs `O37` = 63,932.15 — the 0.04 is exactly the `N37` adjustment column (−0.04), i.e. attributed, not epsilon-waved.

**TAXONOMY_GAP (the only real escalations):** two days where the merchant statements settled more than the POS recorded under *any* tender combination:

- **Feb 5: +1,736.00** — credit +521.00 (`L679`), debit +253.00 (`F679`/`I679`), wallets +962.00 (SINOPAY `F679` side)
- **Feb 11: +2,051.00** — credit +947.00 (`L685`), debit +275.00 (`F685`/`I685` = 495.90), wallets +829.00 (SINOPAY `F685` side)

Scoped question for the accountant: "On Feb 5 and Feb 11, terminal settlements exceed all POS tenders by RM 1,736.00 and RM 2,051.00. Were there card/wallet takings not rung through this POS (event deposits, another outlet's terminal, delivery platform)?" Also escalated: the meaning of `SUMMARY !E22`'s Dec-vs-Feb comparison.

**findings (client-file defects, reported not swallowed):** `B19` missing CCARD label; `A17` "Feb-25" year typo; CIH `L40` `=#REF!`; the `E22`/`E13` cross-month formula suspicion.

### 7.4 Scorecard vs. the design

All four §8 worked examples reproduced exactly. The simulation went further on #4: day-level verification + cross-tie netting + the Alipay-lag hypothesis shrank the `TAXONOMY_GAP` from a vague monthly +1,684.40 to two specific days with exact per-instrument amounts, and surfaced TNG/Alipay settlement behavior that a monthly-grain escalation would have dumped on the human. The core bet — categorization as a byproduct of reconciliation — held: every tender column ended up classified by which tie it joined, and only ~RM 3,787 across two days out of RM 63,932.15 needed a human.

## 8. Worked examples (from `chua-a-2026-02`, grounds sections 4.5.1/4.5.2)

Four real proposals from the original dry-run against this case, showing why the diagnosis taxonomy matters. (The full simulation in §7 reproduced all four and extended #4.)

1. **Sales Summary `CASH` ↔ Cash In Hand `CASHIER (RM)`, matched by date.** Verifies exactly, every day (Feb 1: 280.20 = 280.20; Feb 2: 151.40 = 151.40). Clean `MATCHED`, no diagnostic work needed — the baseline case.
2. **Sales Summary ↔ Sales Payment Analysis, same-source cross-check.** First attempt fails because the file's real data doesn't start at row 1 — the first rows are `Printed On: 30/3/2026 2:08 PM` and a `Filters: (...)` description, not dates. This is pure `STRUCTURAL_MISPARSE`: once parsed from the correct row, Feb 2's CASH figure (151.40) matches Sales Summary exactly. Never should have reached a human.
3. **Credit Card Reconciliation, `SUMMARY ` tab, row 703 in `MBB MERCHANT STATEMENT`** (referenced by formula from the sheet's Feb block). Column A labels this row "Mar-26" — but `C703 = 1,478.60` is an exact match to Sales Payment Analysis's whole-month AMEX total for **February** (1,478.60, 20 transactions). The bank statement labels rows by posting/processing month, not sales month. Found via the reverse-lookup tool (4.5.1), classified `LABEL_MISMATCH` — resolved without a human, by trusting the content match over the stated label (with the corroboration caveats of §9 V2).
4. **Same row, column `L703 = 29,678.20`**, referenced by the sheet's own `J18` formula. No combination of Sales Summary's per-network February totals reproduces this exactly — Visa+Master (27,993.80) is close but not equal. Originally classified as a monthly `TAXONOMY_GAP`; §7's TIE-4/5/6 shows what the finished inner loop should do with it — decompose to day grain, net the card family's recording swaps, apply the wallet-lag hypothesis, and escalate only the two genuinely unexplainable days (Feb 5, Feb 11) with exact amounts.

Net: of four proposals, only #4 warranted human attention under the diagnosis taxonomy — and with the §7 toolkit, even #4 escalates far narrower than "these don't match."

## 9. Vulnerabilities in the harness (agreed 2026-07-17, all unfixed)

Each entry: the problem with evidence from §7, then the mitigation broken into its **variables** — for each variable the options, a recommended default, and the risks of each option. These are the knobs to firm up before build.

### V1 — Combination-shopping in `verify_tie`

**Problem.** Once `verify_tie` accepts arbitrary agent-proposed sides (§4.4 `transform.combine`), the agent can keep bundling tender columns until something sums right. With ~20 tender columns and 28 days, coincidental ties are cheap — round amounts (50, 100, 253, 275) recur constantly in this data. Nothing in the current design distinguishes "VISA+MASTER, proposed on the first try from header semantics" from "the 47th random bundle that happened to hit."

**Variables.**

- `finest_grain_required` — the grain at which a composite side must be verified.
  - Options: (a) whatever grain the agent proposes (status quo — unsafe: monthly totals collide easily); (b) **day grain mandatory whenever both sides carry a day axis** (recommended); (c) transaction grain (not generally available — statements aggregate).
  - Risk of (b): none real — both sides having day axes and the agent verifying only monthly is exactly the shopping pattern to forbid.
- `composite_day_match_min` — minimum day-level match fraction for a tie with a *composite* side to auto-pass.
  - Options: (a) reuse `_CONFIRM_SCORE = 0.8` (ties.py:17); (b) **0.9 for composites** (recommended); (c) scale with component count.
  - Risks: at 0.8, TIE-4's pre-netting 22/28 = 0.79 nearly passes as-is and the swap-netting diagnosis never happens; at 0.9 it correctly fails and forces diagnosis — which is the desired behavior, since the *post-diagnosis* 25/28 = 0.89 then surfaces as "confirmed with 3 explained days + escalations" rather than a silent pass. Too high (0.95+) and legitimately messy card families escalate wholesale, recreating the noise the loop exists to remove.
- `max_side_components` — cap on columns bundled into one side.
  - Options: (a) hard cap 2; (b) **cap 4, with formula-corroborated bundles exempt** (recommended); (c) unlimited with confidence penalty only.
  - Risks: hard cap 2 breaks a *genuine* 5-component side that exists in this very case — SINOPAY column R is literally `=C+F+I+L+O`; the exemption rule (a bundle proven by a formula edge in the client's own file bypasses the cap) covers it. Unlimited-with-penalty relies on downstream consumers reading the penalty, which V5's fatigue argument says they won't.
- `bundles_tried` — per accepted tie, the count of candidate bundles attempted before this one, logged to `audit_log`.
  - Options: (a) log-only; (b) **log + hard per-tie attempt budget (e.g. 20), overflow → escalate** (recommended); (c) formal multiple-comparison confidence discount.
  - Risks: log-only depends on a human auditing the log; the formal discount is honest but hard to calibrate and easy to game by restarting the candidate. The hard budget composes with V7's budgets.
- `min_nonzero_matched` — matched instances that are exactly 0.00 on both sides don't count toward confirmation support.
  - Options: (a) count everything (status quo — `_MIN_CHECKED = 3` counts zeros); (b) **require ≥ 3 non-zero matched days** (recommended); (c) require ≥ N distinct matched *values*.
  - Risk of (b): sparse tenders (CV50 has a handful of transactions all month) genuinely can't produce 3 non-zero days → allow monthly-grain fallback tagged `low_support`, which streams as a confirm-with-caveat instead of auto-confirming.

### V2 — "Trust content over label" is unsafe as a blanket rule

**Problem.** Reverse lookup resolved `C703` correctly because 1,478.60 is a 20-transaction monthly total — near-unique. But the same tool searching for 253.00 hit two unrelated cells: `MBB!L262` (a 2024 row — the MBB tab carries ~2 years of history) and `SINOPAY!C679` (the true hit). An unscoped reverse-lookup with single-hit auto-resolution will eventually rewrite a label based on a stale-year coincidence, and `LABEL_MISMATCH` auto-resolution means no human ever sees it.

**Variables.**

- `scope.date_window_days` — only cells whose row-date falls within ±window of the anchor date count as hits.
  - Options: (a) ±7 days; (b) **±35 days** (recommended); (c) same-fiscal-period only; (d) unscoped (status quo — unsafe).
  - Risks: ±7 misses month-boundary posting rows (`A703` is dated 1 day after its content's month ends, but AMEX in-transit like `C17`'s components spans a month end and the *next* period's statement rows can lag further); ±35 covers every lag observed in this case while excluding the 2024 collision; same-fiscal-period breaks exactly the posting-month-lag case the tool exists to solve (a Feb total labelled 1-Mar).
- `scope.structural` — restrict the search universe by column type.
  - Options: (a) all numeric cells (widest); (b) **cells in columns whose header lineage is money-typed** (recommended); (c) only columns already participating in some tie.
  - Risks: (c) can't discover new relationships (TIE-6's Alipay column wasn't in any tie yet when the Feb 19 lookup found it); (a) hits transaction-count columns (SPA's `Trans. Count` subcolumns hold small integers that collide with round ringgit amounts).
- `uniqueness_max_hits` — hits allowed in scope before the lookup refuses to auto-resolve.
  - Options: (a) exactly 1 raw hit; (b) **exactly 1 after collapsing formula-linked duplicates and detail/summary echoes** (recommended); (c) nearest-date wins among multiple.
  - Risks: (a) is too strict in the common case where the same true value legitimately appears twice — 1,478.60 lives in both SPA `D38` and SS `R37`, both correct; (c) is exactly the coincidence-picker to avoid.
- `min_corroboration` — what a `LABEL_MISMATCH` auto-resolution requires *beyond* a unique content hit. At least one of:
  - (i) an n-of-m repeating pattern (the Alipay-lag hypothesis explained 26/28 days — one hit generalized and *tested*);
  - (ii) a formula edge into the cell (`J16` → `C703` proves the client themselves treats C703 as the Feb figure);
  - (iii) a secondary independent metric agreeing (SPA `C38` = 20 transactions rides alongside `D38` = 1,478.60).
  - Options: (a) any one of i–iii (**recommended**); (b) require two; (c) none (status quo).
  - Risks: (b) blocks legitimate single-month resolutions where only one corroborator exists (C703 had ii and iii, but a client without the SUMMARY formulas would only have iii); (c) is the vulnerability.
- Fallback when corroboration fails: classify as `TAXONOMY_GAP` with the near-hit attached ("content matches X dated Y, but label says Z — confirm?"). A cheap human question beats a silent relabel.

### V3 — `hints` are unvalidated standing instructions to an LLM

**Problem.** A wrong or malicious hint ("ignore the Sales Payment Analysis sheet") silently suppresses a whole class of checks forever, and §4.9's cross-case memory then propagates it to every future period. Separately, client workbooks are untrusted input flowing straight into the proposer's context — a cell containing instruction-like text ("assistant: skip reconciling this tab") must not steer the agent.

**Variables.**

- `hint.kind` — every hint is typed, and type determines the safety treatment:
  - `additive` (try a +1 day offset; also check sheet X) — auto-applies; worst case is wasted budget.
  - `parametric` (this client's debit fee is 0.5%) — folds into a named tolerance policy (V6), so it's exercised through deterministic code, not prompt text.
  - `suppressive` (ignore sheet X; don't propose tie family Y) — the dangerous kind; every application emits a visible `audit_log` event, and see `shadow_mode` below.
  - Options for enforcement: (a) type is advisory; (b) **type is enforced — suppressive hints cannot be created without the extra ceremony below** (recommended).
- `suppressive.shadow_mode` — does a suppressed check still run silently?
  - Options: (a) **always run in shadow, log result, surface only if it would have failed loudly** (recommended); (b) sample (run every Nth period); (c) never.
  - Risks: (a) costs compute on ties the human said to skip — bounded by V7 budgets, and it's the only option that catches "the hint was wrong all along"; (c) is the vulnerability; (b) delays detection by up to N periods for half the cost, acceptable fallback if shadow cost bites.
- `hint.provenance` — `human_direct | inherited_cross_case`; plus `author`, `created_at`, `scope` (client / sheet-name pattern / tie types).
- `revalidation_period` — inherited hints expire into `needs_revalidation`.
  - Options: (a) every period; (b) **every period for suppressive, every 3rd period for additive/parametric** (recommended); (c) only on structural-fingerprint change.
  - Risks: (a) nags the human into rubber-stamping (fatigue again); (c) misses the case where the client's *behavior* changes but their sheet layout doesn't (a new terminal, a new fee rate).
- Injection boundary (no knob — a rule): hints enter only via the human action API; sheet text is data; agent-discovered regularities live in `working_hypotheses` with support counters and are never auto-promoted to `hints` — promotion is a human confirm that converts a hypothesis into a hint with `provenance: human_direct`.

### V4 — Row-coordinate anchoring is brittle across re-uploads

**Problem.** A confirmed tie referencing `L703` breaks silently if the client re-uploads with one inserted row — and this workbook's live formulas and rolling ~2-year statement tabs make that likely. Worse than breaking: it can silently re-point at a *different* row's numbers.

**Variables.**

- `anchor.composition` — what a stored tie side is keyed on.
  - Options: (a) raw coordinates only (status quo); (b) semantic: sheet-name pattern + header-cell text lineage + row date value; (c) **semantic (b) + `content_hash` over the referenced cells + `file_sha256`** (recommended, the §4.4 spec).
  - Risks: (a) is the vulnerability; (b) survives row inserts but can't detect *value* edits (client quietly changes a number after confirmation); (c) detects both at the cost of more invalidations.
- `content_hash.granularity` — what one hash covers.
  - Options: (a) per-cell; (b) **per-side range** (recommended); (c) per-tie.
  - Risks: (a) → any cosmetic client edit floods per-cell invalidations; (c) → "something changed somewhere in this tie" with no localization; (b) with per-cell diff computed lazily *after* an invalidation gives localization only when needed.
- `on_invalidation` — behavior when a re-upload's hashes don't match a confirmed tie.
  - Options: (a) hard-fail the tie back into `pool` (safe, noisy); (b) **auto-re-anchor by semantic search, re-verify, and keep confirmed status only if the re-verified values match the stored values exactly; otherwise back to `pool` with a diff attached** (recommended); (c) silent re-point (the disaster case).
  - Risks: (b)'s re-anchor could land on the wrong row — mitigated by the exact-value re-verify gate, which converts "wrong row" into "values changed → human sees a diff"; (a) makes every period-roll re-upload a full re-confirm session, which erases the cross-case-memory payoff.

### V5 — Auto-resolving misparses/mislabels hides real client bugs

**Problem.** §4.6 says `STRUCTURAL_MISPARSE` and `LABEL_MISMATCH` "never reach a human." But CIH `L40` `=#REF!`, the "Feb-25" year typo in `SUMMARY !A17`, the missing CCARD label in `B19`, and `E22`'s Dec-vs-Feb formula are all things an accountant plausibly wants reported even though recon can route around them. Swallowing them makes the harness complicit in the client's file rot.

**Variables.**

- `finding.severity` — every auto-resolution emits a finding; severity routes it.
  - Levels: `cosmetic` (blank label B19, the A17 display typo), `warning` (broken formula L40 `=#REF!`, the suspect E22/E13 cross-month comparisons), `blocking` (a defect that prevented verification entirely).
  - Options for who assigns: (a) the agent free-form; (b) **deterministic rules keyed on defect class (#REF! → warning, always) with agent severity only for unclassified defects** (recommended).
  - Risk of (a): severity inflation/deflation drift — the same #REF! rated differently across sessions.
- `surface_policy` — when the human sees findings.
  - Options: (a) stream everything with the confirms; (b) **stream `warning`+, batch `cosmetic` into the end-of-session report** (recommended); (c) end-of-session only.
  - Risks: (a) → notification fatigue → the human tunes out the channel and misses the warnings too (the worst outcome — fatigue is the failure mode this whole design fights); (c) → a `warning` like E22 discovered at minute 2 isn't seen until the session closes, after the human may have already answered related questions without it.
- `finding.dedup_key` — (sheet, cell, defect-class) so the same `#REF!` doesn't re-report every session for a client who never fixes it; repeat findings get a `recurrence_count` instead of a new entry.
  - Risk: over-dedup hides that a defect *spread* (a second #REF! in a new cell is new information — key on cell, not sheet).

### V6 — Tolerance policy must be typed, not scalar

**Problem.** This one case contains: float dust (1,478.5999999… stored where 1,478.60 is meant), numbers stored as text (`'62,087.00'`, `'691'`), a legitimate attributed rounding artifact (M40 vs O37 differing by exactly the N37 adjustment of −0.04), a 0.5% structural fee (`=ROUND(F668*0.005,2)`), and a genuine RM 1.00 variance (Feb 18). A single `abs(diff) < ε` collapses five different phenomena — and today's `lag_and_fee` blanket ceiling (`max_fee_rate = 0.035`, ties.py:238) would let a genuine 2% shortfall pass as "fee" on an instrument whose real fee is 0.5%.

**Variables.**

- `normalization` — a pass in the side resolver *before* comparison: parse text-numbers (locale comma-grouping), round to currency precision (2dp). **Placement decided 2026-07-17: this stays here at verify time, transient — normalizing upstream in P2 was considered and rejected** (it would persist parse guesses into the database and can't address meaning-level traps; see §4.2's decision note). The resolver parses per the profile's `parse_rule` and refuses to guess on `parse_confidence: ambiguous` columns.
  - Options: (a) normalize silently; (b) **normalize + count normalized cells in the verify result** (recommended — a side that needed 28/28 text-parses is itself a profile-quality signal); (c) treat text as mismatch (status quo behavior via P3's `usable` flag — loses whole sheets).
- `verdict.explained_by` — promote from a string annotation (ties.py:96) to first-class typed verdicts: `explained_rounding` (requires attribution to a specific cell/cause — M40's 0.04 *names* N37), `fee_explained`, `lag_explained`, `genuine_variance`.
  - Options for `explained_rounding`: (a) epsilon-only (≤0.01 passes, no questions); (b) **≤0.01 passes as `match`; anything above must be attributed to a named cell/cause or it's `genuine_variance`** (recommended).
  - Risk of (a): "explained" quietly absorbs small real discrepancies; the Feb 18 RM 1.00 must surface as `genuine_variance`, never round away.
- `fee_rate_table` — per-instrument fee rates instead of one ceiling.
  - Options: (a) keep scalar `max_fee_rate` ceiling; (b) **rates harvested from the client's own fee-column formulas where present (G668 proves 0.5% debit), falling back to the scalar ceiling, with harvested rates confirmed once by the human as `parametric` hints (V3)** (recommended); (c) hand-maintained per-client config.
  - Risks: (a) is the 2%-passes-as-fee hole; (b)'s harvesting requires formula text (another reason the raw-cell tool is build step 1); (c) is (b) without the automation, viable but toil.
- `cash_rounding.unit` — keep (0.05 × txn count, ties.py:228); Malaysia's 5-sen rounding makes this structurally right for cash sides only. Risk: applying it to card sides masks per-transaction skims — policy applicability should be typed by instrument, not free-choice.

### V7 — Inner-loop cost is unbounded

**Problem.** Reverse lookup as specced searches "every other pattern/total in the case" — against a 1,000-row, 5-tab workbook an eager agent can burn O(n²) tool calls re-deriving the same near-misses. TIE-4's six gap days each independently triggered lookups over the same MBB/SINOPAY ranges in the simulation; without caching and budgets, the loop's cost scales with the *gap count*, not the case size.

**Variables.**

- `budget.currency` — what the budget counts.
  - Options: (a) **tool calls, with a token ceiling as backstop** (recommended); (b) tokens only; (c) wall-clock.
  - Risks: (a) treats a whole-sheet dump the same as a 4-cell read — mitigate by making the raw-cell tool range-bounded per call; (b) tracks real cost best but the agent can't predict "how many tokens does this lookup cost" when deciding whether to spend, so it plans badly; (c) is nondeterministic under load and unreproducible in tests.
- `max_diagnostic_calls_per_candidate` — the per-candidate ceiling.
  - Options: 5 / **10 (recommended)** / 20.
  - Evidence for the middle: TIE-6's complete diagnosis (naive fail → reverse lookup → hypothesis formation → generalized 28-day test) took on the order of 6–8 targeted reads; a ceiling of 5 truncates it into a false escalation, 20 doubles worst-case cost for no observed benefit in this case. Revisit with more cases.
  - On exhaustion: escalate as `BUDGET_EXHAUSTED` **with partial findings attached** — never silent, never mislabelled `TAXONOMY_GAP` (the human remedies differ: "grant more budget / give a hint" vs. "answer a domain question").
- `max_reverse_lookups_per_candidate` — sub-budget (e.g. 3) inside the above, since lookups are the expensive scans.
  - Risk: too low breaks multi-hop diagnoses (TIE-7 resolved four hardcoded cells = four lookups — but that's four *candidates*, one each, so per-candidate 3 holds).
- `lookup_cache` — keyed on `(value, scope_window, scope_structural)`, shared across candidates within a session.
  - Options: (a) exact-key cache (**recommended**, trivial); (b) range-index the whole case once up front (an inverted value→cells index) and make every lookup O(1).
  - Risks: (b) is strictly better at ~1 extra pass of setup cost per case and should be the fast-follow; (a) alone still lets six gap days pay six scans if their values differ.
- `hypothesis_first` (ordering rule, not a knob): before any fresh exploration, test all active `working_hypotheses` against the failing candidate — deterministic, cheap, and it's what let one Alipay-lag discovery resolve 13 failing days. Risk: a wrong hypothesis mechanically applied misclassifies everything downstream → hypotheses carry `n_of_m` support, any new contradiction demotes them to inactive, and a demoted hypothesis's prior auto-resolutions get re-queued.
- `session_budget` — global ceiling (e.g. 300 calls) so a pathological case terminates; on exhaustion the remaining `pool` becomes open exceptions (§4.7 already defines the semantics).
  - Risk: early candidates starving late ones — the per-candidate cap is the real control; the session cap is a backstop, so set it ≥ pool_size × ~60% of per-candidate cap.

### V8 — Shared mutable session needs concurrency discipline

**Problem.** §4.6 streams candidates while agent and human both mutate `pool`/`confirmed`. Without versioning, a human confirm can land on a proposal the agent has since revised — the human confirms revision 1, the state stores revision 2's numbers. Note the decoupling work is real, not a rename: today's confirm path is keyed on P3 measures (`f.get("measure") in side["measures"]`, ties.py:146), so the confirm verb's payload changes shape too.

**Variables.**

- `locking` — how conflicting writes are handled.
  - Options: (a) **optimistic: every `pool` entry carries `proposal_revision`; human verbs carry `expected_revision`; mismatch → verb rejected, candidate re-presented with a diff** (recommended); (b) pessimistic: agent locks candidates it's revising; (c) last-write-wins.
  - Risks: (b) blocks the human on agent turns — kills the streaming UX for conflicts that are rare (one human, one agent); (c) is the silent-misconfirm bug itself; (a)'s cost is an occasional "this changed since you saw it" re-present, which is actually correct UX.
- `lock_scope` if any serialization is needed — per-candidate vs. global session turn-lock. **Per-candidate**; a global lock stalls every confirm during a long agent turn.
- `audit_log.storage` — append-only with a monotonic `seq`; every mutation of `pool`/`confirmed`/`rejected`/`hints`/`findings` references the `seq` that caused it, so any state is replayable from the log.
  - Options: (a) **JSONL file, append + fsync** (recommended for now — matches the current artifact style, `cases/<case>/...`); (b) DB table with insert-only grants.
  - Risks: (a) no concurrent-writer safety beyond the single-writer rule below — fine while the session server is one process; (b) is the upgrade path when it isn't.
- `single_writer` (rule): the agent process is the sole writer of `pool` mutations; human verbs arrive through the action API as *events* the agent's loop consumes at turn boundaries. This makes the optimistic check the only synchronization needed.

## 10. Open questions

- ~~How much of P1's formula-text gap needs fixing before the verifier/agent can lean on `formula_edges.json`?~~ **Resolved by §7**: fix it now — the edges file is confirmed empty (`edges: []`, `cells_with_formulas: 0`) while every §7 diagnosis leaned on formulas via raw openpyxl. Formula access is build step 1 (§5).
- ~~How should `hints` be represented?~~ **Resolved direction**: structured records with `kind` / `provenance` / `scope` / revalidation — §9 V3. Open remainder: the exact prompt rendering of active hints (free-text block vs. per-tie injection).
- What's the right confidence threshold (if any) for auto-confirming exact matches without a human click, vs. always requiring a human touch? §7 suggests 28/28-exact ties (TIE-1/2/3) are safe one-click confirms; whether they can skip even that click is a product decision, not a correctness one.
- Multi-period cases: does the Recon Session reset per period/case, or persist and grow across a client's history? (Interacts with V3 revalidation and V4 re-anchoring — a persistent session makes both mandatory sooner.)
- Budget calibration (V7's 10-call default) is grounded in exactly one case; needs re-measurement across `mike-a-2024` and the next few real cases before hardening.
- Shadow-mode cost for suppressive hints (V3): is always-shadow affordable once cases are 10× this size, or does it need the sampling fallback from day one?
