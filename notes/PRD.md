# PRD — OpenClose reconciliation: what must remain true

Status: starter draft, 2026-09-18. Owner: Shannon.

This document lists what must stay true about the product no matter how the code changes. The
design docs say *how* the system works: `recon-crux.md` covers the matching mechanism,
`add-orch/reAct.md` the loops, and `add-orch/database.md` the records. This one says what the
product owes the user, and what no fix, refactor or new feature is allowed to break.

**How to use it.**

- Every rule has an id (`PR-3`, `RUL-4`, ...). The ids belong to this document. They do not share a
  numbering with `reAct.md`'s `R-nn` or `routing.md`'s `T-nn`.
- Section 2, the product principles, outranks everything after it. Each component rule in sections
  3–13 should trace back to a principle.
- When code breaks a rule, the break goes in section 15 (known violations), 🚩-flagged and dated,
  and gets a regression test named after the rule (`TST-1`).
- If a design doc and this PRD disagree, raise it and let the user decide. Don't settle it quietly in
  code. Section 16 lists the disagreements already known.
- Changing a rule is a product decision, not a refactor.

> **Legend.** ✅ = holds today, as far as the 2026-09-17 diagnosis checked · 🚩 = violated today,
> see § 15 · ⏳ = not built yet · ❓ = open decision, see § 16.

---

## 1 · The product

### 1.1 · What it is

OpenClose reconciles an accountant's client files against each other and produces a result the
accountant can sign off on and cite later.

An accountant opens a **case** (one client, one period) and uploads the client's workbooks: bank
statements, invoice registers, cash books, stock sheets. The system then:

1. **Reads** every workbook into transaction rows. Each row keeps a pointer to the source cell it
   came from, and code copies the values, not a model.
2. **Proposes** which files reconcile against which, and how. The proposal is a *relationship* with
   *params*: which column plays which role in each file, and how much difference is tolerable.
3. **Waits for the accountant to approve** the proposal. Nothing runs on an unapproved relationship.
4. **Matches deterministically** everything code can match without judgement (Phases 1–2).
5. **Asks a model** to propose matches for what is left (Phase 3). Code checks every proposal before
   writing it, and every one goes back to the accountant for review.
6. **Reports** a verdict per relationship, computed by code: matched, matched with explanations,
   genuine variance, parked on review, or invalid.

The accountant talks to it through a chat, with a workspace of cards: plan approval, match review
and questions. Every card writes a turn, and every turn goes through the database first.

### 1.2 · Who it is for

Accountants and bookkeepers serving small and mid-sized businesses. Their clients hand over
spreadsheets in whatever shape they keep them, and the accountant has to make those files agree, or
show exactly where and why they don't.

### 1.3 · Use cases it must handle

The engine is one engine. Each domain below is a different set of params, not a different pipeline
(`PR-2`).

| Domain | Reconciles | Declared roles (example) |
|---|---|---|
| Classic transactions | bank statement ⇄ invoices / ledger | amount summed; currency a wall; date within N days; counterparty by name |
| Stock movements | goods received ⇄ supplier invoices | qty summed; sku + uom walls; date within N days; supplier by name |
| Stock balances | system count ⇄ physical count | qty summed; sku + location walls; **no date, no name** |

Shapes the matching has to cope with, from `recon-crux.md` § 1–2:

| Shape | Example |
|---|---|
| Timing | invoice on the 1st, bank on the 3rd; settlement lag T+2 |
| Rounding | 75.55 ⇄ 75.56 |
| Split / merge | one deposit of 500 = receipts of 485 + 15; 2 invoices settled by 3 payments |
| Fee as a row | 500 = 485 + a 15 fee line |
| Grain | 30 daily rows ⇄ 1 monthly row |
| Duplicates | several 9.99 subscription rows on one side |
| Cut-off | a payment in the period, cleared 2 days after period end |
| Zero / near-zero | 0.00 lines, sub-cent residues |
| Mixed signs | refunds and credit notes as negatives |

Deliberately out of scope for now (`recon-crux.md` § 7): currency conversion, a fee deducted with no
fee row on either side, and pinpointing *which* of N identical rows is the one without a partner. In
each case the system must still say what it could not do (`PR-11`).

### 1.4 · What "reliable" means

The whole product is a promise of reliability. Concretely:

1. **Reproducible.** Six months later, anyone can take a match, re-read the source rows, redo the
   sum and get the same numbers.
2. **Visible judgement.** Every match that took judgement was shown to a person and accepted.
   Nothing judgement-based passes unseen.
3. **Honest.** "These 7 rows don't reconcile" is a complete, first-class answer. The system is never
   pushed to force a match to look finished.
4. **Durable decisions.** What the accountant decided (approved, accepted, rejected) stays decided
   through every re-run.
5. **Always answers.** Every message gets a reply, even when the reply is "this failed, and here is
   why". Nothing hangs, loops or goes silent.

### 1.5 · Non-goals

- Transaction categorisation and posting. That is a separate stage.
- Deciding for the accountant. The system proposes and the accountant disposes.
- Auto-applying anything the accountant has not approved: params, matches, waivers.
- Scoring its own confidence as evidence of correctness (`PR-12`).

### 1.6 · Vocabulary

| Term | Meaning |
|---|---|
| case | one client, one period (`case_metadata.period_start`..`period_end`) |
| transaction / row | one source row of a table p1 found, in `case_all_transactions` |
| relationship | which files on the left (lhs) reconcile against which on the right (rhs), plus approved params (`file_relationship`) |
| params | the Phase 0 block: each field's role, deltas, space bounds, batch size |
| run | one pass of grouping and Phases 1–3 over one relationship |
| match | one `recon_data` entry and its `recon_data_members` |
| strike | how many times a row has been offered to Phase 3 (at most 3) |
| space | the other-side rows a row may be compared with at its current strike |
| with-duplicates-group | rows on one side that nothing declared can tell apart |
| verdict | the relationship's result, computed by code and never stored |

---

## 2 · Product principles

These are the philosophy. The component sections implement them. If a component rule and a principle
seem to conflict, the principle wins and the conflict goes to § 16.

### PR-1 · No variable is the independent variable

**The engine has no privileged axis.** Every field is a *role* the accountant approves for one
relationship: summed and compared, a wall, compared within a delta, compared by name, or shown only.
No field is built into the engine as the key everything else hangs off, and that includes date.

- **Only walls are hard.** A `match-exactly` field is a hard boundary, and only because the
  accountant declared it for this relationship. Every other field is soft: it narrows, ranks or
  supports a match, but its absence never makes a row ineligible.
- **Date is soft.** It is one `match-within-delta` field among others. A relationship with no date
  (stock balances) must be fully reconcilable. So must a row whose date is blank or unreadable: it is
  less evidenced, not excluded.
- **Every declared field can tell rows apart.** When two rows differ on any declared field, the
  engine must be able to distinguish them. Amount is not the only thing that makes a row itself.
- **Order is a convenience, not a meaning.** Sorting batches by date to keep a prompt stable is fine.
  A result that changes because of that ordering is a bug (`PR-9`).
- **Code reads roles, never field names.** No code path may require a field called `date`, `name`
  or `currency`. The one exception is the `sum-and-compare` field, because it *is* the quantity being
  reconciled.

Why: accountants reconcile on whatever the files actually share. A bank feed and a stock count have
nothing in common except the thing being counted. Once the engine assumes one axis, every file
without it becomes a special case, and special cases are where reconciliations quietly go wrong.

🚩 Violated today. See § 15: `V-08` (Phase 3 refuses relationships without a date), `V-09` (Phase 1
treats amount as the only thing that tells rows apart), and `V-10` (space refuses rows without a
date).

### PR-2 · One engine, many domains

A new domain is a new set of params, never a new code path. Grain is handled by `sum-grouped-by`, not
by a new phase, and stock balances are handled by params, not a second pipeline (`recon-crux.md`
Phase 0, "Same params, three domains").

### PR-3 · The model chooses; code counts and judges

- A model may choose *which rows* go together, and *which files* to propose reconciling.
- A model never computes a sum, never writes `arithmetic_done`, never decides whether a match is
  valid, never writes a verdict, and never decides that a task is complete. It stops, and code
  decides whether the stop was earned.
- The orchestrator never touches a number at all (`reAct.md` § 14).

The only error left for a model to make is a wrong choice, and `PR-4` makes wrong choices visible.

### PR-4 · Every claim is falsifiable

A model's match must carry claims that code can check against the data:

- the totals agree within the approved tolerance;
- the evidence field genuinely differs between the chosen rows and the runner-up;
- the runner-up exists and was actually shown to it.

A reason that fails an equality test is refused, never softened (`recon-crux.md` § 5, level 2).

### PR-5 · "Doesn't reconcile" is an answer

Gates judge whether the work is *sound*, not whether the files *agree*. Twenty-three unmatched rows,
honestly reported, is a pass. Nothing in the system may reward forcing a match or penalise reporting
a gap. Otherwise grinding becomes the winning strategy (`reAct.md` R-97).

### PR-6 · When unsure, leave it unmatched and say so

An unmatched row that is flagged for a human is always better than a guessed pair. Ambiguity is
surfaced, never resolved by position, coin flip or first-come-first-served.

### PR-7 · The accountant outranks every agent, permanently

- Params are approved before use and never auto-applied.
- A match the accountant accepted, or made themselves, cannot be undone by any agent.
- A pair the accountant rejected is never proposed or written again by *any* layer: Phase 2, Phase 3
  or anything added later.
- These hold across runs, tasks, sessions and re-runs, not only within the run where the decision
  was made.

### PR-8 · Every number traces to a source cell, and no model transcribes values

"AI gives coordinates, code copies values. These never cross" (`p1-spec.md` trust boundary). "A
message carries references. Code resolves them" (`assembler.md`). A number that reaches the
accountant came from a cell by code, and its path back to that cell is recorded.

### PR-9 · Same inputs, same result

Code phases are deterministic and order-independent. Matching decisions made by a model run at
temperature 0, over rows in a deterministic order, and every call is stored well enough to be
replayed and diffed.

### PR-10 · Nothing is lost

Decisions are recorded, not overwritten. History is append-only: an undone match keeps its row with
`status: undone`, and a rejection keeps its `rejected_pairs` entry. Nothing is hard-deleted except
where the design says so. No agent can make its own work disappear.

### PR-11 · It always answers, and answers honestly

- Every loop has a fuse, and the fuse counts model calls, not just tool calls.
- Every failure reaches the accountant as a failure, with a reason they can act on: not silence, not
  "Error", not an endless retry.
- Partial coverage is reported as partial: a file that could not be read, a relationship that could
  not run, a combination search that was cut short.
- "Fail loud" (`p1-spec.md` § 5): nothing is silently skipped.

### PR-12 · Trust is measured, not claimed

A model's self-reported confidence is not evidence. What counts is what is measured: the replay flip
rate, the runner-up margin, and the rate of human rejections (`recon-crux.md` § 5, level 3).

### PR-13 · The orchestrator answers; it never investigates a case itself

The orchestrator exists for one reason: to turn the accountant's question into an answer. It is a
router, not an analyst. The moment its reasoning needs to know something about the reconciliation
itself — what relationships exist, whether a file is structured, what an exception actually contains,
whether a reconciliation is even possible — that is a recon question, and the orchestrator's only
correct move is to decompose it into a gap and `assign_task` it to agent-recon. Its own read tools
exist so it knows *what to ask agent-recon* and *how to phrase the answer it gets back* — never to do
agent-recon's job for it by reading files and relationships to a conclusion on its own.

Why: `PR-3` already says the orchestrator never touches a number; this is the same rule one level up —
it never touches the *investigation* either. An orchestrator that profiles files and reasons about
match feasibility itself duplicates agent-recon's job with none of its guarantees: no gate, no
`recon_agent_submitTo_orch`, no verdict, and an answer built on the model's own read of the data rather
than a checked one (`ORC-2`, `AGT-1`).

🚩 Violated today. See § 15 `V-19`.

---

## 3 · Ingestion — workbooks into rows

p1 (`backend/services/p1-sheet-extractor`) → `backend/pipeline/rows.py` → `case_all_transactions`,
plus `file_profiles`.

- **ING-1 · Code copies values; a model only points.** p1's model finds tables and gives cell
  coordinates, and code reads the cells. No model output is ever used as a value. (`PR-8`) ✅
- **ING-2 · Every row carries its provenance:** `file_id`, `sheet` and `source_row`, with every value
  traceable to a cell. (`PR-8`) ✅
- **ING-3 · Rows are a literal copy of the source.** No subtotal filtering, no invented rows, no
  merged rows. Only hidden rows and completely empty rows are skipped. Keeping a total row out of a
  match is the matching layer's job, not ingestion's (`rows.py` docstring). ✅
- **ING-4 · Transaction ids are stable and unique.** A collision stops the build (`RowBuildError`)
  and never merges two rows. ✅
- **ING-5 · Values are normalised once, before any phase reads them.** Dates become ISO strings and
  numbers become something parseable. A value that can't be read becomes `None`, visibly, and is
  never guessed.
- **ING-6 · A file that fails to profile is reported, not dropped.** The failure is written as a
  durable note, and later tasks see it without having to rediscover it. (`PR-11`) ✅
- **ING-7 · A changed file is re-profiled** (checked by content hash) before anything reads its rows
  again.

The 2026-09-17 diagnosis did not exercise ingestion.

---

## 4 · Relationships and params (Phase 0)

`value_recon/phase0.py`, `value_recon/params.py`, and the `file_relationship_j_params` domain in
`001_init.sql`.

- **REL-1 · Proposed by an agent, approved by the accountant, never auto-applied.** Nothing
  (`run-rules`, `start-batches`) runs on a relationship without a confirmed plan entry. A wrong column
  in `sum-and-compare` makes every number downstream wrong in a way nothing downstream can detect.
  That is why this gate is human. (`PR-7`) ✅
- **REL-2 · Approved params never change under a relationship.** A change means a new proposal and a
  new approval. The gate must be able to prove that the params a run used are the ones that were
  approved. 🚩 `V-14`: the check exists, but it compares the params with themselves.
- **REL-3 · Setup errors are caught at proposal time.** Every field that takes part in matching maps
  to a real column in every file on both sides, checked against the files' actual headers before the
  proposal can reach the accountant. A missing mapping is a setup error, not a matching failure
  later. ❓ `Q-5`: `show-only` is currently held to the same rule, although nothing matches on it.
- **REL-4 · Every list is closed.** Values outside `relationship_type`, `delta-type`, `reason`,
  `evidence`, `confidence` or any params enum are refused, never coerced (`reAct.md` R-107). ✅
- **REL-5 · A relationship the system accepts is one it can finish.** If a set of params passes
  validation, the pipeline must be able to take it to a gated, finished run. Accepting a
  relationship that can never complete is a broken promise to the accountant. 🚩 `V-08`: params
  without a date field are accepted, and Phase 3 then refuses them forever.
- **REL-6 · Every proposal reaches the accountant.** A proposal is never silently absorbed into
  another, unrelated open question. 🚩 `V-17` (minor, recovers on the next task).
- **REL-7 · Params describe roles, not a schema of expected field names** (`PR-1`). A field is named
  by the relationship, not by the engine.

---

## 5 · Grouping and duplicates (`sum-grouped-by`, Phase 1)

`value_recon/rules.py` (`_apply_grouping`, `_mark_duplicates`).

- **DUP-1 · Grouping and summing are one operation.** A grouped row carries every member, sums them
  in code, and its match records every transaction in it. ✅
- **DUP-2 · Changing grain needs no new phase.** Day ⇄ month runs through Phases 1–3 unchanged.
  (`PR-2`) 🚩 `V-04`: month-level grouping crashes.
- **DUP-3 · Dates compare at the coarsest grain involved.** A month-level row matches its month, and
  day ranges apply only to rows that are not grouped. ✅ as written; untested because of `V-04`.
- **DUP-4 · Rows are "duplicates" only when nothing declared tells them apart.** A
  with-duplicates-group is for genuinely indistinguishable rows. Two 99.00 rows that are three months
  apart with different counterparties are not duplicates. (`PR-1`) 🚩 `V-09`, ❓ `Q-1`: this
  conflicts with `recon-crux.md` Phase 1 as written.
- **DUP-5 · A with-duplicates-group is never split by guessing.** It is resolved by a declared field
  that discriminates, by the accountant, or left unmatched *with a flag the accountant sees*.
  `recon-crux.md` § 7.1 promises: "it will flag that there is one that doesnt have a match."
  (`PR-6`) 🚩 `V-15`: 20 identical rows against 19 retire silently, and nothing is flagged.
- **DUP-6 · Zero and near-zero amounts are an explicit, excluded class, not a tolerance.** They are
  reported as their own category and never fed into subset-sum searches (`recon-crux.md` § 2.2).
  🚩 `V-02`, ❓ `Q-4`.
- **DUP-7 · Mixed-sign pools are searched in tighter blocks than same-sign pools**, because far more
  combinations reach any target (`recon-crux.md` § 2.3). ⏳

---

## 6 · Deterministic matching (Phase 2, `run-rules`)

`value_recon/rules.py` (`_candidates`, `run_rules`).

- **RUL-1 · Order-independent.** Every row's candidates are counted before anything is matched, so
  any input order gives the same matches. (`PR-9`) ✅
- **RUL-2 · Only a mutual single candidate is matched.** If two rows want the same partner, neither
  is matched and both go to Phase 3. There is never a tie-break. (`PR-6`) ✅
- **RUL-3 · Phase 2 is the strict layer.** A candidate satisfies every declared wall and every
  declared delta. If a declared field can't be checked on a row (a blank value), Phase 2 does not
  match that row, and the row goes on to Phase 3 rather than being dropped. ✅
- **RUL-4 · Phase 2 respects every human decision.** It never re-creates a pair on
  `rejected_pairs`, and it never touches a live match (accepted, human-made or otherwise).
  (`PR-7`) 🚩 `V-03`: a rejected pair is re-matched on the next `run-rules` as a `system` match, with
  no review.
- **RUL-5 · Phase 2 matches are attributable and spot-checked.** They are written `by_entity:
  system`, carry arithmetic computed by code, and a sample (2–5%) goes to human review to catch drift
  (`recon-crux.md` § 5). ⏳ sample review not built.
- **RUL-6 · Phase 2 resolves everything that is unambiguous on its declared fields.** Sending an
  unambiguous pair to a model is a reliability and cost failure, not a neutral hand-off. 🚩 `V-09`:
  at 40% recurring amounts, Phase 2 left 164 of 400 rows for the model even though every pair was
  unique on date and name.

---

## 7 · Model-assisted matching (Phase 3: batches, space, combinations)

`value_recon/batches.py`, `batch_tools.py`, `space.py`, `combos.py`, `prompts.py`.

### 7.1 · What the model may see and do

- **BAT-1 · The model can only cite what it was shown.** Every id in a match or runner-up was in
  this batch: in the batch rows, the combinations, or the results of `plusminus-range`. (`PR-4`) ✅
- **BAT-2 · Every refusal check applies to every id in the match,** whichever way that id reached the
  model. No check is skipped because an id came from a combination or from `plusminus-range` rather
  than from the batch rows. 🚩 `V-07`: the date-range check does nothing when no matched id is a
  batch row.
- **BAT-3 · Each transaction appears in a match at most once.** Totals are computed over distinct
  members, so an id cannot be counted twice. 🚩 `V-06`.
- **BAT-4 · Evidence must genuinely separate the choice from the runner-up**, and the runner-up must
  have a value for the field named. An evidence claim that can't be checked is refused, not waved
  through. ✅ for identical rows. 🚩 minor: the check passes vacuously when the runner-up has no
  value for the field.
- **BAT-5 · The batch prompt tells the model to leave rows unmatched rather than guess,** and gives
  it `flag-ambiguous` as the honest exit. (`PR-6`) ✅

### 7.2 · Space

- **BAT-6 · Space is bounded, widens only by strike, and walls never widen.** At strike 1, 2 and 3
  the day range and nearest-N grow according to the approved params. `match-exactly` stays absolute.
  ✅
- **BAT-7 · Space is defined over declared roles, not over date alone.** A row with no date, or a
  relationship with no date field, still has a space: the rows that pass its walls, ranked by the
  soft fields it does have. (`PR-1`) 🚩 `V-10`, ❓ `Q-3`.

### 7.3 · Termination and cost

- **BAT-8 · Every run ends.** Each row is offered at most three times, and an undone pair can't be
  remade in the same run. ✅ at the row level.
- **BAT-9 · Every model loop is bounded by a count of model calls,** not just tool calls. A model
  that keeps emitting tool calls with no text must still hit a ceiling. (`PR-11`) 🚩 `V-01`: the
  batch loop is `while True`, and the nudge path never uses up the budget.
- **BAT-10 · The combination pre-search degrades; it never dies.** If a search grows too large, that
  one row's combinations are dropped and reported, and the run continues. Pre-search time is
  bounded, and cost grows with the data, not with the data's regularity. 🚩 `V-02` (raises and
  strands the run), `V-16` (38.6 s on 60 rows a side of round amounts).
- **BAT-11 · An interrupted run is resumable or cleanly failed, never stranded.** A crash mid-Phase
  3 must not leave a run that `start-batches` refuses and that the gate can't pass. 🚩 `V-05`.

### 7.4 · Reproducibility

- **BAT-12 · Each batch gets a fresh, reproducible context.** Temperature 0, rows sorted
  deterministically, and every call stored in `llm_calls` with its relationship, run and batch.
  (`PR-9`) ✅

---

## 8 · The match record and its arithmetic

`recon_data`, `recon_data_members`, `rejected_pairs`. Written only through `store/recon_repo.py`.

- **MAT-1 · A match is written in full by code.** The model supplies its choices: members, reason,
  evidence, confidence, runner-up and note. Code supplies everything else: `arithmetic_done`,
  `review`, `run`, `by_entity` and `created_at`. (`PR-3`) ✅
- **MAT-2 · Arithmetic is done in `Decimal`, from the source rows.** `delta = lhs_total − rhs_total`,
  signed. Stored numbers must reproduce the recomputed ones exactly. ❓ `Q-9`: `arithmetic_done` is
  stored as floats, and the gate re-sums with a 0.01 tolerance.
- **MAT-3 · Rounding is the only difference a match may carry.** A fee is a row in the group, not a
  reason to widen tolerance. `exact` means delta is 0. Every other reason means delta is within
  `delta-range`. ✅
- **MAT-4 · A transaction is in at most one live match per relationship.** The database enforces this
  (a unique key on live members) and the gate confirms it. ✅
- **MAT-5 · Unmatched is a query, not a record:** the relationship's rows minus its live members.
  Nothing writes an "unmatched" row, so nothing can drift out of step with the matches. ✅
- **MAT-6 · Matches are durable, not owned by a run.** A later run starts from the live matches and
  works only on unmatched rows. ✅
- **MAT-7 · Undo changes status; reject records the pair.** An undone match stays in history with
  `status: undone`. A rejected match's pair stays on `rejected_pairs`, together with the user who
  rejected it. (`PR-10`) ✅

---

## 9 · Gates and the verdict

The three gates are `value_recon/gate.py` (recon-job), `harness/agents/recon_adapter.py`
(agent-recon) and `harness/orch/gate.py` (orch). The verdict is `value_recon/verdict.py`.

- **GAT-1 · Only code produces a verdict or a pass/fail, at every level.** No gate is a model, and no
  gate re-runs the model: asking the same model again is not an independent check. (`PR-3`) ✅
- **GAT-2 · Gates judge soundness, not agreement.** A relationship reported open, with its reasons,
  passes (`reAct.md` R-97). (`PR-5`) ✅ in design.
- **GAT-3 · The recon-job gate re-derives everything from source rows:** schema, re-sum, reason
  signature, evidence, one live match per row, conservation of totals, and params as approved.
  🚩 `V-14`: the params check does nothing.
- **GAT-4 · Every run that starts ends with a gate result.** That includes runs that need no Phase
  3, runs over relationships with no date field, and runs that were interrupted. A run with no gate
  result is a stranded run. 🚩 `V-05`, `V-08`, `V-11`: only `start-batches` ever closes a run.
- **GAT-5 · A gate never fails a correct reconciliation.** Repeating a harmless call (a second
  `run-rules`) or matching a genuine cut-off item across the period edge must not turn a sound
  result into a failure. (`PR-5`) 🚩 `V-11`, `V-12`, ❓ `Q-2`.
- **GAT-6 · The verdict is computed, never stored,** and follows a fixed precedence:
  `INVALID_OUTCOME` > `PARKED` > `GENUINE_VARIANCE` > `MATCHED_WITH_EXPLANATIONS` > `MATCHED`. ✅
- **GAT-7 · "Blocked" is not "failed."** A task waiting on the accountant reports a pass with
  `blocked_on`, so the orchestrator does not re-plan work that is only waiting (`reAct.md` R-98). ✅
- **GAT-8 · A failure travels up with its reasons,** all the way to what the accountant reads.
  (`PR-11`) ✅

---

## 10 · Human review

The match-review and plan-approval cards (`harness/orch/run.py` `_handle_event_turn`), plus
`recon_repo.accept_match` / `reject_match`.

- **REV-1 · Every model-made match waits for the accountant.** It is written `review: pending`, and
  the relationship is `PARKED` until the accountant decides. ✅
- **REV-2 · Accepting is final as far as agents are concerned.** `undo-match` refuses accepted and
  human-made matches, and re-runs leave them alone. (`PR-7`) ✅
- **REV-3 · Rejecting is final against every layer:** Phase 2, Phase 3 and anything added later.
  (`PR-7`) 🚩 `V-03`.
- **REV-4 · Answers are the accountant's own words, recorded verbatim** with who answered and when.
  An approval carries an explicit verdict (`approved` / `amended`), and presence alone is never read
  as a yes. ✅
- **REV-5 · Ambiguity reaches the accountant as a flag.** Resolving a flag is a human act.
  (`PR-6`) ✅ tool exists. 🚩 `V-15`: nothing guarantees a flag gets raised.
- **REV-6 · After a review changes a relationship, the relationship shows that it needs a re-run.**
  It must not show a final-looking verdict. Observed in code reading, not simulated: after a reject,
  the plan phase is advanced to `open_exception` from `GENUINE_VARIANCE`.
- **REV-7 · The accountant is asked one question per card, one card at a time** (`reAct.md` § 10.5).
  ✅ in design.

---

## 11 · The agent-recon task loop

`harness/agents/agent_recon.py` and `recon_adapter.py`.

- **AGT-1 · THINK is the only model call, and the model never declares completion.** It stops
  calling tools, and code decides whether stopping was earned (`reAct.md` R-95). ✅
- **AGT-2 · Every tool call comes with a stated reason** (`reAct.md` R-21). ✅
- **AGT-3 · OBSERVE is rebuilt by code after every write,** so the model never acts on stale state
  (`reAct.md` R-94). ✅
- **AGT-4 · Repeating a write is safe.** Calling `run-rules` or `start-batches` twice either does
  nothing or refuses with a reason. It never leaves the task unable to pass. 🚩 `V-11`.
- **AGT-5 · Every relationship the system accepted has a path through the decision tree** that ends
  in a passed gate or an honestly blocked one. A relationship with no such path is a dead end the
  accountant can't see. 🚩 `V-08`.
- **AGT-6 · Budgets are fuses.** Using one up is reported upward as budget exhausted. It is never a
  crash, and never a silent stop.
- **AGT-7 · Gaps in coverage are reported.** A file with nothing to compare against, or one that
  could not be profiled, is recorded (`missing_document`, append-note) and not passed over.
  (`PR-11`) ✅ in prompt, but nothing enforces it.
- **AGT-8 · Agent-recon never speaks to the accountant.** Its questions go through the orchestrator,
  and its results go through the store. ✅

---

## 12 · Orchestrator, turns and the worker

`harness/orch/run.py`, `loop.py`, `gate.py`, `closeout.py` and `worker.py`.

- **ORC-1 · The database comes first.** A turn is written before any work happens, and the work is
  started with the turn's id, never its text (`reAct.md` § 2). ✅
- **ORC-2 · The orchestrator never touches a number.** It breaks the work down and routes it. (`PR-3`)
  ✅
- **ORC-3 · Every way a turn can end produces a reply,** including exceptions. A turn that dies
  without a reply leaves the accountant looking at a message that was never answered. (`PR-11`)
  🚩 `V-05`: an LLM error in agent-recon escapes `trigger`.
- **ORC-4 · Delivery is at-least-once and safe, and retries are bounded.** A resumed turn continues
  its thread and does not duplicate it. A turn that fails the same way every time is marked failed
  and reported. It is not retried on every poll forever. 🚩 `V-05`: `worker.py` retries a failing
  turn every poll pass, with no cap and no backoff.
- **ORC-5 · A plan-only run says so.** If the recon worker is unavailable, the task fails with that
  reason. It does not look like a task that ran and found nothing. ✅
- **ORC-6 · Replies are closed over references.** Every reference in a reply that has shipped still
  resolves, which is why things are retracted and never hard-deleted (`more-app-features.md`). ✅ in
  design.
- **ORC-7 · Errors the accountant sees are specific enough to act on:** "out of credits", "file
  could not be read", "recon worker unavailable". Never a bare "Error" (`userready.md`). ⏳
- **ORC-8 · A case question is a dispatch, not a THINK exercise.** Once the orchestrator's reasoning
  reaches "I need to know something about the reconciliation" — file structure, relationship status,
  unmatched rows, feasibility — it stops reading and calls `assign_task`. It does not resolve that
  question itself by continuing to call read tools. (`PR-13`) 🚩 `V-19`.
- **ORC-9 · Stop ends the turn — it does not ask it to end.** Pressing Stop concludes every open
  turn on the session itself (`run.stop_session`: claims `handled_by`, posts a "Stopped." reply), so
  the spinner stops and the worker never re-runs the turn, whatever the in-flight code is doing.
  In-flight work finds its turn concluded before its next model call (`llm_client.check_stop` runs
  inside `_create_with_retry`, the one wrapper every call goes through) or its next user-visible
  write, and unwinds without a close-out; `StopRequested` is a `BaseException` so no
  `except Exception` can absorb it. The model call already on the wire finishes; what was written
  stays written. ✅ 2026-09-18 — replaces the first Stop (a `session_stop_requests` flag read at
  loop checkpoints), which could not stop a turn that crashed before reaching a checkpoint:
  `case-001`/`session-4`/`turn-003` re-ran its intent classifier every ~10s with Stop pressed
  (`V-21`).
- **ORC-10 · A turn is done the moment the accountant has something to read.** Every turn ends at
  exactly one terminal point, `run._conclude_turn`, which sets `turns.handled_by` immediately after
  the reply (or question) is written — never after "the driver returned". Outcomes: `replied`,
  `failed` (no draft passed the critic in the last close-out; an honest "couldn't verify an answer"
  reply is sent), `asked`, `awaiting`, `event`. A turn that crashes before anything reaches the user
  stays pending and resumes; a turn that has answered is never run again (`trigger` returns
  `already_handled`). ✅ 2026-09-18 — fixes `V-20`.

---

## 13 · Store and audit

`store/` and `llm_client.py`.

- **STO-1 · There is one source of truth.** Every component writes to the store before telling
  anyone anything, and the frontend reads only the database. ✅
- **STO-2 · A match and its members are written atomically,** or not at all. ✅
- **STO-3 · The JSON and Postgres stores behave identically.** Parity is tested. ✅ for the paths
  tested.
- **STO-4 · Each organization's data stays in its own database.** ✅ in design (`routing.md`).
- **STO-5 · Every model call is logged:** request, response, model, usage, and the relationship, run
  and batch it served. A failed call is logged as a failure. (`PR-9`, `PR-12`) ✅
- **STO-6 · What was learned about a case is durable and attributed.** Case notes and working notes
  record who wrote them and when, and survive the run that wrote them. ✅
- **LLM-1 · There is one model client and one audit sink.** No second client, no second log. ✅
- **LLM-2 · A transient model failure costs one step, not the case.** A rate limit or dropped
  connection mid-run leaves the run resumable, and the turn still answers. 🚩 `V-05`.
- **LLM-3 · Spend is predictable.** There are no unbounded loops (`BAT-9`) and no retry storms
  (`ORC-4`). 🚩 `V-01`, `V-05`.

---

## 14 · Verification — how we know these hold

- **TST-1 · Every rule has a test named after its id** (for example `test_REV_3_reject_survives_rerun`).
  Every fixed violation gets a regression test before it is closed.
- **TST-2 · `make test` runs every suite.** 🚩 `V-13`: `backend/value_recon/tests`, the core engine's
  test suite, is not in any Makefile target.
- **TST-3 · A scripted-model simulation suite** covers every use case in § 1.3 end to end (ingested
  rows → proposal → approval → Phases 1–3 → gates → verdict → review → re-run), with no LLM spend. It
  includes the edge cases: zero amounts, mixed signs, month grain, no date, N vs N+1 identical rows,
  cut-off, reject then re-run, interruption mid-run, and a model that never stops.
- **TST-4 · Trust is measured on real runs.** The replay flip rate is computed on a sample of
  batches, and a replay has no side effects. (`PR-12`) 🚩 `V-18`: `replay.py` has no caller, and its
  append-notes write to the real store.
- **TST-5 · Scale has budgets.** The combination pre-search and a full run have time ceilings that
  are asserted at realistic sizes (hundreds of rows a side, with recurring amounts).

---

## 15 · Known violations — as of the 2026-09-17 diagnosis

Each of these was reproduced with a scripted model against `JsonStore` + `JsonReconRepo`. Ranked
roughly by harm.

| id | 🚩 what happens | breaks | where |
|---|---|---|---|
| `V-01` | The batch loop never ends if the model sends tool calls with no text. The R-21 nudge path doesn't use up the budget. 501+ model calls observed. | `BAT-9` `LLM-3` `PR-11` | `value_recon/batches.py:243` |
| `V-02` | 30 zero-amount rows a side → `ComboSearchTooLarge`. The run is stranded at `gate: None`, and every retry raises the same way. | `DUP-6` `BAT-10` `GAT-4` | `value_recon/combos.py:74`, `batches.py:322` |
| `V-03` | The accountant rejects a match. The next `run-rules` re-creates the same pair as a `system` match with `review: None`, and the rejection is silently reversed. | `RUL-4` `REV-3` `PR-7` | `value_recon/rules.py` (`_candidates` never reads `rejected_pairs`) |
| `V-04` | `sum-grouped-by` with `level: month` crashes (`'datetime.date' object is not subscriptable`). The only grouping test uses `sku`. | `DUP-2` `PR-2` | `value_recon/rules.py:123` |
| `V-05` | An LLM error mid-Phase 3 strands the run (`start-batches` refuses it from then on). At the THINK level the error escapes `trigger`, so no reply is written. The worker retries on every poll, forever. | `BAT-11` `ORC-3` `ORC-4` `LLM-2` | `batches.py:244`, `agent_recon.py:295`, `orch/run.py:616`, `orch/worker.py:137` |
| `V-06` | `make-match` with the same id listed twice double-counts it (50.00 recorded as 100.00, members `[l1, l1, r1]`). Only the totals check catches it, at end of run, and that invalidates the whole run. | `BAT-3` `PR-3` | `value_recon/batch_tools.py:244` |
| `V-07` | The date-range refusal is skipped when no matched id is a batch row. Two rows 145 days apart were matched at strike 1 (±3 days). | `BAT-2` | `value_recon/batch_tools.py:255` |
| `V-08` | A relationship with no date field (stock balances) is accepted. `start-batches` then refuses it, the run never closes, and the task gate fails forever. | `PR-1` `REL-5` `GAT-4` `AGT-5` | `value_recon/batches.py` (TEMPORARY no-date rule), `recon_adapter.py:621` |
| `V-09` | Phase 1 treats rows with the same amount and wall values as duplicates regardless of date or name. At 40% recurring amounts, 164 of 400 rows went to the model; at 60 rows a side with 6 round amounts, Phase 2 matched 0. | `PR-1` `DUP-4` `RUL-6` | `value_recon/rules.py:152` |
| `V-10` | `space()` refuses a row with no date, so the row has no space at all. | `PR-1` `BAT-7` | `value_recon/space.py` |
| `V-11` | A second `run-rules` opens a new run with `gate: None`, and the task gate then fails "no finished run". | `AGT-4` `GAT-4` `GAT-5` | `value_recon/rules.py:228` |
| `V-12` | A correct cut-off match (invoice 06-29 ⇄ bank 07-02, period ends 06-30) fails the task gate's scope check. | `GAT-5` `PR-5` | `harness/agents/recon_adapter.py:642` |
| `V-13` | `make test` doesn't run `backend/value_recon/tests`. | `TST-2` | `Makefile` |
| `V-14` | The gate's params check compares the params with themselves. | `REL-2` `GAT-3` | `value_recon/gate.py` `_check_params` |
| `V-15` | 20 identical rows against 19 retire silently. `recon-crux.md` § 7.1 promises a flag, but nothing raises one unless the model decides to. | `DUP-5` `REV-5` | `value_recon/batches.py` |
| `V-16` | The combination pre-search spends 38.6 s on 60 rows a side of round amounts before the first batch starts. | `BAT-10` `TST-5` | `value_recon/combos.py` |
| `V-17` | A second, different plan proposed while a card is open is answered with the first card's id and not asked. It recovers on the next task. | `REL-6` | `value_recon/phase0.py` `propose_plan` |
| `V-18` | `replay.py` has no caller in the live path, and a replayed batch's `append-note` writes to the real store. | `TST-4` `PR-12` | `value_recon/replay.py` |
| `V-19` | Asked "what can u do?", the orchestrator spent 8 rounds calling read tools directly — profiling all four files, drilling into `relationship-001`'s unmatched transactions, re-reading the case overview three times — and never called `assign_task`. It answered from its own read of the data instead of routing the recon question to agent-recon. | `PR-13` `ORC-8` `AGT-1` | observed on `case-001` / `session-4` / `thread turn-003` (`orch_activity`); `harness/orch/tools_action.py::assign_task` never invoked in that thread |
| `V-20` | ✅ fixed 2026-09-18. A reply was emitted, then something after it (`S.save` in `_attempt_close_out`) threw, so `drive()` never returned and `_mark_handled` never ran. The turn stayed `handled_by: NULL` with a valid reply on disk; the worker re-ran close-out on it every poll (4 attempts ~45s apart, the 4th after `reply-013` existed). A last-chance close-out rejected by the critic also returned `reply: None` — silent, or pending forever. | `ORC-3` `ORC-4` `ORC-10` | observed on `case-001` / `session-5` / `turn-001`; fixed in `orch/run.py` (`_conclude_turn`, `_attempt_close_out`, `_finish_early`) |
| `V-21` | ✅ fixed 2026-09-18. Stop pressed repeatedly; the spinner never cleared. Stop was a `session_stop_requests` row that only the round/task/batch loops read, and this turn crashed in `intent.classify` (API key removed) before reaching any of them — so the row sat unread while the worker re-triggered the turn every ~10s (209 classifier calls in 30 min). Also: on a database missing that table, every run crashed in round 1. | `ORC-9` `ORC-4` | `case-001` / `session-4` / `turn-003`; fixed in `orch/run.py::stop_session`, `llm_client.check_stop` |


---

## 16 · Open decisions

Where a principle and the current design disagree, or the design is silent. Each needs the user's
call before the related fix is built.

- **Q-1 · Phase 1 identity.** `recon-crux.md` Phase 1 defines duplicates as "identical on
  match-exactly AND sum-and-compare". `PR-1` says every declared field can tell rows apart. Should
  within-delta and name fields also take part in the duplicate key? The data in `V-09` argues yes.
  (`DUP-4`, `RUL-6`)
- **Q-2 · Cut-off vs scope.** `reAct.md` § 9.7 requires every match to be inside the case period.
  `reAct.md` R-65 gives the model the period precisely so it can read cut-off items. Should an
  out-of-period member be a gate failure, a reported cut-off item, or allowed within some window?
  (`GAT-5`, `V-12`)
- **Q-3 · Phase 3 without a date.** Under `PR-1`, what is a row's space when the relationship has no
  date? Candidates: every row that passes the walls, ranked by the remaining soft fields, with
  nearest-N on those. (`BAT-7`, `V-08`, `V-10`)
- **Q-4 · Zero and near-zero policy.** What threshold, and how are these rows reported to the
  accountant: a category of their own, a flag, or matched only one-to-one? (`DUP-6`, `V-02`)
- **Q-5 · `show-only` on one side.** Should a context-only column be allowed to exist in just one
  file? (`REL-3`)
- **Q-6 · What counts as a "finished run"** when nothing is left unmatched after Phase 2, or when
  Phase 3 doesn't apply. Does `run-rules` close the run itself? (`GAT-4`)
- **Q-7 · Scope of a rejection.** A rejected pair is currently the exact member set. Is a superset
  or subset that contains the same pairing also rejected? (`REV-3`)
- **Q-8 · Phase 2 spot-check rate** (2–5%), and who reviews it. (`RUL-5`)
- **Q-9 · Arithmetic storage.** Should `arithmetic_done` be stored as decimal strings, so that
  re-sums reproduce exactly and not just within 0.01? (`MAT-2`)
