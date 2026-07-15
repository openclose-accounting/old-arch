# Recon Agent Harness — Design Notes

Status: draft, for revision
Scope: reconciliation only. Categorization agent, journal entry builder, and posting/integration are explicitly deferred — see "Out of scope" at the bottom.

## 1. Motivation

Current pipeline is P1 (extract) → P2 (reformat) → P3 (categorize) → P4 (reconcile), in that order. Two problems drove this redesign:

- **Categorization burden**: asking a human (or an LLM guessing alone) to assign a GL category to every transaction, before anything is cross-checked, is heavy and error-prone.
- **Parent/child double counting**: a sheet can contain e.g. 100 line-item transactions that roll up into 1 total row. Categorizing both the total and its children into the same measure double-counts. Today this is only caught by label heuristics inside P3 (`_is_total()`), and the real arithmetic parent/child graph is built in P4 — after categorization already ran, too late to prevent the mistake.

Key insight from working through a real case (`chua-a-2026-02`, a restaurant on a POS system with Sales Summary, Sales Payment Analysis, Cash In Hand Report, and Credit Card Reconciliation sheets): **most categorization is a byproduct of reconciliation, not a prerequisite for it.** If you know a sheet's CASH tender ties to the cash book, and a sheet's card tender ties to the bank settlement, the GL category falls out of *which* tie matched — you don't need to categorize first to know what to reconcile.

Exception: source-only lines with no counterpart to reconcile against (e.g. a Sales Summary's own Net Sales / Discount / Service Charge / Tax split) still need direct labeling. That's out of scope for this doc — see bottom.

## 2. What stays from the current pipeline

- **P1 (extraction)** — unchanged.
- **P2 (case_prep)** — kept. Its outputs remain the substrate for recon:
  - `case_all_transactions.json` — flat transaction records with source coordinates and dims
  - `case_shape.json` — human-recognizable spreadsheet shape
  - `formula_edges.json` — intra-sheet parent/child links from actual spreadsheet formulas
  - **Known gap worth fixing**: `formula_edges.json` is currently a no-op because P1 doesn't emit formula text from source cells yet. Real formula edges would materially strengthen both the verifier (below) and total-vs-children detection.
- **P3 (categorization)** — mostly removed from the critical path for this phase. Its registry/measure vocabulary may still be useful later as a target taxonomy once we scope the categorization-derivation work.
- **P4 (reconciliation)** — its verifier logic (`ties.py`, `planner.py`) is the seed for the new Verifier component, but needs to stop being keyed on a pre-assigned `measure` and instead accept agent-proposed candidate pairs directly.

## 3. Design principle

The closer a component gets to being "true" (confirmed, actionable), the less LLM judgment it should carry and the more deterministic/auditable it should be. The agent proposes; nothing is confirmed without a code path that checks arithmetic, not vibes.

## 4. Harness shape: a loop, not a pipeline

Earlier drafts of this had matching happen once, get verified once, get reviewed by a human once — a fixed pipeline. That's the wrong shape: it means human feedback only helps *future* cases (via memory), not the case currently being worked. The corrected design uses one shared, mutable state object that the agent, the verifier, and the human all read and write together, across as many iterations as needed.

### 4.1 Recon Session (shared state)

- `pool` — patterns not yet disposed of
- `confirmed` — ties the human has accepted
- `rejected` — ties the human declined, with reason (so the agent doesn't repeat the mistake)
- `hints` — standing steering instructions from the human (e.g. "this client's card settlement lags one day, match with +1 day offset"; "ignore the Sales Payment Analysis sheet, it duplicates Sales Summary")
- `audit_log` — every proposal, verification result, and human action, in order

### 4.2 Sheet Profiles (new artifact on top of P2)

Compact per-pattern semantic summary — sheet name, column headers, row labels, date range, value magnitude stats, sample rows. The agent reasons over these, not raw cell dumps. Keeps proposals cheap and grounded in what's actually structurally present.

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

### 4.4 `verify_tie` (deterministic tool, generalized from existing code)

Generalizes `recon/ties.py` / `recon/planner.py`: given a candidate tie, sums both sides by the proposed dim alignment, compares within tolerance. No LLM. The only structural change needed from today's code: decouple from the fixed `tie_catalogue`'s measure-prefix keying so it accepts arbitrary agent-proposed pairs instead of only predefined ones.

Critically, on failure it does not just return `NO_MATCH` — it returns one of four diagnoses (see 4.5.2), because "no match" collapses several very different problems into one useless signal.

### 4.5 Inner loop — agent self-correction

The agent calls `verify_tie` on its own proposals before surfacing anything to a human. This needs to be a real diagnostic loop, not a retry-with-different-parameters loop — see the worked example in section 8, where solving a single reconciliation required dropping to raw formulas, cross-checking a stray number against every other total in the case, and noticing that a row's own label didn't match its content. None of that is "try a different dim_alignment." A design that only lets the agent retry alignment/grouping will escalate everything solvable to the human, defeating the point of the loop.

#### 4.5.1 Diagnostic toolkit the agent needs

- **Raw cell/formula access.** Sheet Profiles (4.2) are enough to *propose* a tie, but not enough to *diagnose* a failed one. The agent needs a tool to drop from the profile down to the underlying raw cells — actual addresses, formulas, and cross-tab references — and to recursively resolve formula chains across tabs (e.g. follow `='MBB MERCHANT STATEMENT'!C703` to the actual value and its own formula, if any).
- **Reverse lookup: "does this number match anything else in the case?"** Different from `verify_tie`, which checks two *proposed* sides against each other. This takes one stray value and searches every other pattern/total in the case for an exact or near-exact match. This is the move that resolves label/date mismatches — a row stamped with one period can be discovered to actually contain another period's numbers by matching its content, not trusting its label.
- **Working-hypothesis memory, scoped to one investigation.** Once the agent establishes something like "this bank statement labels rows by posting month, lagging the actual sales month by ~1 month," that inference should be reused automatically against the rest of the pool, not rediscovered from scratch each time it hits the same pattern.
- **Falsification discipline.** The agent must actively try to disprove its own match, not confirm it. A candidate only counts as matched if it's exact or within an explicit, justified tolerance — near-misses get reported as a `TAXONOMY_GAP` with the actual gap amount, never rounded up into a false positive. A confidently wrong match is worse than an honest escalation, because it produces a wrong journal entry downstream instead of a question.

#### 4.5.2 Diagnosis taxonomy (what `verify_tie` failure actually means)

- **`STRUCTURAL_MISPARSE`** — signal: result is mostly null/text where numbers were expected. Response: re-parse with a different header/row offset using the raw-cell tool; this never needs to reach a human.
- **`LABEL_MISMATCH`** — signal: content lines up with a *different* period/entity than its stated label. Response: run the reverse-lookup tool against neighboring rows/periods instead of trusting the label; also never needs to reach a human once found.
- **`TAXONOMY_GAP`** — signal: cells are read correctly, labels are trustworthy, but no combination of known categories reconciles after reasonable attempts. This is the one genuinely irreducible case — escalate to the human, but with a scoped question ("what does DCARD map to?"), not a vague "these don't match."
- **`GENUINE_VARIANCE`** — signal: everything above checks out, the gap is small and consistent with a plausible, explainable cause (fee %, known lag). Response: accept with the explanation attached, surface for a lightweight human confirm rather than treating it as unresolved.

### 4.6 Outer loop — human feedback, streamed and continuous

Only what survives the inner loop reaches the human: `TAXONOMY_GAP` items as scoped questions, and `GENUINE_VARIANCE` items as lightweight confirms. `STRUCTURAL_MISPARSE` and `LABEL_MISMATCH` should already be resolved by 4.5.1's toolkit before anything streams out — if either of those is regularly reaching the human in practice, that's a signal the inner loop's toolkit is under-equipped, not that the case is unusually hard. Candidates stream to the human as they're ready, not batched at the end. For each, or unprompted at any time, the human can:

- **confirm** → moves to `confirmed`
- **reject** (+ optional reason) → moves to `rejected`
- **redirect** — "match this against the merchant statement instead" → new proposal target for the agent
- **hint** — a standing instruction, not tied to one candidate → appended to `hints`, applies going forward

After any human action, the agent is re-invoked on the still-open part of `pool`, with updated `rejected`/`hints` in context. No fixed number of passes — it keeps narrowing until the human is satisfied or stops.

### 4.7 Termination

Human can stop the session at any point. Whatever remains in `pool` becomes a reportable open exception, not a failure state — same as today's P4 exception concept.

### 4.8 Output

`confirmed` ties + full `audit_log`. This becomes the substrate for categorization-derivation / JE-building / posting work later (all deferred, not designed here).

### 4.9 Cross-case memory (later, optional)

Confirmed/rejected ties and hints, keyed by a client's structural fingerprint (sheet-name pattern + headers), bias the agent's proposals on the next period's upload for the same client — this is where "it learns your preference over time" actually lives.

## 5. Build order

1. **`verify_tie` as a standalone tool** — generalize `ties.py`/`planner.py` to take arbitrary `(pattern_a, pattern_b, dim_alignment)` instead of only catalogue-defined measure pairs. Lowest risk, reuses proven code, unblocks everything else.
2. **Sheet Profiles** — needed before the agent can propose anything grounded.
3. **Agent inner loop, tested standalone** — run propose→verify→self-correct against a known case (`chua-a-2026-02`) and check output against matches we can already eyeball as correct (e.g. Feb 1 CASH tender = 280.20 matches Cash In Hand's CASHIER (RM) for Feb 1 exactly). No human loop yet at this stage.
4. **Human action API** — four verbs (`confirm`, `reject`, `redirect`, `hint`) that mutate Recon Session state and re-trigger the agent on the affected slice of `pool`. Simple polling for new candidates is enough before building live streaming.
5. **Audit log view** — mostly a read-only rendering of `audit_log`; useful for debugging the agent and as the accountant's paper trail.

## 6. Out of scope (deferred, not designed in this doc)

- **Categorization-derivation agent** — deriving GL category from confirmed tie `relationship_type`, plus a lightweight labeler for source-only lines with no counterpart (Sales Summary's Net Sales / Discount / Service Charge / Tax).
- **Journal Entry Builder** — deterministic, template-driven, chart-of-accounts-mapped, hard debits=credits check.
- **Posting/integration layer** — pushing JEs to Xero/QuickBooks/AutoCount, always human-gated, idempotent.

## 8. Worked example (from `chua-a-2026-02`, grounds sections 4.5.1/4.5.2)

Four real proposals from a dry-run against this case, showing why the diagnosis taxonomy matters:

1. **Sales Summary `CASH` ↔ Cash In Hand `CASHIER (RM)`, matched by date.** Verifies exactly, every day (Feb 1: 280.20 = 280.20; Feb 2: 151.40 = 151.40). Clean `MATCHED`, no diagnostic work needed — the baseline case.
2. **Sales Summary ↔ Sales Payment Analysis, same-source cross-check.** First attempt fails because the file's real data doesn't start at row 1 — the first rows are `Printed On: 30/3/2026 2:08 PM` and a `Filters: (...)` description, not dates. This is pure `STRUCTURAL_MISPARSE`: once parsed from the correct row, Feb 2's CASH figure (151.40) matches Sales Summary exactly. Never should have reached a human.
3. **Credit Card Reconciliation, `SUMMARY ` tab, row 703 in `MBB MERCHANT STATEMENT`** (referenced by formula from the sheet's Feb block). Column A labels this row "Mar-26" — but `C703 = 1,478.60` is an exact match to Sales Payment Analysis's whole-month AMEX total for **February** (1,478.60, 20 transactions). The bank statement labels rows by posting/processing month, not sales month, lagging by about one month. Found via the reverse-lookup tool (4.5.1), classified `LABEL_MISMATCH` — resolved without a human, by trusting the content match over the stated label.
4. **Same row, column `L703 = 29,678.20`**, referenced by the sheet's own `J18` formula. No combination of Sales Summary's per-network February totals reproduces this exactly — Visa+Master (27,993.80) is close but not equal, and no other combination lands on it either. This is a genuine `TAXONOMY_GAP`: the bank statement likely bundles terminals/card types differently than Sales Summary's own columns, and that mapping isn't discoverable from the file alone. This is the one case that should actually reach the accountant, with a scoped question ("does L703 correspond to a specific network, or a bundle — and which ones?") rather than a vague "these don't match."

Net: of four proposals, only #4 warranted human attention under the diagnosis taxonomy. The earlier version of this simulation (before the taxonomy existed) surfaced all of them to the human, which is the flaw this section exists to fix.

## 9. Open questions

- How much of P1's formula-text gap needs fixing before the verifier/agent can lean on `formula_edges.json` for parent/child detection, vs. relying on label heuristics as a stopgap?
- What's the right confidence threshold (if any) for auto-confirming exact matches without a human click, vs. always requiring a human touch?
- How should `hints` be represented — free text in the agent's context, or a structured rules cache the agent must check before proposing?
- Multi-period cases: does the Recon Session reset per period/case, or persist and grow across a client's history?
