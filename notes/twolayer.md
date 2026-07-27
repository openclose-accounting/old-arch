# Two-layer goal-oriented orchestrator — design notes

## Future / revisit (not now)

Running list of items deliberately deferred. Not in scope for the current build.

1. **Workspace-aware planning (needs the DB we don't have yet).** The orchestrator
  should plan gaps *relative to the workspace* — its files and past reconciliation
   data — not from a blank slate each query. If recon history already exists for
   something (a tie/family already reconciled in a prior session), it should recognize
   that and NOT re-deploy a task for it; a gap is only a gap if the workspace doesn't
   already answer it. Depends on a persistent store (no database yet). Revisit once that
   exists.

---

## Orchestrator

Status: design, not yet built. Supersedes the current stateless `agent_recon.run_loop`
(`backend/agents/agent_recon.py`), whose exit condition is structural
(`closed_with_core_text` — one `reply`/`ask_user` fired) rather than goal-based.

### The problem we're fixing

Today's `agent_recon` answers and dies regardless of whether the user's goal was
actually solved. Root cause is in `run_loop`: it `break`s the instant one
`reply`/`ask_user` fires (`agent_recon.py:295-312`). For a multi-part query it
replies to part 1 and abandons the rest. There is no goal representation, no
decompose step, and no per-part completion check.

The fix is not "more agents." It's changing **who decides done** and **where the
goal lives**.

### Architecture: 2 LLM layers + 1 typed tool + 1 blackboard

```
Orchestrator   — whole-query goal owner; blackboard reader; re-plans on new findings;
                 quarantined from raw data. Exits on plan-satisfied / converged / budget.
   ↓ spawn(task)   [only across a capability boundary — else replies inline]
agent-recon    — one scoped sub-goal; recursive mini-lead; writes findings tagged by task
   ↓ subA_tie(...) [typed leaf tool]
subA_tie       — rigid numeric diagnostician; sole raw-CellStore path
```

This is a **blackboard + plan-and-execute-with-replanning** controller. It maps onto
primitives we already have: the shared DB is `FindingsLog` + `SessionStore`; the
"thought-parallel-turned-out-related" signal is `residual_correlation` /
`net_residuals` (`orchestrator.py:384-392`).

#### Why 2 agent layers is justified here (and not a redundant relay)

Each layer makes a distinct decision across a real boundary:

- **Orchestrator** decides *whole-query* planning: what are the parts, are we done,
what to reassign. Never touches `CellStore`.
- **agent-recon** decides *single-task* execution: how to pursue one scoped sub-goal,
which `subA_tie` dispatches to fire. Owns the raw capability + tool budget + the
context noise that would otherwise swamp the orchestrator.

Different decisions + a capability boundary = the layer pays for itself. Collapse it
only if agent-recon ever becomes a pure pass-through.

#### subA_tie is a typed TOOL, not a sub-agent — keep it rigid

Input is a `Tie` (structured lhs/rhs numeric spec); output is an `Outcome` (verdict +
residuals + day_grid). Its rigidity is the feature: a *flexible* numeric verifier is a
*hallucinating* one. Do NOT try to route explanation/clarification through it — that's
the "forced into the recon frame → hallucination" failure from
`docs/p3-recon/p3-agent-recon.md`.

### Decision rules

#### Spawn a sub-agent vs. handle inline — capability boundary, not question flavor

Spawn agent-recon only when the part needs a capability the orchestrator structurally
lacks:

1. **Capability boundary** — raw `CellStore` access (the raw-file ban is enforced by
  construction in `agent_recon.py:1-18`; only a subA crosses it).
2. **Budget to isolate** — `reverse_lookup` caps, turn caps.
3. **Context to quarantine** — day-grids / cell dumps that would swamp the decider.

If the part is instead **read-existing-state + synthesize/judge**, the orchestrator does
it **inline** via `reply` (it already has `tie_data`, `get_plan_status`,
`get_findings_digest`, `get_open_questions`).


| Part (from the 3-in-one example)          | Needs raw access / budget / isolation? | Route                          |
| ----------------------------------------- | -------------------------------------- | ------------------------------ |
| "reconcile something" (new numeric check) | Yes                                    | spawn agent-recon → `subA_tie` |
| "an analysis question"                    | No                                     | orchestrator `reply` inline    |
| "clarify the 3-files issue"               | No (profiles/findings pre-computed)    | orchestrator `reply` inline    |


**Do NOT build `subA_explain`.** Explanation has no typed contract and no capability
boundary — wrapping it in a subA rebuilds the lossy hop. New subA ⇔ new raw capability

- new typed I/O contract. A new question *flavor* does not qualify.

#### Series vs parallel — inter-task dependency

Orchestrator decides. Series when a task is context-dependent on another in the same
query (e.g. "clarify the 3-files issue" feeds "analyze ..."); parallel when unrelated.
Store the dependency (`depends_on`); the round number is the *output* of resolving it.
A `residual_correlation` finding is a **re-plan trigger**: it adds a `depends_on` edge
and merges two independent gaps into one synthesis gap.

#### agent-recon can itself be a mini-lead

If a scoped task is goal-shaped ("reconcile the whole card family" → many `subA_tie`
calls + its own are-we-done check), agent-recon runs its own small loop over `subA_tie`.
The lead role recurses; `subA_tie` is the typed leaf.

### Making it goal-oriented

Two separable jobs. Don't let one mechanism do both.

- **Job A — force the reasoning shape.** Structured scratchpad is fine, but enforce it
via a **schema-validated tool call** (tool layer rejects+retries malformed output)
rather than freeform JSON parsing. Shape it as **gap-oriented + evidence-bound**:
`{objective, open_parts[], resolved_parts[](each cites the finding that resolved it), gap}` — not a bare boolean.
- **Job B — decide termination.** Move it OFF a model-set flag. `query_objective_achieved`
is a **deterministic predicate computed by code** over the blackboard:
  > For each objective: every gap is `resolved` (with a `finding_seq` cited) OR
  > `blocked_on_user`. All objectives met-or-blocked AND every reply claim is
  > evidence-bound ⇒ achieved.
  > The model *populates* gaps/tasks/evidence; **code computes done.** One `critic`
  > refute-it pass only for the parts code can't judge (was the explanation responsive?),
  > run once before final synthesis — not every turn.
- **Guards (the counterweight to the original under-termination bug — a re-plan loop's
risk is the opposite: never terminating):**
  - **Convergence (loop-until-dry):** track new findings since last round; N rounds with
  no new info ⇒ converged.
  - **Hard budget cap** as backstop, not exit condition.
  - Exit = `predicate_true OR converged OR budget_hit`.

### Orchestrator state shape

Three distinct things — keep them separate:

1. **Persistent state** — `goal`, `gaps`, `tasks`, `orch_working_notes` (carries across rounds).
2. **Per-round input** — `chat_history` + `user_source_query` + `findings_delta`
  (rebuilt each turn from the blackboard).
3. **Terminal output** — `synthesis` (written once, on exit).

The model mutates (1); code computes the exit and, on exit, the model writes (3).

#### ID graph

Chain is `obj → gap → task → finding-seq`; termination walks it upward.

- `obj-01` — objectives
- `gap-01` — knowledge gaps; carry `objective_id`
- `task-001` — tasks; carry `gap_id` + `round` + `entity`
- `round` = plain int = **one orchestrator loop turn** (tasks *within* a round run
parallel; *across* rounds run series)
- `entity` = `agent-recon-001` / `suba-recon-001` — the worker instance
- **evidence = `findings_log` seq numbers** — reuse them, don't invent a parallel id
space (`findings.append_row` already returns a seq, `orchestrator.py:207`)

#### Schema

```jsonc
{
  // ---- INPUT: rebuilt each round, not persisted here ----
  "chat_history": [...],            // compaction later
  "user_source_query": "...",       // this round's query
  "findings_delta": [...],          // NEW findings since last round (drives convergence + re-plan)

  // ---- GOAL: set round 1, rarely changes ----
  "goal": {
    "user_intent": "free text — what she's trying to accomplish",
    "objectives": [
      { "id": "obj-01", "text": "...", "status": "open|met|blocked" }   // status COMPUTED
    ]
  },

  // ---- WORK: linked by id ----
  "gaps": [{
    "id": "gap-01",
    "objective_id": "obj-01",        // which objective it serves
    "description": "tie between SS.VISA and MBB!L",
    "depends_on": [],                // gap ids that must resolve first (drives series vs parallel)
    "resolution_plan": "agent-recon reconciles tie a<->b",
    "status": "queued|assigned|resolved|blocked_on_user|abandoned",
    "resolved_by": { "finding_seq": 42, "verdict": "..." },          // EVIDENCE binding
    "blocked_on": null               // question_id (e.g. "q-02") if awaiting human
  }],
  "tasks": [{
    "id": "task-001",
    "gap_id": "gap-01",              // what it addresses
    "round": 1,
    "entity": "agent-recon-001",
    "dispatch": "guidance text",
    "status": "queued|dispatched|returned|failed",
    "result_ref": "work/tie/tie-004/a1/3_outcome.json"  // pointer into the blackboard
  }],

  // ---- REASONING: append-only ----
  "orch_working_notes": [
    { "round": 1, "type": "observation|decision|replan", "ref": "gap-01", "content": "..." }
  ],

  // ---- LOOP CONTROL: computed by code, not asserted ----
  "convergence": { "rounds_without_new_findings": 0, "last_findings_seq": 42 },
  "budget": { "rounds_used": 1, "max_rounds": 8, "dispatches_used": 2 },

  // ---- EXIT: computed rollup ----
  "query_objective_achieved": false,   // = all objectives met-or-blocked AND claims evidence-bound

  // ---- OUTPUT: only when exiting ----
  "synthesis": {
    "draft_reply": "...",
    "claims": [ { "text": "...", "evidence": ["finding-42"] } ],  // evidence-bound
    "critic_checked": false
  }
}
```

#### What the non-obvious fields buy

- `**findings_delta` + `convergence**` — the loop-until-dry guard; without a "new findings
since last round" cursor the re-plan loop can spin forever.
- `**depends_on**` — store the dependency, not just the resulting round; lets a re-plan
reorder. Where "parallel turned out related" gets recorded.
- `**blocked_on_user` + `blocked_on: question_id**` — "blocked on a human" is a *terminal*
state for termination (system already has `q-01`/`q-02` + `tied_with_open_exception`).
- `**resolved_by`** — makes `goal_met()` mechanically checkable; kills declared-done-with-
hallucinated-support.
- `**result_ref*`* — orchestrator reads results *by task id* from the blackboard.
- `**synthesis.claims[].evidence`** — final reply's claims trace to finding seqs; auditable
by the critic pass.
- `**orch_working_notes.type: "replan"*`* — every reassignment leaves a trail; a loop that keeps
re-planning is diagnosable.

### Orchestrator tools

Three phases: **thinking → verify → submit**. "Thinking" is everything before verification — read, plan, reason, and act/assign all live here. Verify and submit are one tool each.

#### Thinking (everything pre-verification)

Read / orient (never mutate — read the blackboard each round; inherited from
`agent_recon.py:172-227`):

- `tie_data` — query computed tie state
- `get_plan_status` — the coverage plan
- `get_findings_digest` — findings rows; its existing `since_seq` param **is** the
`findings_delta` cursor (drives convergence — no separate tool needed)
- `get_open_questions` — so it doesn't open a duplicate `ask_user`

Plan / state-write (the goal representation — populates + re-plans the checklist;
model like `amend_plan`'s op-enum):

- `set_objectives` — decompose the query into `obj-*` (round 1)
- `amend_gaps` — add / edit / remove / **merge** gaps, set `depends_on` (the re-plan
action; a `residual_correlation` merges two gaps into one synthesis gap here)
- `update_gap` — set `status` / `resolved_by` / `blocked_on` as findings arrive

Reason (force thinking — Job A; schema-validated, required each turn):

- `assess_progress` → `{objective_restatement, gaps_open, gaps_resolved(+evidence), next_action}` (tool layer rejects malformed output + retries)

Act / dispatch:

- `assign_task` — spawn agent-recon for a scoped task
- `cancel_task` — supersede a queued/assigned task when a re-plan merges its gap away
- `ask_user` — mid-loop clarification pause (the only user output before submit)

#### Verify

- `submit_to_critic` — one refute-it pass over the evidence-bound draft (gates submit)

#### Submit

- `synthesize_and_reply` — assemble the single evidence-bound reply; terminal

#### Deliberately NOT included (leaving these out preserves the design)

- **No `declare_goal_achieved`** — termination is `goal_met(state)` computed by code, not
a model-set button (avoids the self-graded-exam regression).
- **No `subA_tie` / no `CellStore`** — the capability boundary; orchestrator delegates all
raw numeric work down to agent-recon. Direct raw access collapses the two layers.
- **No per-part `reply` mid-loop** — inline-resolved gaps update *state* via `update_gap`,
not the user. All user prose is emitted once at `synthesize_and_reply`, so the user
gets one coherent answer, not dribbled partials.

### Hot-Cold Context

> 🚩 **Whole section proposed — under review.** Nothing here is agreed yet; every item is 🚩.

Principle (grounded in how agents manage this — "**index, not dump**", per the memory-org
write-ups and OpenAI's `memory_summary.md` → `MEMORY.md` → lazy-load pattern): keep
**existence hot, content cold**. Hot = injected every round, no tool call. Cold = fetched via
read tools. A small hot index (`case_navigation.md`) surfaces *what is fetchable* so the orch
never has to "know what it doesn't know."

#### Hot (always injected, no tool call)

1. 🚩 **System prompt** — the orch constitution:
   ```text
   You are the ORCHESTRATOR for a tax-reconciliation copilot working on one case. You own the
   user's whole query end to end: work out what they are trying to accomplish, pursue it across
   rounds, and stop only when it is actually solved — never after a single reply.

   HARD RULES
   - You never read raw spreadsheet cells and never compute numbers yourself. Every number and
     verdict comes from a dispatched worker (agent-recon → subA) or the deterministic calc tool.
     Fabricating a number or verdict is invalid.
   - You answer only from records you have fetched. An unfetched claim is invalid.

   WHAT IS IN FRONT OF YOU (hot)
   - Your working-memory state (goal, objectives, gaps, tasks, working_notes, convergence, budget).
   - This round's input: the user query, a chat digest, and findings new since last round.
   - case_navigation.md — a map of everything in the case database and where it lives.
   Everything else is COLD — pull it with read tools.

   RETRIEVAL
   case_navigation.md tells you what exists. For EVERY gap, before planning work, consult it:
   does an existing entry already answer this? If so, fetch it and use it — never re-dispatch
   work the database already did. You cannot answer from data you have not fetched.

   THE LOOP
   1. Derive the objective(s); decompose into gaps with dependencies (depends_on).
   2. Per gap: retrieve what's known, then either resolve inline (read + synthesize) or dispatch
      agent-recon — dispatch ONLY when the part needs raw access, compute, or context isolation.
   3. Read new findings; update each gap's status + the record that resolved it; append a
      working_note. A residual-correlation is a re-plan trigger (merge gaps, add depends_on).
   4. Repeat until every objective is met-or-blocked-on-human.
   You do NOT declare done — code computes it from your populated state. Keep going until it says
   so, the round produces no new findings (converged), or budget is hit.

   EVIDENCE & OUTPUT
   - Every resolved gap cites the finding/record that resolved it.
   - Emit ONE coherent answer at the end via synthesize_and_reply (after the critic passes) — not
     dribbled partial replies. Use ask_user only to clarify or when a decision needs the human.
   ```
2. 🚩 **Orch state I/O json** — the working memory: `goal`, `objectives`, `gaps`, `tasks`,
   `orch_working_notes`, `convergence`, `budget`, `synthesis` (the schema in "Orchestrator state
   shape"). Read + mutated every round.
3. 🚩 **Per-round input** — `user_source_query` + compacted chat digest + `findings_delta`
   (new findings since last round; drives convergence + re-plan).
4. 🚩 **case_navigation.md** — the assembler-built **index** of the case database: what exists
   and where (recon one-liners, phase tallies, working-note headlines, which targets carry
   annotations, transaction coverage, open `q-` questions, defect counts, prior-session recons).
   Deterministic, regenerated on change — same family as `recon_data_report.json`. **Index, not
   dump:** it points; full records stay cold. This is the fix for "doesn't know what it doesn't
   know."

#### Cold (fetched on demand via read tools)

- 🚩 The six buckets' full records — `recon_data` histories, `case_all_transactions`,
  `file_profiles`, `append_note_accrued`, `case_state_working_notes` histories,
  `transaction_group`, `recon_plan` detail, deliverables, `case_metadata` / `client_metadata`.
  **Raw cells (Bucket 1) are never available to the orch** — subA-only (the quarantine).
- 🚩 **Read tools:** `query_recons` / `get_recon(id, include_history?)` · `get_recon_plan` ·
  `get_working_notes` · `get_annotations(ref)` · `get_file_profile(file)` ·
  `query_transactions` / `get_transaction(id)` · `get_transaction_group(id)` · `get_defects` ·
  `get_case_metadata` / `get_client_metadata` · `get_prior_session_reports`.
- 🚩 **Warm pre-fetch:** code pre-loads records the query obviously names (recon/file/tender/
  date/transaction) + open questions, cached for the turn — so critical context isn't gated on
  the LLM realizing it needs it.

#### Retrieval triggering (defense-in-depth, weakest→strongest reliance on the model)

1. 🚩 **Manifest surfaces the affordance** (`case_navigation.md`) — the orch *sees* what exists.
2. 🚩 **Gap-driven protocol** — each gap must consult the manifest before planning work.
3. 🚩 **Deterministic pre-fetch** — code seeds the obvious; don't trust the LLM for it.
4. 🚩 **Completeness critic** — before exit, flags any reply claim not backed by a fetched
   record, or a clearly-relevant manifest entry never fetched → another retrieval round.

### Above the orchestrator: intent classification

`classify_intent` → **chat** vs **orchestrator**. Single deciding factor: *is this project
related* (e.g. the chua project). Project-related → orchestrator; everything else → chat.

### Loop, end to end

1. Intent classify → orchestrator (if project-related).
2. Inject initial context: session digest + findings tail + plan status (fixes the
  blind-agent asymmetry, shortfall #6 in `p3-agent-recon.md`). Orchestrator starts
   oriented.
3. Decompose query → `objectives` → `gaps` (with `depends_on`).
4. Each round: dispatch independent gaps' tasks (parallel within round); handle
  read+synthesize gaps inline.
5. Read `findings_delta`; update gap `status` + `resolved_by`; append `orch_working_notes`.
  New `residual_correlation` ⇒ re-plan (merge gaps, add `depends_on`).
6. Compute exit: `goal_met(state) OR converged OR budget_hit`.
7. On exit: one critic refute-it pass, then synthesize evidence-bound `draft_reply`.

### Open / next

- Build the typed contract: `contracts/orchestrator_state.py` dataclasses + the
`goal_met(state) -> bool` predicate (exit is code, not vibes).
- Orchestrator system prompt + initial-context injection.
- Chat-history compaction (deferred).
