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

Generalizes `recon/ties.py` / `recon/planner.py`: given a candidate tie, sums both sides by the proposed dim alignment, compares within tolerance, returns `MATCHED` / `MATCHED_WITH_VARIANCE` / `NO_MATCH` plus the actual numbers. No LLM. The only structural change needed from today's code: decouple from the fixed `tie_catalogue`'s measure-prefix keying so it accepts arbitrary agent-proposed pairs instead of only predefined ones.

### 4.5 Inner loop — agent self-correction

The agent calls `verify_tie` on its own proposals before surfacing anything to a human. If a proposal fails, it tries again itself — different dim alignment, total row instead of children, date offset — up to some bound, or until it has a defensible candidate (or gives up and flags "needs human judgment" with its best guess and why it's unsure).

### 4.6 Outer loop — human feedback, streamed and continuous

Candidates stream to the human as they're ready, not batched at the end. For each, or unprompted at any time, the human can:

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

## 7. Open questions

- How much of P1's formula-text gap needs fixing before the verifier/agent can lean on `formula_edges.json` for parent/child detection, vs. relying on label heuristics as a stopgap?
- What's the right confidence threshold (if any) for auto-confirming exact matches without a human click, vs. always requiring a human touch?
- How should `hints` be represented — free text in the agent's context, or a structured rules cache the agent must check before proposing?
- Multi-period cases: does the Recon Session reset per period/case, or persist and grow across a client's history?
