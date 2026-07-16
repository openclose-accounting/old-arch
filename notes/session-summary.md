# Session Summary — Recon Agent Harness Design

Full narrative of the conversation that produced `notes/notes2.md`. Read this for the *why* and the *path taken*; read `notes2.md` for the *current state of the design*.

Repo: `shannonruxin/tax`. Branch: `claude/human-loop-extraction-o4w787`. PR: https://github.com/shannonruxin/tax/pull/5. Case used throughout as a concrete example: `cases/chua-a-2026-02/`.

## 1. Starting point — the existing pipeline and its problem

Current architecture (as implemented in `backend/`): P1 extract (`p1-sheet-extractor`) → P2 reformat (`p2a-shape-board` + `p2a2-case-prep`) → P3 categorize (`p3-categorization`) → P4 reconcile (`p4-reconciliation`).

The problem raised: P3 asks a human (or an LLM alone) to categorize every transaction *before* anything is cross-checked, which is heavy, and creates a **parent/child double-counting risk** — a sheet can have 100 line-item transactions that roll up into 1 total row; categorizing both into the same measure double-counts. Today this is only caught by a label heuristic inside P3 (`categorize/agent.py:279`, `_is_total()`), and the real arithmetic parent/child graph is built in P4 (`recon/graph.py`) — *after* categorization already ran, too late to prevent the mistake.

Initial idea floated: add a human-in-the-loop step between P2 and P3 where the user tells the system what to extract (e.g. by highlighting cells/rows in orange in a UI) before categorization runs.

## 2. Investigating feasibility of an NL "highlight cells" UI

Explored the frontend (`frontend/components/p3/grid-2c.tsx`, reached via `app/case/[id]/page.tsx`). Findings:
- A grid component with click-to-select cells/columns and true sheet coordinates (`source_cell` on `TransactionRecord`) already exists — highlighting is mostly a CSS/state change, not new plumbing.
- No chat/NL input exists anywhere in the frontend — would need to be built from scratch.
- Grid2c currently fetches *already-categorized* P3 output (`GET /cases/{id}/patterns/{id}`). To make this a true pre-P3 gate, you'd need a new endpoint exposing P2's pre-measure `Pattern` objects (from `case_prep/fold.py`) instead.

This side-quest was **not pursued further** — the conversation pivoted to a bigger question below.

## 3. Could reconciliation just happen first, skipping categorization?

Checked whether P4's matching is actually independent of P3's category labels. Finding, confirmed in code:
- P4's core cross-source matching (`recon/planner.py:build_measure_inventory`, `recon/ties.py:_resolve_side`) is **architecturally keyed on the `measure` field** that only P3 assigns — it looks up a fixed catalogue of category pairs (`input/tie_catalogue/1.0.json`, e.g. `clearing.cash` ↔ `bank.deposits.cash`). With no `measure` assigned, the inventory is empty and P4 produces zero ties.
- Only intra-file arithmetic (formula parent/child edges, total/subtotal label heuristics — `recon/graph.py` §2) survives without categorization, and that's not the part that matters (no cross-sheet matching).

Conclusion at the time: **"reconcile-only" isn't a reordering, it requires a new matching engine.** Proposed compromise: match on P2's coarse, pre-measure `Pattern` groups directly (not full categorized transactions) using amount/date correlation, and derive measures *backward* from which catalogue pair a confirmed tie matches — flips the burden from "categorize everything" to "confirm/reject sheet-to-sheet matches."

## 4. Grounding in a real case — "as an accountant, what do you actually do?"

User asked to set the tech aside and look at real source files for case `chua-a-2026-02` (four Excel files under `input/` and `cases/chua-a-2026-02/p1/*/4_clean.json`):

- **`chua-a-Sales-Summary-Feb'26.xlsx`** (tab "Sheet1") — daily P&L: Trans. Count, Guest Count, Gross Amount, Discount, Net Sales, Tax, Charges (service charge), Net Total, plus a tender-by-payment-method breakdown (CASH, VISA, MASTER, AMEX, MYDEBIT, ONLINETRANSFER, TNG, + always-zero columns). Feb 1 tenders sum exactly to Net Total (2,554.10).
- **`chua-a-Sales-Payment-Analysis-Feb'26.xlsx`** (tab "Sheet1") — same tender data as a cross-tab by day, but the file literally starts with `Printed On: 30/3/2026 2:08 PM` and a `Filters: (...)` row before real data begins at "2/2/2026". Ends with a `"Business Dates"` row = whole-month total (CASH 121 tx / 8,637.45; grand Tender total 63,932.15 across 705 tx).
- **`chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx`** (tab "CASH COLLECTION") — daily cash book. Only `CASHIER (RM)` has values (matches Sales Summary's CASH column day-for-day exactly); `BAL B/F`, `BANK IN (P)`, `PETTY CASH`, both `Total` columns, `BAL C/F` are null for all 28 days — no bank-in activity recorded anywhere in this file.
- **`chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx`** (tabs: `SUMMARY `, `CBSB - CIH`, `MBB MERCHANT STATEMENT`, `CR`, `SINOPAY MERCHANT STATEMENT`) — reconciles card sales against actual bank merchant settlement. See §6 for the detailed cell-level forensics done on this file.

Walked through the real accountant workflow: tie sales tender → cash book (exact match) and card tender → bank settlement (via the reconciliation sheet), then explained the distinction between **reconciliation** (proving a number is right) and **posting** (the separate, mechanical act of writing a balanced journal entry into the ledger — illustrated with a worked example JE for Feb 1: Dr Cash on Hand 280.20, Dr Card Clearing 2,148.90, Dr Bank–Online Transfer 425.00, Dr Discount 79.80 / Cr Sales Revenue 2,483.00, Cr Service Charge Income 150.90).

## 5. Deciding to focus on just the recon agent

User concluded: with a proper agent doing matching + human-in-the-loop confirmation, you don't need a separate upfront categorization phase — categorization becomes a byproduct of confirmed reconciliation ties.

**Correction made and agreed on:** this is true for anything with a cross-document counterparty (cash tender↔cash book, card tender↔bank settlement) but **not** for source-only lines that have no counterpart to reconcile against — e.g. Sales Summary's own Net Sales/Discount/Service Charge/Tax split, read straight off one sheet's headers. Those still need a small, separate labeling step. This exception is explicitly logged as out of scope, not solved.

Decision: **scope down to just the reconciliation agent.** Categorization-derivation, JE builder, and posting/integration are all deferred — not designed in detail.

## 6. Architecture v1 — a 7-layer pipeline (superseded, see §7)

First pass split the system into layers: Extraction → Structuring+Profiling → Matching Agent (proposer) → Deterministic Verifier → Human Review Queue → Derived Categorization → JE Builder → Posting. Build order proposed: generalize the verifier first (lowest risk, reuses `recon/ties.py`/`recon/planner.py`), then Sheet Profiles, then the agent, then the human review API.

**User feedback: this was too linear.** Wanted something loop-based where human feedback steers the *current* run continuously, not just future runs via memory, and wanted the scope narrowed to just the recon agent (drop categorization-agent discussion entirely, even as a "layer").

## 7. Architecture v2 — the loop-based Recon Agent Harness (current design, in `notes2.md`)

Redesigned around one shared, mutable **Recon Session** state object that the agent, a deterministic verifier, and the human all read/write together, rather than a fixed pipeline:

- **State**: `pool` (unresolved patterns), `confirmed` ties, `rejected` ties (+ reason), `hints` (standing human steering instructions), `audit_log`.
- **Sheet Profiles**: new artifact on top of P2 — compact per-pattern summaries (sheet name, headers, date range, value stats, samples) the agent reasons over instead of raw dumps.
- **Matching Agent**: tool-calling LLM, sees all patterns in the case at once, proposes candidate ties `{pattern_a, pattern_b, relationship_type, dim_alignment, confidence, rationale}`.
- **`verify_tie`**: deterministic tool generalized from `recon/ties.py`/`recon/planner.py` — sums both sides by proposed alignment, checks tolerance. No LLM.
- **Inner loop**: agent calls `verify_tie` on its own proposals and self-corrects (different alignment, total vs. children, date offset) *before* bothering a human.
- **Outer loop**: candidates stream to the human as ready (not batched); human can `confirm`, `reject` (+reason), `redirect` ("match this against X instead"), or give a standing `hint` — any of which immediately re-triggers the agent on the rest of `pool` with updated state. No fixed number of passes.
- **Termination**: human can stop anytime; whatever's left in `pool` is a reportable open exception, not a failure.
- **Output**: `confirmed` ties + `audit_log`, meant as the substrate for later (deferred) categorization/JE/posting work.
- **Cross-case memory** (optional/later): confirmed ties and hints, keyed by a client's structural fingerprint, bias the agent's proposals on next period's upload for the same client.

Build order: (1) generalize `verify_tie` to accept arbitrary pairs, (2) Sheet Profiles, (3) agent inner loop tested standalone against `chua-a-2026-02`, (4) human action API (`confirm`/`reject`/`redirect`/`hint`), (5) audit log view.

## 8. Simulating the harness against the real Chua case

Walked a simulated run using the four real files (initially with abbreviated names S1–S4, then redone with full literal file/sheet/column names and real values after the user objected that the abbreviations were unreadable without the files open — see the descriptive per-file breakdown reproduced in §4 above).

Four proposals simulated:
1. Sales Summary `CASH` ↔ Cash In Hand `CASHIER (RM)` — matched exactly, every day.
2. Sales Summary card tenders ↔ Credit Card Reconciliation's `SUMMARY ` tab scheme rows (AMEX/DCARD/CCARD/TNG) — didn't resolve cleanly.
3. Sales Summary ↔ Sales Payment Analysis (cross-check) — initially failed due to the file's leading non-data rows.
4. Cash In Hand's `BANK IN (P)`/`PETTY CASH` and Sales Summary's `ONLINETRANSFER` — nothing to propose against (no bank statement uploaded in this case).

**User's critique of this first simulation: it was too easy, because the human resolved every problem the agent hit.** That doesn't test whether the *agent* can actually reason through ambiguity — it just tests whether a human patiently answers questions. This triggered the deepest investigation of the session (§9 below), which produced the diagnostic-toolkit design that's now the heart of `notes2.md`.

## 9. Forensic deep-dive: were proposals 2 and 3 real mismatches, or wrong cells?

User pushed for a precise answer: cell values genuinely differ, or the agent selected the wrong cells to compare? This required going back to raw fidelity data (`cases/chua-a-2026-02/p1/*/1_fidelity.json`), not just the cleaned projections.

**Proposal 3 (Sales Summary vs. Sales Payment Analysis) — proven 100% a parsing/structural failure.** Sales Payment Analysis's real data starts at row 4 (`"2/2/2026"`); rows 1–3 are `Printed On: 30/3/2026 2:08 PM`, a `Filters:` description, and a stray `(A6)` label. Once read from the correct row, Feb 2's CASH figure (151.40) matches Sales Summary exactly. Not a values disagreement at all — the naive first parse just wasn't looking at real data.

**Proposal 2 (card tenders vs. Credit Card Reconciliation) — a genuine mix of two different problems, found by tracing actual formulas:**
- The `SUMMARY ` tab's cell `A17` literally reads **"Feb-25"** (a likely typo — the case period is Feb 2026, and the neighboring cell `H16` correctly reads "Feb-26").
- Traced the formula chain into the `MBB MERCHANT STATEMENT` tab: row 703, column A, is labeled **"Mar-26"** — but `C703 = 1,478.60` is an *exact* match to Sales Payment Analysis's whole-month February AMEX total (1,478.60, 20 transactions, from its `"Business Dates"` total row). **This bank statement labels rows by posting/processing month, lagging the real sales month by about one month.** Found by taking the stray number `1,478.60` and searching for anywhere else in the case it appeared exactly — a reverse-lookup, not a forward comparison. This is a `LABEL_MISMATCH`, not a data disagreement, and not something a naive "compare by matching date labels" approach would ever catch — it requires trusting content over label.
- But the same row's `L703 = 29,678.20` (referenced by the sheet's own `J18` formula) does **not** cleanly equal any single Sales Summary card column or an obvious combination (Visa+Master = 27,993.80 — close but not exact; other combinations tried and discarded). This is a genuine, currently-unresolved **taxonomy/grouping gap** — the bank statement likely bundles terminals/card types differently than Sales Summary's own per-network columns, and that mapping isn't discoverable from the file alone.

Also directly answered: `E21` doesn't exist as a cell; `E13`, `E22`, `D5`, `D12`, `D21`, `A2`/`A8`/`A17`, `H16`, `C17:C20` are **all on one single tab**, `SUMMARY ` (note the trailing space in the literal sheet name), in `chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx` — three stacked date-blocks (Dec-25 rows 2–5, Jan-26 rows 8–13, Feb rows 16–22) on the same sheet, not separate tabs. Also flagged: `E22 = D5 − D21` reuses `D5` (the Dec-25 figure) as its left-hand side, same as `E13` does — there's no separate "Jan sales total" ever computed to compare against `D21`'s Feb settlement figure. Could be intentional or a copy-paste artifact in the client's own spreadsheet; left unresolved/flagged rather than guessed at.

## 10. The diagnostic toolkit and diagnosis taxonomy (current design, in `notes2.md` §4.5)

Given the forensic work above as a model of what the agent needs to be able to do *itself*, before ever asking a human, the harness design was revised to give the inner loop:

1. **Raw cell/formula access** — beyond the compact Sheet Profile, a tool to drop to actual cell addresses/formulas and recursively resolve cross-tab formula chains (this is what let the label-lag discovery happen at all).
2. **Reverse lookup**: given one stray value, search the whole case for anything else that equals it exactly or near-exactly (this is what found the `C703` = February AMEX total match).
3. **Working-hypothesis memory, scoped to one investigation** — once "this statement lags posting by ~1 month" is established, reuse it against the rest of `pool` automatically instead of rediscovering it per pattern.
4. **Falsification discipline** — actively try to disprove a match; only accept exact/justified-tolerance matches; report near-misses with the actual gap, never round up to a false positive.

And a **diagnosis taxonomy** that `verify_tie` returns on failure, instead of a flat `NO_MATCH`:
- **`STRUCTURAL_MISPARSE`** (wrong rows/headers selected — self-correct via raw-cell re-parse, never reaches human)
- **`LABEL_MISMATCH`** (content belongs to a different period/entity than its stated label — self-correct via reverse lookup, never reaches human)
- **`TAXONOMY_GAP`** (correctly read, correctly labeled, but no known category mapping reconciles — genuinely escalate, with a scoped question)
- **`GENUINE_VARIANCE`** (small, explainable gap — fee/lag — accept with explanation, lightweight human confirm)

Re-scored the four-proposal simulation against this taxonomy: proposal 3 = `STRUCTURAL_MISPARSE`, the row-703 label issue = `LABEL_MISMATCH`, the `L703` grouping = `TAXONOMY_GAP` (genuinely the only one of the four that should reach a human). This is written up as a worked example in `notes2.md` §8.

## 11. Current state of `notes/notes2.md`

Sections, as of the last commit (`b1f07b5`):
1. Motivation
2. What stays from the current pipeline (P1 unchanged, P2 kept + extended, P3 mostly removed, P4's verifier logic reused/generalized)
3. Design principle (LLM only in proposer roles; everything downstream deterministic/auditable)
4. Harness shape — the loop (4.1 Recon Session state, 4.2 Sheet Profiles, 4.3 Matching Agent, 4.4 `verify_tie` + diagnosis, 4.5 Inner loop incl. 4.5.1 diagnostic toolkit / 4.5.2 diagnosis taxonomy, 4.6 Outer loop, 4.7 Termination, 4.8 Output, 4.9 Cross-case memory)
5. Build order
6. Out of scope (categorization-derivation agent, JE Builder, Posting/integration layer — none designed in detail)
8. Worked example from `chua-a-2026-02` (the four proposals scored against the diagnosis taxonomy)
9. Open questions:
   - How much of P1's formula-text gap (`case_prep/formulas.py` is currently a no-op — P1 doesn't emit formula text yet) needs fixing before the verifier/agent can lean on `formula_edges.json` instead of label heuristics?
   - What confidence threshold, if any, should auto-confirm exact matches without a human click?
   - Should `hints` be free text in the agent's context, or a structured rules cache the agent must check before proposing?
   - Does the Recon Session reset per case/period, or persist and grow across a client's history?

## 12. Git / PR state

- Branch: `claude/human-loop-extraction-o4w787`, tracking `origin/claude/human-loop-extraction-o4w787`.
- Commits: `3f30da2` (initial `notes2.md`), `b1f07b5` (diagnostic toolkit + taxonomy + worked example revision).
- PR #5 opened from the Claude Code UI: https://github.com/shannonruxin/tax/pull/5 — future commits to this branch update it automatically, no new PR needed.
- No code has been changed in this session — everything so far is design work in `notes/notes2.md` and this summary. `verify_tie` generalization (build-order step 1) has not been started.

## 13. Natural next step

Per the build order in `notes2.md` §5: generalize `recon/ties.py`/`recon/planner.py` into a standalone `verify_tie` tool that accepts arbitrary `(pattern_a, pattern_b, dim_alignment)` triples instead of only the predefined `tie_catalogue` measure-prefix pairs. This was flagged repeatedly as the lowest-risk starting point since it reuses proven, existing code and unblocks everything else (Sheet Profiles, the agent's inner loop, the human action API). Not yet started.
