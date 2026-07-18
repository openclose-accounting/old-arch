# p3 Recon Architecture — Simulation Report

**Case:** `chua-a-2026-02` · **Design under test:** `notes/design.md` (authoritative as of 2026-07-18) · **Simulated:** 2026-07-18
**Output tree:** `cases/chua-a-2026-02/recon-SIM/` (this report lives inside it)

This is a hand-executed run of the p3 reconciliation design against a real client case — four real Malaysian POS/bank workbooks, no mocked data. I played every role in sequence (deterministic services, `agent_recon`, `agent_chat`, `agent_intent`, `suba_tie`/`suba_crosstie`, the coverage planner, the profiler's annotation pass), wearing one hat at a time, and wrote every artifact `design.md` §5/§5.1 specifies as it would actually be produced. Every numeric claim below was independently re-derived from the raw `.xlsx` files via `openpyxl` (values, formulas, and `number_format` all read directly) — not copied from the prior informal simulation in `notes/archive/notes2.md` §7, though that document served as a fast cross-check once my own numbers were in hand. All of it matched: 34/34 of notes2's assertions reproduce exactly under fresh computation.

## 1. Methodology

Grounding scripts (not part of the design's own artifact tree — pure working tools) live in this session's scratch directory, not under `recon-SIM/`. The key one, `10_verify_ties.py`, loads all four workbooks twice each (`data_only=True` for values, `data_only=False` for formulas) and recomputes every tie, hypothesis test, and escalation from scratch. Its output (`results.json`) is what every dispatch transcript, gate re-execution check, and outcome file below cites. A second script (`11_reverse_lookup_scan.py`) independently re-ran the case-wide reverse-lookup scan that `cross-001` performs, to confirm its "nothing in scope" conclusion wasn't a scripted shortcut.

## 2. Profiling (`profiles/*.json`, `profiles/_llm/*`)

Four deterministic profiles, one LLM annotation pass each (`profiles/_llm/<file>.1_in.json` / `.2_out.json`). Real anomalies caught, matching (and in one case sharpening) notes2 §4.2:

- **Sales Summary** (`profiles/chua-a-Sales-Summary-Feb'26.json`): row 37 mixes types within one row (`C37='691'` text vs `O37=63932.15` number); row 38 re-exports the identical row-37 figures as comma-formatted text. Column B dates are genuine Excel dates (no anomaly) — the trap is row-level, not column-level.
- **Sales Payment Analysis** (`...Sales-Payment-Analysis-Feb'26.json`): column B is `d/m/y` text, `parse_confidence: unambiguous` (`B37='28/2/2026'` proves the ordering — day>12 disambiguates, exactly notes2's own schema example).
- **Cash In Hand** (`...CASH-IN-HAND-REPORT...json`): column A is a tz-suffixed datetime string (`'Sun Feb 01 2026 08:00:00 GMT+0800 (Malaysia Time)'`), also `unambiguous` (every row's weekday name cross-validates against the calendar). `L40='=#REF!'` flagged `warning` at this stage already.
- **Credit Card Reconciliation** (`...CREDIT-CARD-RECONCILITION-2026-CBSB.json`): `SUMMARY !E22`/`E13` flagged `warning` here too — a cross-period formula (`=D5-D21`) that compares the current month's block against **December 2025's**, not an adjacent month. Nothing failed to parse; the anomaly is about *intent*, which the deterministic pass correctly declines to guess at.

## 3. Coverage plan (`plan/*.json` → `coverage_plan.json`)

Nine entries, not the "4 families + 1 missing_document" baseline from `design.md` §11 — I found two more real cases in the data. The planner's first draft (`plan/1.2_llm_out.json`) covered the six tender-to-counterpart families plus the `ONLINETRANSFER` gap; the deterministic post-check (`plan/2a_postcheck.json`) then caught two **orphan** money columns no draft entry claimed — `CV50` and a block of 17 structurally zero-activity tender columns — and forced a reprompt (`plan/1.1_llm_in_r2.json`), exactly as `design.md` §4 step 4 specifies.

The human (`chat.jsonl` rows `chat-002`/`chat-003`, event `ev-001`) edited plan-09's auto-generated wording from `"unknown"` to `"waived: zero activity this period"` before accepting — a real, small instance of the design's "Accept/Modify/Decline" plan-card gate actually mattering.

| Plan entry | Family | Terminal status |
|---|---|---|
| plan-01 | cash ↔ cash book | `tied` |
| plan-02 | SS ↔ SPA cross-check | `tied` |
| plan-03 | AMEX ↔ acquirer | `tied` |
| plan-04 | card-credit ↔ acquirer | `tied_with_open_exception` |
| plan-05 | card-debit ↔ acquirer | `tied_with_open_exception` |
| plan-06 | TNG ↔ wallet statement | `tied_with_open_exception` |
| plan-07 | ONLINETRANSFER ↔ bank statement | `missing_document` |
| plan-08 | CV50 (internal voucher) | `waived` |
| plan-09 | zero-activity tenders | `waived` |

## 4. The tie loop

### 4.1 cash ↔ cash book (`runs/prop-001/a1`) — clean `MATCHED`

SS `CASH` (col T) vs CIH `CASHIER (RM)` (col E): **28/28 exact**, RM8,637.45 both sides. Even this baseline needed the raw-cell tool: CIH's date column is text, so the first `verify_tie` call (against a `date_range` selector) had to fall back to a positional selector once the sub-agent confirmed the 28 rows were in strict daily sequence (`2_transcript.json` turns 1–2). A "mini `STRUCTURAL_MISPARSE`" exactly as notes2 §7.1 describes — never reached a human. Gate re-execution (`2.5_gate.json`) reproduced both sums independently.

### 4.2 SS ↔ SPA cross-check (`runs/prop-002/a1`) — `STRUCTURAL_MISPARSE` self-correction

First `verify_tie` call assumed header row 1 and returned nulls — SPA's real data starts at row 10 under a two-tier header (rows 8–9); rows 1–6 are banner/filter text (`A4='Printed On: 30/3/2026 2:08 PM'`). One diagnostic bounce (`read_cells` on `A7:R10`) found the real header, and the re-issued `verify_tie` matched **224/224** (28 days × 8 tenders) exactly. Spot-checked the monthly AMEX total specifically (`SPA!D38=1,478.5999999999997` normalizes to `1,478.60`, matching `SS!R37`) since it recurs in §4.3.

### 4.3 AMEX ↔ acquirer (`runs/prop-003/a1`) — concise, `LABEL_MISMATCH_RESOLVED`

Day-level 28/28 exact from the first call. The only wrinkle: `MBB MERCHANT STATEMENT!C703` (the Feb total, `=SUM(C675:C702)=1,478.60`) is dated **2026-03-01** (`numfmt: d-mmm-yy` → displays "1-Mar-26"). Resolved via `resolve_formula` on `SUMMARY !J16` (`='MBB MERCHANT STATEMENT'!C703` — the client's own workbook already treats C703 as February's figure) plus `SPA!C38=20` transactions riding alongside the same amount — two independent corroborators, clearing V2's bar twice over. Never escalated.

### 4.4 Card family (`runs/prop-004/a1+a2`, `runs/prop-005/a1`) — the composite-threshold + swap-netting story

This is the design's hardest single mechanism, and it worked exactly as specified.

**Composite threshold forcing diagnosis (V1).** SS `VISA+MASTER` vs `MBB!L`: day-level pre-diagnosis match is **22/28 = 0.79**, below the 0.9 composite bar — correctly forces continued diagnosis rather than a false pass (`runs/prop-004/a1/1_dispatch.json` carries `composite_day_match_min: 0.9` explicitly in the tie spec). At 0.8 (the non-composite default) this would have nearly passed as-is and the swap-netting diagnosis below would never have happened.

**`BUDGET_EXHAUSTED`, forced (EXIT 4).** `prop-004`'s first attempt spent all 3 of its `reverse_lookup` budget across the 6 divergent days: Feb 6 (+118.80) got a clean, corroborated hit (`SS!AA14` and `SPA!J15`, same transaction via two exports); Feb 7 (+72.60) came back with **8 candidate hits** in scope — RM72.60 recurs constantly in this case, exactly the "round amounts recur" warning from `notes2` §9 V1 — genuinely ambiguous, correctly refused; Feb 16 (+24.00) had **zero** hits anywhere in scope. With 3/6 days unexamined and 2 of the 3 checked still unresolved, the sub-agent correctly reported `BUDGET_EXHAUSTED` (`runs/prop-004/a1/3_outcome.json`) rather than guessing. I verified all three reverse-lookup outcomes independently via `value_index_entries.json` before writing the transcript — they're real, not invented friction.

**Hypothesis discovery from the *other* side.** `prop-005` (card-debit) found the pattern first, and not via `reverse_lookup` — it read `MBB!L`'s cells directly for its own 6 divergent days (a sibling family, still inside the case-wide raw-access boundary), and found that Feb 6/7/16 net to *exactly* zero against its own diffs (`118.80/-118.80`, `72.60/-72.60`, `24.00/-24.00`). Proposed `hyp-card-swap-netting` (`runs/prop-005/a1/2_transcript.json` turn 3) with 3/3 support; committed active immediately (`wakes/3/`).

**Turn-boundary refresh reaching an in-flight dispatch.** `prop-004`'s re-dispatch (`a2`) was already running when `hyp-card-swap-netting` committed — its turn 2 (`runs/prop-004/a2/2_transcript.json`) receives the hypothesis via the harness's turn-boundary injection and closes all three days with a single `test_hypothesis` call, without re-spending any reverse-lookup budget on them. This is the exact mechanism `design.md` §7.4 describes and it worked cleanly on the first real attempt to exercise it.

**Genuine variances, not epsilon-waved.** Feb 18 (+1.00 credit) and Feb 14 (+10.00 debit) have no swap counterpart and no attributed cause — both reported as `genuine_variance` with the raw amount shown, per V6's rule that anything above the rounding epsilon must be attributed or explicitly flagged, never silently absorbed.

Final: both families land at **26/28** (`MATCHED_WITH_EXPLANATIONS`), with Feb 5 (+521.00/+253.00) and Feb 11 (+947.00/+275.00) carried forward as open residuals — identical days on both sides, correctly *not* netting to zero (`findings_log.jsonl` seq 9).

### 4.5 TNG / wallet (`runs/prop-006/a1`) — Alipay-lag hypothesis, full depth

Naive same-day match: only **15/28**. Reverse lookup on the worst gap (Feb 19, SS short by 1,174.00) found a **unique** hit — `SINOPAY MERCHANT STATEMENT!C694` (the ALIPAY column), dated **Feb 20**, one day later. Generalized to `SS.TNG(d) = SINOPAY.TnG(d) + SINOPAY.Alipay(d+1) + SINOPAY.GrabPay(d)` and tested against the full pool: **26/28**. Feb 5 and Feb 11 again the exceptions — same two days as the card family, and for the same reason (the excess there is larger than any lag artifact could produce, confirmed by falsification check in `2_transcript.json` turn 5).

## 5. Cross-family escalation (`runs/cross-001/a1`)

`net_residuals` (deterministic, `residuals.py`) fired twice on the same day-pair as evidence accumulated: first a 2-family correlation once card-credit and card-debit had both committed (`findings_log.jsonl` seq 9, RM774.00/RM1,222.00 combined, not yet netting to zero), then an **upgraded 3-family correlation** once the wallet family reported (seq 13, RM1,736.00/RM2,051.00 — this is `design.md` §8's own worked JSONL example, reproduced with real numbers).

`cross-001` got every family's residuals plus the full case map (`runs/cross-001/a1/1_dispatch.json`) and ran its own reverse-lookup sweep: the two combined daily totals (0 hits each), then all six per-instrument components. Only two components returned any hit at all, and both were correctly excluded — `253.00` collides with `MBB!L262` (a real 2024-12-16 row, 781 days outside the ±35-day window) and with `SINOPAY!C679` (already inside `hyp-alipay-lag`'s own accounting, not a new explanation); `275.00` collides with two cells in the legacy `CBSB - CIH`/`CR` working tabs, both wrong column type (`ONLINE`, `DIFF`) under V2's structural scoping. **Zero in-scope, unaccounted-for hits.** The gate's re-execution check (`2.5_gate.json`) independently re-ran all 8 lookups and confirmed the same result. Terminal verdict: `TAXONOMY_GAP` with the exact per-instrument breakdown attached as `scoped_question` — a successful run, not a stuck one.

## 6. Q&A lifecycle (`runs/prop-007/a1+a2`) — the natural PARK case

`prop-007` is agent-initiated and unplanned — dispatched at `wakes/6/` once the plan pool was empty, to look at the `SUMMARY !E22`/`E13` anomaly the profiler flagged on day one. It decoded all four hardcoded month-end in-transit figures cleanly (`C17`↔`MBB!E700:E702`, `C18`↔`MBB!H701+K701+H702+K702`, `C19`↔`MBB!N701+N702`, `C20`↔`SINOPAY!H701+H702` — all exact) but hit a genuine wall on `E22`: arithmetically consistent with its own formula, not a parse failure, not a label conflict, not a category mismatch — a pure question about the workbook author's *intent*. Called `ask_recon_agent` → `PARKED` (`runs/prop-007/a1/3_outcome.json`).

`agent_recon` (`wakes/7/`) couldn't resolve it from case-level context either and asked the human (`q-01`, `chat.jsonl` row `chat-020`). The full chain — `question_asked` → chat card → human answer (`ev-006`) → `question_answered` audit event → `user_answer` findings entry (seq 16) → immediate wake → re-dispatch `prop-007/a2` carrying the answer inside its packet — is exactly `design.md` §8's Q&A lifecycle, walked end to end. The answer ("copy-paste bug, should reference D12 not D5") was recorded as a finding, not silently trusted or silently ignored.

The same human message (`ev-006`) also answered `q-02` (`cross-001`'s scoped client question) and carried an unprompted **suppressive hint** ("ignore CV50 entirely") — the mixed-content case `design.md` §7.2 itself uses as a worked example. See Design Finding 5 below for the routing wrinkle this actually surfaced.

## 7. Findings (non-tie)

| Cell | Defect | Severity | Emitted at |
|---|---|---|---|
| `CIH!L40` | `=#REF!` broken formula | `warning` | profiling (`findings_log` seq 1) |
| `CCR!SUMMARY!E22`/`E13` | cross-period formula, ambiguous intent → confirmed client bug | `warning` | profiling (seq 2), closed via `q-01` |
| `CCR!SUMMARY!A17` | displays "Feb-25", stored value is 2025-02-01 (year typo; content is provably Feb-2026) | `cosmetic` | `prop-007/a2` (seq 19) |
| `CCR!SUMMARY!B19` | blank CCARD row label | `cosmetic` | `prop-007/a2` (seq 20) |

Cosmetic findings were held back from the live chat feed and batched into this report, per V5's `surface_policy`; both `warning`-level findings streamed as cards at the time they were discovered.

## 8. Scorecard vs. `notes2.md` §7

All of notes2's headline numbers reproduce exactly under fresh computation: TIE-1 28/28, TIE-2 224/224, TIE-3 28/28, TIE-4/5 22/28 pre-diagnosis → 26/28 post-hypothesis, TIE-6 15/28 naive → 26/28 under the Alipay-lag rule, the Feb 5/Feb 11 escalations at RM1,736.00/RM2,051.00, and all four findings. What this exercise added beyond notes2: a real `BUDGET_EXHAUSTED` exit with a genuinely ambiguous reverse-lookup (Feb 7's 8-way collision), a real re-dispatch-with-guidance decision, a real turn-boundary hypothesis refresh reaching an in-flight worker, and a fully-populated Q&A chain with the mixed-content routing edge case actually exercised rather than described.

---

## Design Findings

Per the brief, this section is not optional — these are the places the design was ambiguous, underspecified, or awkward to populate with real data. None of them broke the exercise; all were resolved with a documented judgment call, listed here for design review.

**1. Hints have no clearly-owned file.** `design.md` §5's storage layout lists only `hypotheses.json`; §6's memory table groups hints in the same row as hypotheses ("hypotheses.json etc.") but never gives the file a name, and §5's own `session.json` field-list comment (`revision, phase, pool, confirmed, rejected, findings, plan_status, pending_questions, budgets, applied event ids`) never mentions hints at all — even though `notes2.md` §4.1 defines `hints` as core session state. We stored them in `hypotheses.json` under a top-level `hints` array (see that file). This should be a named decision, not an implementer's guess, since it determines what a re-upload/crash-recovery path needs to reload.

**2. The anomaly-note schema has no home for semantic mislabeling.** `A703`'s "1-Mar-26 row holds February's total" and `SUMMARY!A17`'s "Feb-25" typo are both cases where **storage and presentation agree** (both cells are correctly-typed native dates) — the anomaly is that the row's *own label* doesn't match its content. The `stored_as`/`presents_as`/`parse_rule`/`parse_confidence` schema (`notes2.md` §4.2) is built entirely for storage-vs-display traps and has no field for this. We documented it via the LLM annotation's free-form `semantics` block instead of the structured `anomaly_notes` array (see `profiles/chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.json`, both tab entries) — workable, but it means this entire anomaly class is invisible to any code that only reads `anomaly_notes`.

**3. `value_index.json`'s "one build-time pass" doesn't specify a scope for multi-year recurring statements.** `MBB MERCHANT STATEMENT` and `SINOPAY MERCHANT STATEMENT` each carry ~2 years of monthly history; a literal full build-time pass materializes ~1,000+ rows per tab, the overwhelming majority irrelevant to any single-period case. We materialized the case period plus each file's own subtotal rows (1,185 of 2,202 total money-typed cells) and documented the scoping choice directly in the file's own metadata (`value_index.json`'s `_scoping_decision` key) rather than silently truncating. This is a real capacity-planning question `design.md` leaves open, not just a simulation shortcut — it recurs every period for this client and gets worse for clients with longer statement histories.

**4. The dispatch packet's `task.tie` schema assumes two sides; not every real dispatch is a tie.** `prop-007` (decoding `SUMMARY`'s own hardcoded cells against their formula-derivable sources) isn't a source↔counterpart tie at all — it's a single-file internal consistency check. `design.md` §7.5's packet spec (`task.tie.lhs/rhs/align_on/grain`) has no natural shape for this; we improvised a `task.targets` list instead (`runs/prop-007/a1/1_dispatch.json`) and flagged the deviation inline. Agent-initiated, unplanned dispatches are explicitly sanctioned by §4.2b ("deviations proceed without re-approval") but the packet schema wasn't built with their shape in mind.

**5. Fast-path routing and hint-playback ownership collide on the mixed-content case.** Event `ev-006` matches two pending `question_id`s (`q-01`, `q-02`), so per §7.2's invariant it fast-paths straight to `agent_recon` — `agent_chat` is never invoked for it. But it also carries a bare, unprompted suppressive hint ("ignore CV50 entirely"), and §7.3 assigns hint classification *and* consequence-playback specifically to `agent_chat`. `design.md`'s own worked example of this exact scenario (§7.2's "it's debit — oh and ignore CV50 entirely" quote) stops short of saying which component narrates the confirmation when the surrounding message was fast-pathed. We resolved it by having `agent_recon` issue the playback directly via `ask_user_choice` (`audit_log.jsonl` seq 56 documents the reasoning inline) — a reasonable reading, but a genuine seam, not a spec-covered case.

**6. `residual_correlation`'s re-emission behavior on incremental family arrival is unspecified.** `net_residuals` ran twice on the Feb 5/Feb 11 day-pair — once at 2 families (card-credit + card-debit, `findings_log` seq 9), once upgraded to 3 (+ wallet, seq 13). Nothing in `design.md` §8 says whether a second `net_residuals` pass on a day already carrying a correlation should emit a fresh, independent findings-log entry (risking silent duplication every time one more family reports) or an explicitly-linked upgrade. We implemented the latter and said so in seq 13's `note` field — but a careless implementation reading only the "auto-emit when a day carries unexplained amounts in ≥2 families" rule literally would double-count.

**7. The true unit of the card-swap diagnosis is split across two outcome files.** `hyp-card-swap-netting` is fundamentally a two-family (credit+debit) phenomenon, but each family is still dispatched, gated, and outcome-recorded as an entirely separate proposal (`prop-004`, `prop-005`) — the swap itself has no single record of its own, only the shared `hyp-card-swap-netting` ID cross-referenced from both outcomes. The mechanism (propose → commit → turn-boundary refresh) handles this gracefully at the *data* level, but a day-grid UI rendering "this day is explained by a hypothesis defined elsewhere" for two different tie cards is a real presentation question `design.md` §10 doesn't address.

**8. The coverage-plan post-check conflates "structurally zero" with "genuinely unknown."** Both `CV50` (an internal voucher scheme) and the 17 dead tender columns got the identical auto-generated `expected_counterpart: unknown` treatment from the deterministic post-check, forcing the human to manually re-word plan-09 at approval (`ev-001`) to distinguish "no activity this period" from "we don't know what this is." A three-way classification (claimed / zero-activity / genuinely-unclaimed) at the post-check itself would save that edit every single period for any client whose POS ships with unused tender types — which, per this file's own `zero_all_period` list (17 of 26 tender columns), is not a rare case.

**9. `session.json`'s field list is illustrative, not exhaustive.** We found it necessary to add `wake_count`, `dispatch_count`, and `findings_summary` for the snapshot to be genuinely useful to a UI polling on freshness tokens (§3), beyond the fields `design.md` §5 names explicitly. Not a problem, but worth confirming the field list was never meant to be a closed schema.

**What held up with no friction, worth stating explicitly:** the wake-trigger table (all listed triggers fired at least once, including a coalesced multi-trigger wake at `wakes/6/`); the gate's three-part check (schema/evidence/re-execution) on every terminal outcome; the `BUDGET_EXHAUSTED` vs `TAXONOMY_GAP` distinction (never conflated, exactly per V7); the hypothesis lifecycle (propose → pending → code-validated commit → applied across dispatches); and the full Q&A chain (`ask → PARK → agent_recon ask_user → answer → re-dispatch`) all worked exactly as specified on the first real attempt to exercise them against real, messy data.

---

## Review pass (second agent, 2026-07-18)

A second, independent agent reviewed the completed simulation: every headline number was re-derived from the raw workbooks with a freshly-written script (no shared code with the original `10_verify_ties.py`, no reads of its `results.json`), and the artifact tree was audited for cross-file consistency (seq monotonicity, timestamp ordering, dangling `findings_seq`/`event_id`/`detail` references, directory-vs-snapshot counts).

**Verification result:** all 13 numeric spot-checks pass — TIE-1 28/28 and RM8,637.45; TIE-3 28/28 with `C703=1,478.60`; TIE-4's exact mismatch-day set {5,6,7,11,16,18} with +521/+947/+1.00; TIE-5's set {5,6,7,11,14,16} with +253/+275/+10.00; swap-netting zeroing days 6/7/16 *only*; TIE-6 naive 15/28 → 26/28 under the lag rule with residuals +962/+829; escalation totals RM1,736.00/RM2,051.00; all four TIE-7 decodes; `E22=-363.15`; `L40='=#REF!'`; A17/B19; and plan-07's RM12,234.20.

**Three defects found in the artifact tree, all fixed in place:**

1. `audit_log.jsonl` had one timestamp regression (the wave-1 confirm events were authored after the prop-004 commit block despite occurring around it in wall-clock). Entries were re-sorted by timestamp and reseq'd 1–73. Same defect class in `chat.jsonl` (one regression); re-sorted, row ids unchanged.
2. `session.json`'s `dispatch_count.attempts_total` said 9; the tree contains 10 attempt dirs (7 suba_tie proposals across 9 attempts + 1 crosstie). Fixed.
3. `session.json`'s `findings_summary` said 3 warnings; `findings_log.jsonl` contains 2 (the prop-007/a2 `emit_finding` on E22 correctly dedups into the profiling-time finding per V5's `dedup_key` — it is not a third entry). Fixed to warning:2/total:4.

These defects are simulation-authoring bugs, but each points at a real design gap, so they convert into findings 10–13 below.

### Additional design findings (10–13)

**10. The audit log's ordering invariant is implied, never stated.** `design.md` §6 says "JSONL, monotonic seq" and §7.6 says "append+fsync," but nowhere states the load-bearing invariant: *seq order == append order == wall-clock order == causal order*. A real single-writer gets this for free at write time — but crash-replay (§7.6) and any log-tail consumer silently depend on it, and nothing validates it. Recommend stating it in `contracts/` and adding the one-line append-time assert (`new.ts >= last.ts`, plus a tiebreak rule for same-instant commits, which the simulation hit twice at seq 53/54). Cheap insurance for the property everything else leans on.

**11. `session.json` carries derived values with no drift protection.** Both counter defects found by this review were *derived* quantities (attempt counts, findings tallies) duplicated into the snapshot from state that lives authoritatively in the logs and the `runs/` tree. `design.md` §5 lists `findings` among session.json's fields without marking it derived. Recommend either (a) the snapshot carries only non-recomputable state and platform-api derives counters at read time, or (b) the orchestrator recomputes-and-compares derived fields on every atomic write and refuses to persist a drifted snapshot. Option (b) is ~10 lines and would have caught both bugs at write time.

**12. Findings have no lifecycle slot — dedup swallows state transitions.** V5's `dedup_key` correctly prevented E22 from re-reporting, but E22's *state* genuinely changed mid-session: `suspect cross-period formula` (profiler, seq 2) → `client-confirmed workbook bug` (per the q-01 answer). The findings schema has `severity` and `recurrence_count` but no `status`/`resolution` field, so the transition lives only in prose (a findings-log `user_answer` entry and this report). An accountant reading the findings channel at session close sees a still-open-looking "suspect formula" for something the client already confirmed and explained. Recommend a mutable `status` field (`open → confirmed_defect | explained | fixed_by_client`) updated via the same audit-ref'd commit path as everything else.

**13. `2.5_gate.json`'s existence contract on non-gated exits is unspecified.** §5.1 lists the gate file unconditionally among the run dir's contents, but a PARK (EXIT 3) ends the run on `ask_recon_agent` — there is no final outcome for the gate to review, and §7.4's loop never invokes it. The simulation wrote a stub note into `runs/prop-007/a1/2.5_gate.json` to satisfy the file list; an implementation might equally skip the file, and then any tooling that globs `runs/*/a*/2.5_gate.json` to compute "gate pass rate" or verify capture completeness (the §5.1 "coverage guarantee") sees inconsistent trees. Small thing, but contracts should say which it is: always-present-with-`skipped` marker (recommended — keeps the file list uniform) or conditionally absent.

One further observation, below a finding: §8's `residual_correlation` example shows positive `diff` values but never states the sign convention (this simulation used *positive = statement excess over POS* throughout, stated per-file). Worth one sentence in `contracts/` so cross-family netting code can't mix conventions.

### Follow-up: auditability finding (14)

**14. The file tree is component-sliced; humans audit chronologically — the design needs a generated timeline view.** `design.md` §5's layout groups artifacts by *producer* (`runs/` by proposal, `wakes/` by wake number, `plan/`, `profiles/`), which is right for machines and replay but leaves a human auditor mentally re-interleaving five directories to reconstruct "what actually happened, in order." The audit log is the true chronological spine, but raw JSONL with seq-refs is not a reading surface. This simulation now ships **[TIMELINE.md](TIMELINE.md)** — a phase-grouped, per-event narrative walkthrough with links to every artifact at the moment it was produced — *generated entirely from `audit_log.jsonl` (+ findings/chat cross-refs)*, demonstrating that the logs already contain everything the view needs. Recommendation: make this a first-class derived artifact — either the orchestrator regenerates `recon/timeline.md` on each snapshot write, or (better) platform-api serves it as a rendered view so it can never go stale. Two design notes fall out of building it: (a) it only works because finding 10's ordering invariant now holds — a timeline generated from an out-of-order audit log would silently lie, which is itself the strongest argument for enforcing that invariant in code; (b) the generator wanted a few event fields the log didn't carry uniformly (e.g. `attempt` as `"a2"` vs `2`, guidance text present on some dispatch events and absent on others) — worth normalizing the audit event envelope in `contracts/` so every consumer doesn't re-derive these.
