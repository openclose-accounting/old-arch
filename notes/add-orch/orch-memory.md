# Orchestrator memory

Reference for orch-specific artifacts. **Definitions and shapes only** — what each thing is, what it
holds, who writes it. No loop design, no injection plan.

**Scope discipline:**

- **This doc** — artifacts the orch owns + read surfaces built for it. A straight directory.
- `database.md` — case/session data (the six buckets). **Facts live there.** Never redefined here.
- `reAct.md` — the loops, and what gets injected where.
- `tools.md` — the tool catalogue: every tool the orch can call.
- `assembler.md` — how a `Reference` becomes a record. The rule below is that doc, applied here.
- `dashboard.md` — how Buckets 1–2 come to exist, and what is not yet true.

> **Legend.** ✅ = decided · 🚩 = open, **each carries an ID** (`M-nn`) — index at the end.

Conventions follow `database.md § Data Struct`: timestamps are `created_at`, attribution is
`by_entity` (Entity enum), pointers are `Reference` = `{ ref_type, ref_id }`, id prefixes are
`obj-` · `gap-` · `task-` · `q-` · `turn-` · `reply-`.

✅ **`M-01` — registered in `database.md` Bucket 4.** Not bookkeeping: three `ref_type`s —
`gap`, `objective`, `task` — resolve into `orch_state.json`, so leaving it out of the artifact index
left three entries in the canonical Reference table with no registered home. Same class as the `q-NN`
dangling id that produced `questions.json` (`assembler.md` `R-53`).

---

## Navigation & placement rules

Quick directory of what lives where, and the **test for placing anything new** — use it so artifacts
do not drift back into `database.md` or get invented twice.

| Section                     | Artifacts                                                                 | Belongs here when…                                                          |
| --------------------------- | ------------------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| **A — the orch writes it**  | `orch_state.json` · `orch_state_accrued.json`                             | the orch **owns and mutates** it; it holds intent, plan or progress          |
| **B — built for the orch**  | `orch_findings_log` · `orch_gate`                                              | **code assembles** it each round from existing records; it holds no new fact |
| **C — static framing**      | system prompt · tool schemas                                              | it frames every round and never changes within a run                        |
| **D — the tool catalogue**  | D1 database reads · D2 actions · D3 orch-state reads · D4 absent          | it is *how the orch reaches* anything not injected                          |
| **E — non-overlap ledger**  | *(names only — defined in `database.md`)*                                 | it is case/session data the orch may read but never owns                    |

**Placing something new — ask in order:**

1. Does it hold a **fact about the case**? → `database.md`, not here. *(This is the one that catches
   most mistakes — an orch surface that stores a number is a duplicated database artifact.)*
2. Does the orch **write and own** it? → **A**.
3. Is it **assembled by code each round** out of records that already exist? → **B**.
4. Is it **static framing** for every round? → **C**.
5. Is it a **way of reaching** something rather than a thing? → **D**.
6. Is it defined in `database.md` and merely read here? → **E**, by name only.

**Cross-cutting rules:**

- **Own vs read** — if the orch cannot change it, it does not live here; it goes in **E** as a name.
- **Fact vs pointer** — anything fact-shaped in orch memory must be a `Reference`, never a copy. The
  orch owns no facts. Resolution is `assembler.md`'s job; the orch is a **PULL** consumer, so it
  resolves through `tools.md § 2` and ledgers what it read in `fetched[]`.
- **Source vs projection** — `orch_state_accrued.json` (A2) is append-only truth;
  `orch_state.json` (A1) and everything in **B** are projections, rebuildable and never hand-edited.
- **Scope** — orch memory is scoped to a **query thread**, not a session and not a case. Anything
  that outlives the thread belongs in `database.md`.

---

## Governing principle ✅

> **The orch owns no facts.**

Every number, verdict, cell, transaction and profile belongs to the database. Orch memory holds only
**intent, plan, progress, and pointers**. Anything fact-shaped here is a `Reference`.

**Placement test:** holds a fact about the case → `database.md`. Holds intent, plan, progress, or a
pointer → here.

---

## A — Artifacts the orch writes

The only two things the orch owns. Both belong to `database.md` Bucket 4 (session memory).

✅ **What these are NOT.** Neither file is ever injected into the model's context, and the model
never reads or rewrites either one. *That* pattern — a mutable JSON blob living in the prompt — is
what we dropped. What survives is a **harness-owned store**: the model mutates it through typed
COMMIT calls and sees only a rendered plan; code reads the structure.

It is not optional. `goal_met(state)` is a **code** predicate (Principle 4), and code needs
structure — a markdown checklist is not mechanically checkable. Precedent: LangGraph's state object
exists but is marked `OmitFromInput`; Claude Code's task array is harness-owned and re-surfaced to
the model as text.

|                  | A1 `orch_state.json`            | A2 `orch_state_accrued.json`     |
| ---------------- | ------------------------------- | -------------------------------- |
| **role**         | current-state **projection**    | append-only **source of truth**  |
| **written by**   | model (typed patches) + code    | code, end of round               |
| **rebuildable?** | yes — fold A2                   | no — it *is* the log             |
| **model sees**   | only a rendered plan            | never                            |

✅ **`M-15` — A1 is derivable from A2, and the fold gets built.** Under the event-sourcing principle `database.md` already
adopts (append-only sources are truth; anything regenerated is a projection), A2 holds the COMMIT
patches plus code's per-round decisions, and `A1 = fold(A2)`. That is the answer to "do we need
both": A2 is the truth, A1 is the fast path — and a drifted A1 can simply be rebuilt.

Two things ride on it beyond rebuilding:

- **It retires `R-11`'s stored round verdict**, which was kept *only* until a replay could recompute
  it. A replay always wins over a stored copy.
- **It makes a `gap` reference resolvable after its thread ends.** A1 is overwritten each round and is
  thread-scoped, but `questions.json` is case-scoped and points at gaps (`blocks[]`). Without the fold,
  such a pointer resolves to the id and status in `gaps_snapshot` and nothing more; with it, the whole
  gap is reconstructable. So the fold is part of reference resolution, not only state recovery.

✅ **`M-23` — faithful replay needs faithful resolution, so `fetched[]` records what each read
returned.** Replaying `turn-042` weeks later resolves against *current* records, so a figure corrected
by an append-note since makes the replay compute a different answer — **silently**, because the replay
looks successful. Without this, `M-15`'s fold cannot verify `R-11`'s stored verdict, and `R-50`'s
"concurrency must not be observable in the record" has nothing to check against.

```jsonc
"fetched": [ { "ref_type": "recon", "ref_id": "recon-004", "for_gap": "gap-01",
               "resolved_at": "2026-07-30T10:02:00Z",
               "value_hash":  "9f2c…" } ]        // + "value": {…} for MUTABLE records only
```

Two rules keep this from becoming a second copy of the database:

- **Store values only for what can change.** B2 is *"immutable / append-only, recomputable"* — the
  record itself is the value, so a hash is enough. Only B3 state (`recon_plan`,
  `case_state_working_notes`, `questions`) needs contents captured.
- **Dedup for budget, never for value.** `fetched[]`'s existing job — stop re-fetching within a round
  — stays. It must never become *"already read last round, reuse it"*, which is how staleness gets back
  in. Resolve fresh, record what you got.

Written by `resolve()` itself (`assembler.md` `R-53`), so it costs one line and cannot be forgotten at
a call site.

### A1 · `orch_state.json`

Current working state. Rewritten each round — **current snapshot only, no history**.

- **Written by** — the model via typed COMMIT calls; code for loop-control fields.
- **Read by** — `goal_met(state)` (the **orch-gate**), the plan renderer, the manifest computation.
- ✅ **`M-03` — scope is the query thread, not one run.** A run closing out with gaps
  `blocked_on_user` leaves this file **resumable** (blocked gaps + evidence intact) so a later answer
  continues the thread instead of re-decomposing it.
- ✅ **Working-note ownership** — `orch_working_notes` is **orch-only, run-scoped** (narrative about
  the run). `case_state_working_notes` (`database.md` B3) is **shared and case-scoped** — agent-recon
  and the profiler write there. A hypothesis about the numbers is case knowledge; "why I dispatched
  task-004" is run narrative.
- ✅ **`M-04` — resolved:** `orch_working_notes` lives here, as a field below. (What remains is
  registering this file in `database.md` Bucket 4 — that is `M-01`.)

```jsonc
{
  "case_id": "chua-a-2026-02",
  "session_id": "session-12",
  // ✅ M-02a — the ORIGINATING turn: this thread's stable identity, and what
  //    orch_submitTo_user cites. Reference to B4 `turns`; query text NOT copied.
  "answers_turn": "turn-042",
  // ✅ Turns that later fed the same thread. A blocked run resumes when the human
  //    answers, and that answer arrives as its own turn — recorded so a reader at
  //    turn-047 can trace forward to the reply it produced.
  "resumed_by": [ { "ref_type": "turn", "ref_id": "turn-047" } ],
  "created_at": "2026-07-30T...",
  "updated_at": "2026-07-30T...",

  // ---- GOAL — set round 1, rarely changes ----
  "goal": {
    "user_intent": "free text — what the user is trying to accomplish",
    "objectives": [
      { "id": "obj-01", "text": "reconcile the card family for Feb",
        "status": "open" }                 // open|met|blocked — COMPUTED, never model-set
    ]
  },

  // ---- WORK — the plan. ✅ Renamed from `gaps`: this is the ORCH's high-level plan,
  //      distinct from `recon_plan` (B3), which is agent-recon's detailed per-recon todo.
  //      Entries keep the `gap-` id prefix — a plan is a list of gaps to close.
  "orch_plan": [{
    "id": "gap-01",
    "objective_id": "obj-01",              // which objective it serves
    "description": "tie between SS.VISA and MBB!L",
    "depends_on": [],                      // gap ids that must resolve first (series vs parallel)
    "resolution_plan": "agent-recon reconciles a<->b",
    "status": "queued",                    // queued|assigned|resolved|blocked_on_user|abandoned
    // ✅ M-02b — EVIDENCE, as a list of References. Replaces `finding_seq`, which
    //    indexed into `orch_findings_log` — a VIEW recomputed each round, so its seq is
    //    assigned at build time and is not a durable identifier. A Reference points at
    //    the record itself. A list because one gap can be closed by several things.
    //    The orch-gate checks: every resolved gap has a non-empty resolved_by, AND
    //    every Reference in it resolves (assembler.md R-53).
    "resolved_by": [ { "ref_type": "recon", "ref_id": "recon-004" } ],
    "blocked_on": null                     // { ref_type: "question", ref_id: "q-02" } when blocked
  }],

  "tasks": [{
    "id": "task-001",
    "gap_id": "gap-01",                    // what it addresses
    "round": 1,                            // one orch loop turn; within = parallel, across = series
    "entity": "agent-recon-001",           // Entity enum + instance number
    // ✅ R-43 — WHICH relationships this task is about. A list: one task can cover several.
    //    References only — never a copy of lhs/rhs/params/about. agent-recon
    //    fetches the definition itself, so a re-dispatch reads whatever is current.
    "relationship_ids": [ { "ref_type": "file-relationship", "ref_id": "relationship-001" },
                          { "ref_type": "file-relationship", "ref_id": "relationship-002" } ],
    "dispatch": "guidance text",           // NEW reasoning by the orch, not a copy — stays prose
    "status": "queued"                     // queued|dispatched|returned|failed
    // ✅ No `result_ref`. `recon_agent_submitTo_orch` (database.md B4) is keyed BY task_id,
    //    so the result is found from the task's own id; `status` says whether it has landed.
    //    The old field was also ambiguous — {ref_type:"task"} could mean the task or its
    //    submission.
  }],

  // ---- REASONING — append-only ----
  "orch_working_notes": [{
    "round": 1,
    "created_at": "2026-07-30T...",
    "by_entity": "orchestrator",
    "type": "observation",                 // observation|decision|replan
    "pointed_id": [ { "ref_type": "gap", "ref_id": "gap-01" } ],
    "content": "residual correlation across recon-004/005 — merging gap-02 into gap-01"
  }],

  // ---- LOOP CONTROL — code-owned, never model-set ----
  "convergence": { "rounds_without_new_records": 0,
                   "last_seen": { "recon_result_at": "...", "working_note_id": "wn-014" } },
  "budget":      { "rounds_used": 1, "max_rounds": 8, "dispatches_used": 2 },

  // ---- RETRIEVAL LEDGER ✅ M-11 — every read-tool call appends; injected each round.
  //      No pre-fetch: nothing is fetched until the orch asks (reAct.md R-26). ----
  "fetched": [ { "ref_type": "recon", "ref_id": "recon-004", "for_gap": "gap-01" } ],

  // ---- CLOSE-OUT DRAFT — populated only in phase 5 ----
  "synthesis": {
    "draft_reply": "markdown prose",
    "claims": [ { "text": "card family ties except Feb 5/11",
                  "evidence": [ { "ref_type": "recon", "ref_id": "recon-004" } ] } ]
  }

  // NOT stored: the verdict (derived from gap statuses — see B/M-10 and reAct.md R-11),
  // chat history, user query text, the orch_findings_log slice — all per-round INPUT, see reAct.md § OBSERVE.
}
```

🚩 **`M-02` open sub-points:** (a) is `answers_turn` the right anchor for a thread spanning several
turns? (b) `resolved_by` as a Reference list replaces `finding_seq` — confirm.

### A2 · `orch_state_accrued.json`

Append-only. One record per round, of every run.

- **Written by** — code, at the end of each round. **Never hand-edited.**
- ✅ **`M-05`** — this is the orch's **sidechain**: internal rounds accrue here and never enter the
  chat history the orch sees. Only `orch_submitTo_user` (B6) joins the conversation.

```jsonc
{ "rounds": [
  {
    "round": 3,
    "created_at": "2026-07-30T...",
    "session_id": "session-12",
    "answers_turn": "turn-042",
    "verdict": "converged",                // ✅ the ORCH-GATE's result for this round (reAct.md R-11).
                                           //    A gate result lives on the record of what it judged;
                                           //    the orch-gate judges a round, so this is its home.
    "manifest": {
      "require_user_action":           [ { "gap_id": "gap-05", "question_id": "q-02" } ],
      "remaining_require_user_action": [ { "gap_id": "gap-03" } ],
      "flags":                         [ { "ref_type": "defect", "ref_id": "def-002" } ]
    },
    "gaps_snapshot":  [ { "id": "gap-01", "status": "resolved" } ],   // status only, not full gaps
    "tasks_dispatched": [ "task-004", "task-005" ],
    "notes_added":    [ 2 ],
    // ✅ M-14 — stall detection: an identical hash two rounds running means the loop
    //    produced records but nothing changed. Catches ReAct's documented failure
    //    (repeating the same thought/action) that the "no new records" convergence
    //    guard misses. CONTENT: gap ids + statuses, plus the set of dispatched task
    //    ids. Deliberately excludes timestamps and counters — include those and it
    //    never matches, so it never fires.
    "state_hash": "a91f…"
  }
] }
```

---

## B — Derived read surfaces

Projections built **for** the orch. None holds a new fact; each re-shapes DB content. All
code-assembled and regenerated, never maintained by hand.

✅ **Every surface has an artifact name.** Reference these names — never a description — so
`reAct.md` can name them the same way. `Form` says whether the name refers to a file on disk or an
in-memory struct built for one round; that is the answer to "is this an artifact?".

| Artifact                       | Form      | Persisted?                      | Derived from                                      |
| ------------------------------ | --------- | ------------------------------- | ------------------------------------------------- |
| ✅ `M-08` `orch_findings_log`       | view      | **no** — a query, ordered by `created_at` | B2 `file_relationship.runs` + B3 `case_state_working_notes` + B2 `append_note_accrued` |
| ✅ `M-10` `orch_gate`       | struct    | **no** — computed at gate time, persisted onto the A2 round record | code, over A1 gap statuses |

✅ **Deleted after audit:** `orientation_totals` (duplicated B2 `transaction_group`, which is
strictly better — it carries `transaction_ids` so every total is traceable) and
`prefetched_records` (pre-fetch was later removed entirely — `reAct.md` R-26 — so nothing is
fetched until the orch asks for it).

### M-08 · `orch_findings_log` ✅

**A view, not a store.** Code merges the three append-only database sources into one stream ordered by
`created_at`. Nothing here is new data — every entry is a pointer plus a headline.

✅ **`findings_delta` is retired as a name.** There is one artifact, `orch_findings_log` (the whole ordered
stream), and one thing injected each round: **its entries after the cursor**. "Delta" named the slice as
if it were a separate object, which is what made the two terms look like two artifacts. The slice has no
name of its own — it is `orch_findings_log` since the cursor.

The whole log still matters, because a `restates` pointer can name a `seq` from **before** the cursor.
Resolving it therefore needs a read tool, not an injection — see `get_orch_findings_log()` in `tools.md` § 2.

✅ **Immutable and append-only — no supersession flag.** Entries are never edited or removed. When a
later entry concerns a `ref` that appeared earlier, code sets `restates` to the earlier `seq`. That is
a **factual** pointer (same ref, later reading), never an evaluative one: nothing is marked
*superseded*, *stale* or *wrong*.

Why it matters that this is factual rather than evaluative: a later reading is not automatically the
correct one. If round 4 contradicts round 2, that contradiction **is information** — possibly a
genuine change, possibly an error in the newer run. A `superseded: true` flag would quietly discard
that, and would require code to make a correctness judgement it has no basis for. Ordering plus
`restates` gives the orch everything it needs to reason about the disagreement itself.

```jsonc
// orch_findings_log — a VIEW over three database sources. Never stored, never mutated.
{
  "thread": "turn-042",
  "cursor": 14,                              // highest seq the orch has already been shown
  "entries": [
    {
      "seq": 15,                             // monotonic within the thread; ordering is explicit,
                                             //   so it survives chat compaction
      "created_at": "2026-07-30T10:02:00Z",
      "by_entity": "system",
      "source": "file_relationship.runs",     // file_relationship.runs | case_state_working_notes
                                             //   | append_note_accrued
      "ref": { "ref_type": "file-relationship", "ref_id": "relationship-001" },
      "headline": { "run": 2, "exit": "accepted", "batches": 11 },
      "restates": 9                          // earlier seq about the SAME ref, or null.
                                             //   Factual only — no correctness claim.
    },
    {
      "seq": 16, "created_at": "2026-07-30T10:04:00Z", "by_entity": "agent-recon",
      "source": "case_state_working_notes",
      "ref": { "ref_type": "working-note", "ref_id": "wn-013" },
      "headline": { "note_type": "hypothesis", "residual_gap": "Feb 5/11 unexplained" },
      "restates": null
    }
  ]
}
```

- **Headline only.** Bulky fields (`day_grid`, `cell_refs`) stay behind `get_relationship` (`tools.md` § 2).
- **`seq` is explicit, not positional.** Transcript position would be lost the moment
  `chat_compaction` drops a round; a sequence number survives it.
- **Maintained by code, at OBSERVE** (`M-22`). Nobody writes to it — it is recomputed from the three
  sources every round, so it cannot drift from them.
- **The cursor lives in `orch_state.json` → `convergence.last_seen`.** `entries.length == 0` for a
  round is exactly the convergence signal (`reAct.md` § 6.1).

✅ **`M-22` — who maintains it: nobody.** It is a query, not an artifact anyone owns. Code runs it at
OBSERVE; the orch reads the slice; no entity has write access because there is nothing to write to.
That is what resolves the old `orch_findings_log` problem — the legacy version was a *separate store* that
could disagree with `recon_data`, and this cannot.

### M-10 · `orch_gate` ✅

Computed from gap statuses — derivation table in `reAct.md § GATE`. The manifest is the **source**;
the verdict is a projection of it.

✅ **Not a standalone artifact.** It is computed at gate time and **persisted onto the round record in
`orch_state_accrued.rounds[]`** — the `verdict` and `manifest` fields there *are* this struct. That is
the same rule the other two gates follow (`reAct.md` `R-56`): a gate result lives on the record of the
thing it judged, and the orch-gate judges a **round**. the recon-job-gate → `file_relationship.runs[].gate`;
`agent-recon-gate` → `recon_agent_submitTo_orch[].gate`; `orch-gate` → here.

```jsonc
{
  "verdict": "converged",                  // the ORCH-GATE verdict — distinct from a recon verdict
                                           // goal_met | goal_met_with_exceptions | converged | budget_hit
  "computed_at": "...",
  "manifest": {
    // ✅ ids only — the question text lives in `questions.json`, the gap description in
    //    `orch_plan[]`. This now matches the archived copy in A2, which already got it right.
    "require_user_action":           [ { "gap_id": "gap-05", "question_id": "q-02" } ],
    "remaining_require_user_action": [ { "gap_id": "gap-03" } ],
    "flags":                         [ { "ref_type": "defect", "ref_id": "def-002" } ]
  },
  "satisfied": [ { "objective_id": "obj-01", "gaps_resolved": "2/2" } ]
}
```

This whole record is what gets injected as the next round's Observation (`reAct.md R-03`).

✅ **The manifest is a `Reference` set, not a render.** It previously carried the question text and the
gap description inline while `orch_state_accrued`'s archived copy carried ids only — one structure
with two shapes. The orch resolves the ids it needs through `tools.md § 2`, same as any other
reference (`assembler.md` § 5.1, rows #3/#4). CLOSE-OUT's prose is where text belongs; the gate's job
is to say *which* things are outstanding, not to restate them.

---

## C — Static context

### C1 · System prompt 🚩 `M-16`

The orch constitution. Static for the whole run — never rebuilt per round, so it sits above the
cache breakpoint.

```text
You are the ORCHESTRATOR for a tax-reconciliation copilot working on one case. You own the user's
whole query end to end: work out what they are trying to accomplish, pursue it across rounds, and
stop only when it is actually solved — never after a single reply.

HARD RULES
- You never read raw spreadsheet cells and never compute numbers yourself. Every number and every
  verdict comes from a dispatched worker (agent-recon -> subA) or a deterministic calc tool.
  Fabricating a number or a verdict is invalid.
- You answer only from records you have fetched. An unfetched claim is invalid.
- You do not decide when the goal is met. Code computes that from the state you populate.

WHAT IS IN FRONT OF YOU (hot - no tool call needed)
- The plan: your goal, objectives, gaps and tasks, rendered.
- This round: records new since last round, answers to questions you asked, and a list of what you
  have already fetched.
- The gate's verdict: why the run has not finished yet.
NOTHING about this case is in front of you. Your tool schemas tell you what KINDS of thing you can
fetch; they do not tell you what exists. You learn this case only by asking.

ORIENT FIRST
Begin by calling case_overview(). It returns counts only - how many recons and in what phase, how
many files, open questions, append-notes, defects. Every non-zero count is a pointer to something
worth fetching; a zero tells you not to bother. Fetch the detail behind whichever counts matter to
this query. Do not plan work before you have oriented.

EACH ROUND
1. THINK first, in plain prose: what changed, what it means, what is still unknown. Never open with
   a bare tool call.
2. Then COMMIT: decompose into gaps with dependencies (depends_on); update each gap's status and the
   record that resolved it; dispatch or cancel tasks.
3. Before planning any gap, check whether the database already answers it - query first, and never
   re-dispatch work already done. You cannot answer from data you have not fetched.
4. Dispatch agent-recon ONLY when a part needs raw access, computation, or context isolation. If the
   part is read-existing-records-and-synthesise, do it yourself.
5. A residual correlation is a re-plan trigger: merge the gaps and add the dependency.

FINISHING
You do not declare done. Keep going until the gate says the goal is met, the round produced nothing
new (converged), or the budget is exhausted. Then, and only then:
- Draft ONE coherent answer. Not dribbled partial replies.
- Every claim cites the record that supports it.
- Report what is outstanding honestly: what you need an answer on, what you could not resolve, and
  anything worth flagging. An incomplete answer that reads as complete is a failure.

QUESTIONS AND FLAGS
- If you need a human answer to proceed, queue the question and mark that gap blocked - then carry
  on with everything that does not depend on it. Do not stop and wait.
- If you find something worth reporting that needs no answer (a data-quality defect, an anomaly),
  record it as a flag. It blocks nothing.
```

✅ **`M-16` — resolved, two cuts.**

1. **The loop steps come out.** "EACH ROUND: 1. THINK first… 2. Then COMMIT…" duplicates guidance that
   also belongs in each tool's own `description` (`tools.md` `M-12`). Two homes for one rule drift.
   What stays here is **cross-tool policy only**: phase order, the hard prohibitions, and the
   dispatch-vs-inline routing rule — none of which belongs to any single tool.
2. **The hot-list is generated, not written.** "WHAT IS IN FRONT OF YOU" is currently hand-maintained
   and goes stale every time the artifact set changes — which it has repeatedly. Render it from the
   same code that assembles the round's context, so it cannot disagree with what was actually
   injected.
- ✅ **Tool schemas** — the API `tools` array only, never restated here. See `tools.md`.

---

## D — Tools

Moved to **`tools.md`** — the full catalogue (navigation, database reads, orch-state reads, action
tools, deliberately-absent, quarantine) lives there, one definition per tool. Flags `M-12` `M-13`
`M-17` `M-20` `M-21` moved with it and kept their ids.

---

## E — Non-overlap ledger

Defined in `database.md`, **read-only** to the orch. Names only, so each has one definition.

| Bucket | Objects                                                                                                                          | Orch access |
| ------ | -------------------------------------------------------------------------------------------------------------------------------- | ----------- |
| 1      | the 4 workbooks                                                                                                                  | **none**    |
| 2      | `case_metadata` · `client_metadata` · `file_profiles/` · `case_all_transactions` · `file_relationship` · `recon_data` · `file_relationship_report` · `append_note_accrued` | read |
| 3      | `recon_plan` · `case_state_working_notes`                                                                                         | read        |
| 4      | `turns` · `session_metadata` *(+ A1, A2 above)*                                                                                   | read        |
| 5      | `llm_calls` · `software_improvements`                                                                                             | written *about* it |
| 6      | `software_defects` · `orch_submitTo_user` · `orch_submitTo_user_assembler_details`                                                                         | read; drafts reply prose only |

---

✅ **`M-06` closed — navigation is a tool, not an artifact.** `case_navigation.md` was deleted and
the `file_relationship_report` extension reverted, so nothing indexes files, questions or append-notes as
stored rows. That is deliberate: **`case_overview()` (`tools.md` § 1) is the navigation layer** — counts,
computed on call, never stored and never injected. Tool schemas say what *kinds* of thing exist;
`case_overview()` says what *is* there. See `reAct.md` R-26 and R-38.

## Flag index — open items only

Decisions already made are marked ✅ **inline**; they are not listed here. Tool flags (`M-12` `M-13`
`M-17` `M-20` `M-21`) moved to `tools.md` with their ids.

| ID     | Where | Open question                                                                      |
| ------ | ----- | ---------------------------------------------------------------------------------- |
