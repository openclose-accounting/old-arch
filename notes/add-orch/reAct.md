# ReAct loops — agent architecture

Control flow **and context injection**: what runs when, and what is in front of the model at each
phase.

**Scope discipline:**

- **This doc** — the loops (phases, ordering, enforcement, exits), **what gets injected where**, and
  **the component map and registry** (§ 0 · § 0.1) — the one place every component is named.
- `orch-memory.md` — a straight reference for orch-owned artifacts. Definitions only, no plan.
- `database.md` — case/session data. Facts live there; never redefined here.
- `tools.md` — the tool catalogue: every tool the orch can call.
- `assembler.md` — how a `Reference` becomes a record: the registry, PUSH/PULL, the boundary register.
- `dashboard.md` — what is **not yet true**: provisioning, code-behind-spec, and deferred decisions.

> **Legend.** ✅ = decided · 🚩 = open, **each carries an ID** (`R-nn`) — full index at the end.

---

## 0 · The whole system, one picture

**One diagram, every component, named.** Five runtime layers over one store. Every box is a
**named component** — § 0.1 is the registry that says where each one lives and what it owns — and
every labelled edge is what actually travels across a boundary. Downstream carries an **id**;
upstream writes a **record**, and that write is the trigger (§ 2.3).

```mermaid
flowchart TD
    HUMAN([accountant])

    subgraph FRONTEND ["FRONTEND · Next.js — reads the database, never an agent"]
      CASEPAGE["<b>CasePage</b> — the parent<br/>one page; every pane is a URL param"]
      WORKSPACEPANE["<b>WorkspacePane</b> — what the system concluded<br/>PlanStrip · ReconCard · FindingsFeed"]
      QUESTIONSQUEUE["<b>QuestionsQueue</b> — the lightning round<br/>one open question presented at a time"]
      QUESTIONCARDS["<b>QuestionCard</b> · <b>PlanApprovalCard</b> · <b>MatchReviewCard</b><br/>each writes a turn, never a question row"]
      CHATPANE["<b>ChatPane</b> — the conversation<br/>composer · reply-chunk polling"]
      FILEPANE["<b>FilePane</b> · <b>CaseDataView</b><br/>raw grid · TransactionsList"]
      CASEPAGE --> WORKSPACEPANE
      CASEPAGE --> CHATPANE
      CASEPAGE --> FILEPANE
      WORKSPACEPANE --> QUESTIONSQUEUE
      QUESTIONSQUEUE --> QUESTIONCARDS
    end

    subgraph CLIENTAPI ["CLIENT-API · FastAPI — the only door into an organization's database"]
      ROUTERS["<b>routers</b> — chat · workspace · records<br/>files · cases · members · settings · webhooks"]
      ROUTINGPY["<b>routing.py</b> — control plane<br/>organization → its own Postgres project (T-01)"]
      ROUTERS --- ROUTINGPY
    end

    subgraph ORCHLAYER ["ORCH — decomposes and routes. Never touches a number."]
      INTENTCLASSIFIER{{"<b>intent-classifier</b><br/>answer · new query · pleasantry · ambiguous"}}
      ORCHRUN["<b>trigger</b> → <b>drive</b><br/>thread resume · wake guard · no claim"]
      ORCHOBSERVE["<b>observe</b> — 1 · OBSERVE<br/>code assembles the round, idempotent"]
      ORCHLOOP["<b>run_round</b> — 2 · THINK ⇄ 3 · COMMIT<br/>reads keep you in THINK; the first action tool ends it"]
      ORCHREADTOOLS["<b>ReadTools</b> — 23 reads<br/>case_overview first · every read hits fetched[]"]
      ORCHACTIONTOOLS["<b>ActionTools</b> — 8 effects, zero data<br/>set_objectives · amend_gaps · update_gap<br/>assign_task · cancel_task · ask_user<br/>submit_to_critic · synthesize_and_reply"]
      ORCHGATE["<b>orch-gate</b> — 4 · GATE, code only<br/>verdict + outstanding manifest"]
      ORCHCLOSEOUT["<b>closeout</b> — 5 · CLOSE-OUT<br/>draft → critic → assemble → emit"]
      ORCHSTATE[/"<b>orch_state</b> · <b>orch_state_accrued</b><br/>orch_plan (gaps) · tasks · fetched[] · rounds"/]
      ORCHRUN --> ORCHOBSERVE --> ORCHLOOP
      ORCHLOOP --- ORCHREADTOOLS
      ORCHLOOP --- ORCHACTIONTOOLS
      ORCHLOOP --> ORCHGATE
      ORCHGATE -->|"not satisfied"| ORCHOBSERVE
      ORCHGATE -->|"satisfied"| ORCHCLOSEOUT
      ORCHLOOP --- ORCHSTATE
    end

    subgraph AGENTRECONLAYER ["AGENT-RECON — proposes relationships, runs them, makes the matches code could not"]
      RECONOBSERVE["<b>observe</b> — code, re-run after every write<br/>relationships · plan · files · approval<br/>append-notes · questions_answered[]"]
      RECONTASKLOOP["<b>agent_recon.run</b> — the task loop<br/>THINK is the only model call"]
      RECONREADTOOLS["<b>task-loop reads</b> — 9<br/>get-relationship · query-relationships · get-recon-plan<br/>query-matches · query-unmatched · get-file-profile<br/>get-fidelity-snapshot · get-working-notes · get-append-note-accrued"]
      RECONWRITETOOLS["<b>task-loop writes</b> — 8<br/>propose-relationship · propose-plan · amend-plan<br/>run-rules · start-batches · ensure-file-profiled<br/>append-note · add-case-state-working-note"]
      RECONGATE["<b>agent-recon-gate</b> — code only<br/>returned · blocked · failed"]
      RECONCHECKOUT["<b>checkout</b> — promote on residual_gap: null<br/>then write recon_agent_submitTo_orch"]
      RECONOBSERVE --> RECONTASKLOOP
      RECONTASKLOOP --- RECONREADTOOLS
      RECONTASKLOOP --- RECONWRITETOOLS
      RECONWRITETOOLS -->|"every write re-observes"| RECONOBSERVE
      RECONTASKLOOP -->|"stops calling tools"| RECONGATE --> RECONCHECKOUT
    end

    subgraph VALUERECON ["VALUE-RECON · code — no model outside the batch loop"]
      PHASE0["<b>phase0</b> — approve a proposal<br/>writes file_relationship from the plan entry"]
      RULES["<b>rules</b> — grouping · Phase 1 duplicates · Phase 2<br/>every Phase 2 match written as system"]
      COMBOS["<b>combos</b> · <b>space</b><br/>a+b=c candidates · the strike ladder"]
      BATCHLOOP["<b>batches</b> — Phase 3, the batch loop<br/>one batch per fresh context, 20 rows a side"]
      BATCHTOOLS["<b>BatchTools</b> — 4 reads, 4 writes<br/>plusminus-range · get-row · lookup-name · test-sum<br/>make-match · undo-match · flag-ambiguous · append-note"]
      RECONJOBGATE["<b>recon-job-gate</b> — twice<br/>on each make-match, then re-summed at end of run"]
      VERDICT["<b>verdict</b> — computed, never stored<br/>INVALID_OUTCOME · PARKED · GENUINE_VARIANCE<br/>MATCHED_WITH_EXPLANATIONS · MATCHED"]
      RULES --> BATCHLOOP
      COMBOS --> BATCHLOOP
      BATCHLOOP --- BATCHTOOLS
      BATCHTOOLS --> RECONJOBGATE
      RECONJOBGATE --> VERDICT
    end

    subgraph INGEST ["INGESTION · code — runs before any recon exists"]
      P1["<b>p1-sheet-extractor</b><br/>workbook → fidelity + snapshot (Bucket 1)"]
      P2A2["<b>p2a2-case-prep</b><br/>cells → case_all_transactions, with source_cell"]
      P3PROFILER["<b>p3 profiler_scan</b> / build_profiles<br/>file_profiles: headers, date axis, money columns"]
      P1 --> P2A2 --> P3PROFILER
    end

    subgraph STORELAYER ["STORE — the one source of truth; nothing bypasses it"]
      PGSTORE["<b>PgStore</b> / <b>JsonStore</b><br/>write · append · read, by case and id"]
      READMODEL["<b>ReadModel</b><br/>list_questions · orch_findings_log · audit trail"]
      RECONREPOMOD["<b>recon_repo</b><br/>live matches · unmatched · run rows · flags"]
      CASEDB[("B1 quarantine · B2 case data · B3 case state<br/>B4 conversation · B5 llm_calls · B6 deliverables")]
      CHANGEFEED{{"<b>change feed</b> — typed events<br/>record ~20/run · chunk ~200/reply"}}
      PGSTORE --> CASEDB
      READMODEL --> CASEDB
      RECONREPOMOD --> CASEDB
      CASEDB --> CHANGEFEED
    end

    HUMAN -->|"types · clicks a card"| CASEPAGE
    CASEPAGE -->|"one read per pane, over HTTP"| ROUTERS
    QUESTIONCARDS -->|"POST turn: text + answers_question"| ROUTERS
    ROUTERS -->|"every write, database-first"| PGSTORE
    ROUTERS -->|"every read"| READMODEL
    CHANGEFEED -.->|"record + chunk, case-scoped"| CASEPAGE

    PGSTORE -->|"an unhandled turn is the work queue"| INTENTCLASSIFIER
    INTENTCLASSIFIER -->|"new query / answer · turn-042, never the text"| ORCHRUN
    ORCHACTIONTOOLS -->|"assign_task: gap_id + relationship_ids + dispatch<br/>on redispatch, OBSERVE also carries the answered set"| RECONOBSERVE
    ORCHACTIONTOOLS -->|"ask_user: the assembled set — one question per row"| PGSTORE
    RECONWRITETOOLS -->|"run-rules · start-batches — a function call, no trigger"| RULES
    RECONCHECKOUT -->|"recon_agent_submitTo_orch: gate + produced[] + questions_requested[]"| PGSTORE
    PGSTORE -.->|"the write is the trigger"| ORCHRUN
    ORCHCLOSEOUT -->|"orch_submitTo_user + an assistant turn"| PGSTORE
    RECONWRITETOOLS -.->|"question_request note — agent-recon never speaks to the user"| ORCHREADTOOLS
    ORCHREADTOOLS -.->|"pull"| READMODEL
    RECONREADTOOLS -.->|"pull"| RECONREPOMOD
    BATCHTOOLS -.->|"read + write matches"| RECONREPOMOD
    P3PROFILER -.->|"profiles · transactions"| PGSTORE
    PHASE0 -.->|"on an approved plan_approval answer"| PGSTORE

    classDef model fill:#E5EBF4,stroke:#27508C,stroke-width:2px,color:#161C26
    classDef code fill:#E4EFE8,stroke:#1E6E4B,stroke-width:2px,color:#161C26
    classDef data fill:#F6E7DF,stroke:#A8492A,color:#161C26
    classDef plain fill:#FFFFFF,stroke:#5A6675,color:#161C26
    class ORCHLOOP,RECONTASKLOOP,BATCHLOOP model
    class ORCHOBSERVE,ORCHGATE,ORCHCLOSEOUT,ORCHRUN,RECONOBSERVE,RECONGATE,RECONCHECKOUT,PHASE0,RULES,COMBOS,RECONJOBGATE,VERDICT,P1,P2A2,P3PROFILER code
    class CASEDB,PGSTORE,READMODEL,RECONREPOMOD,ORCHSTATE,CHANGEFEED data
    class HUMAN,CASEPAGE,WORKSPACEPANE,QUESTIONSQUEUE,QUESTIONCARDS,CHATPANE,FILEPANE,ROUTERS,ROUTINGPY,INTENTCLASSIFIER,ORCHREADTOOLS,ORCHACTIONTOOLS,RECONREADTOOLS,RECONWRITETOOLS,BATCHTOOLS plain
```

**How to read it.** Solid edges are control — something is asked for, or handed over. Dotted edges
are resolution — a component pulling a record it was given a pointer to, or the change feed pushing
one out. The three model loops are blue, code is green, the store and its projections are orange.
There is no edge from any agent to the frontend and none between the two agents: every such line
goes through the store, which is § 2.1 made visible.

**What each layer may decide** (§ 14 in full): the orch decomposes and routes but never judges a
number; agent-recon proposes which files to reconcile and makes the matches code could not, each
checked by code and reviewed by the user; code runs Phases 1–2 and every check. **Only code
produces a verdict**, at every level.

---

## 0.1 · Component registry

✅ `**R-124` · Every component has one name, and the name mirrors the artifact it owns.** The picture
used to be four *layers* while the code had become a few dozen *components*, so nothing said which box
a defect belonged to — and a question about, say, where question-ordering lives had no answer shorter
than a grep. This registry is the join: one row per component, its home in the tree, and the one thing
it owns. The naming rule is the project's own — spell the artifact out in full, so a reader who knows
the table knows the component (`CLAUDE.md`). Pre-existing LLM-facing names are **not** retrofitted:
`assign_task`, `ask_user`, `make-match` and the three gates keep the names already documented and, in
some cases, already in a live database enum.

The registry is a **map, not a wish list**: every row below except the one marked ⏳ exists in the tree
today. (`R-134` records one place the doc had drifted ahead of the code; since closed.)

**Frontend** — `frontend/`, and it knows nothing about agents.


| Component            | Home                                                | Owns                                                                        |
| -------------------- | --------------------------------------------------- | --------------------------------------------------------------------------- |
| `CasePage`           | `app/case/[id]/page.tsx`                            | the two fetch waves and which panes exist; every pane is a URL param        |
| `WorkspacePane`      | `components/workspace/workspace-pane.tsx`           | the centre pane — what the system has concluded                             |
| `QuestionsQueue`     | `components/workspace/questions-queue.tsx` ⏳        | the **lightning round**: which single open question is answerable (`R-129`) |
| `QuestionCard`       | `components/workspace/question-card.tsx`            | **one** question and its answer box — never two (`R-136`)                   |
| `PlanApprovalCard`   | `components/workspace/plan-approval-card.tsx`       | one `plan_approval` question — approve, or amend in free text               |
| `MatchReviewCard`    | `components/workspace/match-review-card.tsx`        | one `match_review` question — accept / reject per match                     |
| `ReconCard`          | `components/workspace/recon-card.tsx`               | one `file_relationship` row, where it stands                                |
| `ChatPane`           | `components/workspace/chat-pane.tsx`                | the composer, and polling `reply_chunks[]` while a reply is open            |
| `FilePane`           | `components/workspace/file-pane.tsx`                | the raw grid of the selected file                                           |
| `CaseDataView`       | `components/workspace/case-data-view.tsx`           | the extracted rows — `TransactionsList`, not the grid                       |


**Client-api** — `backend/services/client-api/`. The only door into an organization's database.


| Component    | Home                    | Owns                                                                          |
| ------------ | ----------------------- | ----------------------------------------------------------------------------- |
| `routers`    | `clientapi/routers/`    | one module per surface; `chat.post_turn` is the only writer of a `turns` row   |
| `routing.py` | `backend/store/routing.py` | organization → its own Postgres project, credentials by reference (`T-01`) |


**Orch** — `backend/harness/orch/`. Five phases per round (§ 3).


| Component        | Home              | Owns                                                                      |
| ---------------- | ----------------- | ------------------------------------------------------------------------- |
| `intent-classifier` | `intent.py`    | *answer, new ask, pleasantry or ambiguous* — code first, LLM only if code cannot (`R-72`) |
| `trigger` / `drive` | `run.py`       | the wake, the thread it belongs to, and marking the turn handled          |
| `observe`        | `observe.py`      | Phase 1 — the round's input, assembled by code (`R-02`)                   |
| `run_round`      | `loop.py`         | Phases 2–3 — THINK ⇄ read tools, and the transition COMMIT makes (`R-78`) |
| `ReadTools`      | `tools_read.py`   | every read, its memo, and the `fetched[]` ledger entry (`R-121`, `R-122`) |
| `ActionTools`    | `tools_action.py` | the 8 effects, and the dispatch-layer refusals that enforce phase order   |
| `orch-gate`      | `gate.py`         | Phase 4 — the verdict and the outstanding manifest (`R-08`)               |
| `closeout`       | `closeout.py`     | Phase 5 — draft, critic, assemble, emit (`R-12`)                          |
| `orch_findings_log` | `findings.py`  | the append-only view over three sources, and `restates` (`R-31`)          |
| `orch_state`     | `state.py`        | the structure `goal_met(state)` reads; the model never sees it (`R-79`)   |
| `trace`          | `trace.py`        | the `orch_trace` write (B5) — one row per observe/read/action/gate/critic/dispatch/emit event, entity-tagged |
| `worker`         | `worker.py`       | draining unhandled turns across cases                                     |


**Agent-recon** — `backend/harness/agents/`. Two loops (§ 9).


| Component            | Home                                  | Owns                                                                  |
| -------------------- | ------------------------------------- | --------------------------------------------------------------------- |
| `observe`            | `recon_adapter.py::observe`           | the task's whole view, re-assembled after every write (`R-94`)        |
| `agent_recon.run`    | `agent_recon.py`                      | the task loop, its two read pools and its tool-call cap               |
| `task_tools`         | `recon_adapter.py::task_tools`        | the 9 reads and 8 writes of the task loop (§ 9.5)                     |
| `agent-recon-gate`   | `recon_adapter.py::agent_recon_gate`  | returned · blocked · failed, and the `blocked_on` reference (`R-98`)  |
| `checkout`           | `recon_adapter.py::checkout`          | promotion on `residual_gap: null`, then the submission (`R-120`)      |


**Value-recon** — `backend/value_recon/`. Code, except the batch loop's own model call.


| Component          | Home             | Owns                                                                      |
| ------------------ | ---------------- | ------------------------------------------------------------------------- |
| `phase0`           | `phase0.py`      | approving a proposal into a `file_relationship`, and the params it carries |
| `rules`            | `rules.py`       | grouping, Phase 1 duplicates, Phase 2 rule matching                       |
| `combos` · `space` | `combos.py` · `space.py` | the pre-prepared a+b=c list, and each row's strike range          |
| `batches`          | `batches.py`     | Phase 3 — one batch per fresh context, and the run's end condition        |
| `BatchTools`       | `batch_tools.py` | the 4 reads and 4 writes a batch may call, and every `make-match` refusal |
| `recon-job-gate`   | `gate.py`        | the per-write check, and the end-of-run re-sum from the source rows       |
| `verdict`          | `verdict.py`     | the relationship's verdict, computed and never stored (§ 9.7)             |
| `replay`           | `replay.py`      | the dry-run flip rate — monitoring, never a gate                          |


**Ingestion** — `backend/services/`, plus `backend/pipeline/`. Runs before any recon exists.


| Component            | Home                              | Owns                                                       |
| -------------------- | --------------------------------- | ---------------------------------------------------------- |
| `p1-sheet-extractor` | `services/p1-sheet-extractor/`    | workbook → fidelity and snapshot, the Bucket 1 quarantine  |
| `p2a2-case-prep`     | `services/p2a2-case-prep/`        | cells → `case_all_transactions`, each row keeping `source_cell` |
| `p3 profiler_scan`   | `services/p3-reconciliation/`     | `file_profiles` — headers, date axis, money columns        |


✅ `**R-134` · Closed: the appendix's recon compiler, and the planner world it belonged to, are gone.**
Opened 2026-09-17 because appendix § 2.2 called `pipeline/recon_compiler.py` ✅ BUILT and no such file
existed. Closed 2026-09-18 without deciding whether it was reverted or never landed, because the
question stopped mattering: `pipeline/recon_specs.py`, `pipeline/measures.py`, `contracts/recon_spec.py`
and the tie catalogue were all deleted with the tie world. That compiler turned *measures* into cell
coordinates for a planner, and value-recon has no measures and no planner — agent-recon names files and
columns directly (`recon-crux.md` Phase 0). Appendix § 2.2 is history, not a spec.

**Store** — `backend/store/`. Nothing bypasses it (§ 2.1).


| Component     | Home             | Owns                                                                  |
| ------------- | ---------------- | --------------------------------------------------------------------- |
| `PgStore`     | `pg_store.py`    | write · append · read against an organization's Postgres              |
| `JsonStore`   | `json_store.py`  | the same port over files, for tests and dev parity                    |
| `ReadModel`   | `read_model.py`  | the read-side queries and views — `list_questions`, the audit trail   |
| `recon_repo`  | `recon_repo.py`  | live matches, unmatched rows, run rows, flags                         |
| `refs`        | `refs.py`        | the `ref_type` enum, closed against the resolver set (`assembler.md`) |

---

## 0.2 · Hot vs tools, and the bucket vocabulary

Every phase section splits two ways:

- **Hot** — always injected, no tool call. The model has it whether it asks or not.
- **Tools** — everything else. A tool either *fetches* something not injected, or *does* something.

Every table groups its rows into **buckets** — the same vocabulary across all phases:


| Bucket           | Holds                                                         |
| ---------------- | ------------------------------------------------------------- |
| **system**       | the constitution and the ask — static framing                 |
| **tools**        | tool schemas (the affordance layer; payloads are never here)  |
| **navigation**   | `case_overview()` — what exists, as counts                    |
| **conversation** | `chat_compaction`, `questions`                                |
| **case**         | what is true about the case — records, findings (never hot)   |
| **case state**   | evolving case reasoning (`recon_plan`, working notes)         |
| **progress**     | the plan and how far it has got — gaps, tasks, budget, ledger |
| **gate**         | verdict + outstanding manifest                                |
| **output**       | what reaches the user                                         |


✅ `**R-28` — "cold" collapses into "tools".** Everything not injected is reachable only by calling
something, so a separate *cold* axis added nothing: **read tools** (`tools.md` § 2) fetch what
is not hot, **action tools** (`tools.md` § 4) fetch nothing and instead mutate state or dispatch work. The
asymmetry that makes this work: **tool *schemas* are hot, their *payloads* are not.** The model
always knows what it *could* fetch; it never has the contents until it asks — "index, not dump",
applied to the tool layer.

---

## 1 · Why ReAct, and where it applies

ReAct (Yao et al., [2210.03629](https://arxiv.org/abs/2210.03629)) interleaves
`Thought → Action → Observation` in one trajectory. Its finding: reasoning-only (CoT) hallucinates
because nothing grounds it; action-only can't decompose or handle exceptions; interleaving beats
both. The thought is **free-form language**, emitted immediately before each action, conditioned on
the observation just received.

✅ `**R-01` — ReAct applies wherever decisions are *sequential*; the split is retrieval vs dispatch,
not outer vs inner.** Each ReAct thought conditions on the immediately preceding observation, so the
pattern fits anywhere one step's result changes the next step's choice — and does not fit where
several results arrive at once.


| Where                              | Sequential?                                | Pattern                          |
| ---------------------------------- | ------------------------------------------ | -------------------------------- |
| orch **retrieval** (THINK, `R-39`) | yes — each read decides the next read      | **true ReAct**                   |
| orch **dispatch** (COMMIT)         | no — tasks fire in parallel within a round | plan-and-execute-with-replanning |
| agent-recon → `subA` calls         | yes — each verdict decides the next tie    | **true ReAct**                   |


So the orch is *both*, in different phases: it reasons its way through reading, then dispatches a
batch. Forcing strict ReAct on dispatch would cost within-round parallelism for nothing; abandoning
it during retrieval would mean fetching blind.

ReAct's documented failure mode is **repeating the same thought/action** — exactly what a convergence
guard catches. The guard is not a bolt-on fuse; it is the counterweight to this reasoning style's
specific failure.

---

## 2 · Waking the orch — write the query to the database first, then trigger the orch ✅

The query is **written to `turns.jsonl` (`database.md` B4) before the orch is started**, and the orch
is then started with the turn's **id**, not its text:

```
user query ──▶ turns.jsonl  (durable, database.md B4)
                    │
                    └──▶ trigger(turn-042) ──▶ orch fetches turn-042 and starts
```

The two rejected alternatives, named explicitly:

- **Agent-first** — hand the query text straight to the orch, and let the orch write it to
`turns.jsonl` afterwards.
- **Both-at-once** — write to `turns.jsonl` and start the orch in parallel, neither waiting on the
other.

Why database-first beats both:

- **Durability.** If the orch dies mid-run, the query is already in `turns.jsonl` and can be started
again. Under agent-first, a crash before the orch's own write loses the user's message with no
record that it ever arrived.
- `**database.md` already assumes it.** B4 defines `turns.jsonl` as the unified inbound log and says
*"Orchestrator triggers on unhandled turns."* An unhandled turn can only exist if the turn was
written first — so the queue-based trigger it describes requires database-first.
- **Audit.** For an accounting product, *what the user actually asked* must be on record before any
work is done on it, not reconstructed afterwards.
- **Scale.** Unhandled rows in `turns.jsonl` are a work queue any worker can pick up, across many
customers' cases. Passing the text to an in-process orch ties the work to one process on one
machine.

✅ `**R-36` — the start signal carries the string `turn-042`; the orch then calls a read tool to
get that turn's text.** The query text is never passed as an argument. Two consequences: the text has
exactly one home (`turns.jsonl`), and starting the orch twice on `turn-042` reads the same row twice
instead of processing two copies of a message.

✅ `**R-37` — at-least-once delivery, made safe by `answers_turn`.** If a turn is re-triggered
after a crash, the orch finds existing state keyed to that same `answers_turn` and **resumes the
thread** rather than starting duplicate work (`orch-memory.md` M-03). So the turn can be marked
handled at close-out rather than at start, and a crash costs a resume, not a dropped query.

🚩 2026-09-18 — **"at close-out" now means "the instant the reply lands", not "when the driver
returns".** The claim used to run in `trigger()` after `drive()` returned, so any exception between
`closeout.emit` and that return (it was `S.save` in `_attempt_close_out`) left a turn with a reply on
disk looking unhandled, and the worker re-closed-out an already-answered turn on every poll
(`case-001` / `session-5` / `turn-001`, 2026-09-18). The rule now: **the one place `handled_by` is
set is `run._conclude_turn`, and it runs immediately after the user-visible write** — before
`S.save` or any other bookkeeping, whose failure after a reply is logged
(`state.save_failed_after_reply` in `orch_trace`) and not re-raised. `drive()` has exactly two exits,
both concluding: success (`replied`) and failure (`failed` — the last-chance close-out in
`_finish_early` was rejected, so an honest "couldn't verify an answer" reply is emitted instead of the
old silent `reply: None`). An exception before any reply still leaves the turn pending — that is the
resume this rule exists for. `trigger()` on an already-handled turn is a no-op (`already_handled`).
Each conclusion is one `turn.concluded` row in `orch_trace` with its outcome. Stop is one more
conclusion (outcome `stopped`), made by the button itself (`run.stop_session`), not a request for
the loop to notice — in-flight work discovers it before its next model call (`llm_client.check_stop`)
and unwinds to `trigger`, the one place `StopRequested` is caught. Still open: retries of
a turn that crashes the same way every time are unbounded (`PRD.md` `V-05`).
✅ `**R-71` · Resolved — no status field.** Both wakes are pushes on database writes (§ 2.3), and the orch
holds nothing between them, so there is no claim to make and nothing a crash can orphan. A dead
invocation leaves the work looking exactly like work that never started, and invocation N+1 loads the
same `orch_state.json` and continues — N is irrelevant and may not exist. Recording *"N owns this"*
**is** a claim, and it is claims, not crashes, that create orphans. Limits in `R-58`.

✅ `**R-72` · Turn routing — is this message an answer, or a new ask?** A thread can span several turns: the
orch blocks on a question, closes out, and resumes when the human replies at a later turn
(`orch-memory.md` `M-02a` — `answers_turn` is the originating turn, `resumed_by[]` records the rest).
Routing runs **turn → question → recon → thread**, and four cases need a stated rule:


| Case                                                                                                    | Rule                                                                                                                                                                                            |
| ------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Free-text answer with no `question_id`** — the human types "it's a copy-paste bug" as a plain message | The `intent-classifier` (`database.md` Entity — *"router above the orchestrator"*) binds it: exactly one open question on the case → bind to it; more than one → ask which. **The common case** |
| **New query while a thread is blocked**                                                                 | Starts a **new thread**, with its own `orch_state` keyed to its own `answers_turn`. Several live threads per case are allowed                                                                   |
| **One question blocks work in two threads**                                                             | Not a routing conflict. `questions.json` is **case-scoped**, so the answer is stored once and both threads read the same record — wake both, route to neither                                   |
| **An answer arrives after its thread was abandoned**                                                    | Abandoning a gap **withdraws** any question no other live gap blocks on. `withdrawn` already exists in the status enum for exactly this                                                         |


The first two collapse into one decision — *is this an answer or a new ask?* — so one test covers both,
and it is the `intent-classifier`'s job, not the orch's.

The run ends by writing two records: `orch_submitTo_user` (`database.md` B6, the answer plus its assembled
references) and an assistant-type turn appended to `turns.jsonl`. The second is what lets the *next*
query's `chat_compaction` cover this exchange — without it, compaction would see the user's questions
and none of the answers.

---

### 2.1 · Database-first, everywhere ✅

Generalise the rule above: **every component writes to the database before it tells any other
component anything, and the database is the only thing the frontend reads.** No agent talks to the
frontend, and no agent talks to another agent except by writing a record and passing an id.

```
orch / agent-recon / subA ──write──▶  database  ◀──read── frontend
                                          │
                                          └──trigger(id)──▶ the next component
```

What it buys:

- **The frontend never knows agents exist.** It reads `turns`, `orch_submitTo_user`, `questions`,
`recon_data`. Its contract is the schema, not an agent's output format.
- **Nothing happens that is not recorded.** Every side effect has a row behind it — which is the
audit property an accounting product needs, obtained by construction rather than by discipline.
- **Any component can crash.** State is in the database, not in a process, so work resumes rather
than restarts.
- **Inter-agent messages carry ids, not payloads.** One home per fact (`R-36`).

✅ `**R-41` — streaming is wanted, and it does not need a second channel.** Two kinds of streaming,
and only one needs new machinery:

**Progress streaming is already free.** Because every component writes to the database before doing
anything else, the work *is* a stream of writes: a recon result appends, a question appears, a round
record lands. The frontend subscribes to those and shows live progress with no new mechanism and no
agent-to-frontend path.

**Reply prose needs token-level streaming.** CLOSE-OUT generates it in one LLM call, so write it to
`orch_submitTo_user` as **append-only chunks as they arrive**, and let the frontend subscribe to the same feed
it already uses. Database-first still holds: the chunk is written, then read.

The rule that must not bend: **never a channel the database does not also contain.** A stream that
bypasses the record can disagree with it, and in an audit product the record has to be exactly what the
user saw.

✅ `**R-48` — a change feed, on a relational database.** Polling adds latency on every update and load
on every idle session. The database exposes a change feed; components subscribe to it.

**Storage is the real decision here, and it is made: a relational database.** JSON files cannot notify
anyone — filesystem watching does not work across machines — so on files "the write is the trigger"
could only ever be an in-process function call wearing the write as a side effect. A relational store
gives real notification, which is what § 2.3 requires.

**One feed, typed events.**


| `event_type` | Emitted when                                                                                   | Rate                                        |
| ------------ | ---------------------------------------------------------------------------------------------- | ------------------------------------------- |
| `record`     | any record lands — a finished run, a question, a `recon_agent_submitTo_orch` submission        | ~20 per run                                 |
| `chunk`      | one append to `orch_submitTo_user.reply_chunks[]`                                              | **~200 in ten seconds, for a single reply** |


```jsonc
// a feed event — a POINTER for records, the thing itself for chunks
{ "event_type": "record",
  "scope":  { "case_id": "chua-a-2026-02", "thread": "turn-042" },
  "ref":    { "ref_type": "recon", "ref_id": "recon-004" },
  "seq":    14 }
```

✅ `**R-73` · What a chunk is, precisely.** CLOSE-OUT writes the reply prose in one LLM call, and the tokens
arrive progressively. Rather than holding the whole reply until it is finished, each fragment is
appended to `orch_submitTo_user.reply_chunks[]` so the frontend can render text as it appears. The
`reply` field is then the **fold** of those chunks — append-only source, derived projection, the same
shape as A2 → A1 and `orch_findings_log` over its sources. Nothing is mutated in place.

✅ `**R-74` · Why the split matters — the orch would otherwise be woken 200 times by text.** The orch subscribes
to be woken by task completions. Undifferentiated, a single reply's chunk-writes drown that signal
entirely. So consumers subscribe by type:


| Consumer                       | Subscription                                 |
| ------------------------------ | -------------------------------------------- |
| orch, waiting on its own tasks | `thread : turn-042` · `record`               |
| frontend, showing a case       | `case : chua-a-2026-02` · `record` + `chunk` |
| worker pool, looking for work  | `global : unhandled_turns` · `record`        |


Thread scope for the orch is the load-bearing one — otherwise an unrelated case's activity wakes it.

✅ `**R-75` · A `chunk` event carries its text inline, and that is not a payload copy.** A `record` event says
*"recon-004 changed, go read it"*; the subscriber resolves it. A chunk **is** the record — a few tokens
whose only home is that append — so delivering it inline is delivering the record, not duplicating one.
Resolving per-chunk would be 200 round-trips to fetch what the event already is.

**This is the substrate, not a frontend preference.** It was briefly parked as "transport only". That
was wrong: the change feed is **how every component is woken** (§ 2.3), not just how the UI refreshes.
Because the write is the trigger, there is no separate signal to lose — which is exactly what lets
`R-37` need no claim, no lease and no poll. `R-41`'s rule holds throughout: chunks are **written, then
read**, never a channel the database does not also contain.

---

### 2.2 · References, not payloads → `assembler.md`

`R-36` (the trigger carries `turn-042`) and `R-43` (the dispatch carries `recon_id`) are one rule at
two boundaries:

> **A message carries references. Code resolves them.**

The mechanism — the resolver registry, PUSH/PULL binding, the view test, and the register of where the
rule is currently broken — moved to `**assembler.md`** so it has one home instead of being re-derived
per boundary. Flags `R-53` `R-54` `R-55` moved with it and kept their ids.

What stays here is only the loop-level consequence: **no phase of either loop passes a payload to
another component.** OBSERVE injects ids and headline views; COMMIT writes records and hands back
`result_ref`; SUBMIT returns *"a record plus an id"* (§ 9.7). A phase that needs a fact fetches it.

---

### 2.3 · Downstream and upstream — every boundary ✅

§ 2.1 states the rule once; this is it applied in both directions, at every hop. The asymmetry worth
holding onto: **downstream carries an id, upstream writes a record** — and in both cases the thing
that moves is never the payload.

#### The rules, restated in direction form


|                             | **Downstream** (a component asks for work)            | **Upstream** (a component reports work)      |
| --------------------------- | ----------------------------------------------------- | -------------------------------------------- |
| what moves                  | an **id** — `turn-042`, `recon-004`, `tie-004`        | a **record** — written to the database first |
| what triggers the next step | the write of the request                              | **the write of the record itself**           |
| who resolves                | the receiver, if it can fetch (`assembler.md` `R-54`) | the reader, same rule                        |
| separate signal?            | no                                                    | **no — there is nothing to lose**            |


✅ `**R-76` · The write *is* the trigger.** No component sends a notification alongside a write. A change feed
over the database is what wakes the next component, so there is no second step that can fail
independently of the first. This is why `R-37` needs no claim, no lease and no poll — and it is why
`R-48` is the **substrate**, not a frontend preference.

#### Boundary by boundary


| #   | Boundary                   | Direction | Carries                                                                  | Trigger                         |
| --- | -------------------------- | --------- | ------------------------------------------------------------------------ | ------------------------------- |
| 1   | user → orch                | down      | `turn-042` — never the query text (`R-36`)                               | write to `turns.jsonl` (B4)     |
| 1'  | orch → user                | up        | `orch_submitTo_user` + `_assembler_details` (B6), plus an assistant turn | the write; frontend subscribes  |
| 2   | orch → agent-recon         | down      | a `tasks` entry carrying `relationship_ids` (`R-43`)                     | write to `orch_state.json` (A1) |
| 2'  | agent-recon → orch         | up        | `recon_agent_submitTo_orch` (B4) — `gate` + `produced`                   | the write                       |
| 3   | agent-recon → code         | down      | `run-rules` · `start-batches` · the batch tools (§ 9.5)                  | **none — a function call**      |
| 3'  | code → agent-recon         | up        | counts, or a refusal — a return value; the records land in Bucket 2      | **none — a function return**    |
| 4   | agent-recon → profiler     | down      | `file_id`, via `ensure-file-profiled` (§ 9.5)                            | **none — a function call**      |
| 4'  | profiler → agent-recon     | up        | a status; the *records* land in Bucket 2 under `by_entity: profiler`     | **none — a function return**    |


✅ `**R-77` · Boundary 3 is not a component boundary, and that is why it has no trigger.** `run-rules`,
`start-batches` and the batch tools are code called in-process (`R-20`), so their results return rather
than being published. The records they produce land in `recon_data` and `file_relationship.runs[]`,
with the `recon-job-gate`'s verdict on the run. Boundaries 1 and 2 are real component boundaries and therefore
both write-and-wake.

✅ **Binding mode differs by direction at boundary 3, and `R-54` says why.** Downstream is **PUSH** —
`subA_recon` has no tools and cannot fetch, so `assemble_tie_packet` resolves everything at launch.
Everywhere else both directions are **PULL**, because the consumer is an LLM loop that can decide what
it needs. Boundary 1' is the other PUSH: the *user* cannot fetch, which is why
`orch_submitTo_user_assembler_details` exists and `recon_agent_submitTo_orch` needs no equivalent.

#### The full cycle

```mermaid
sequenceDiagram
    autonumber
    actor U as user
    participant DB as database
    participant O as orch
    participant AR as agent-recon
    participant SA as code (Phases 1–3)

    rect rgb(238, 245, 255)
    Note over U,AR: DOWNSTREAM — the ask travels as an id
    U->>DB: write turn-042 to turns.jsonl
    DB-->>O: wake — the write is the trigger
    O->>DB: read turn-042, then case_overview and reads
    O->>DB: assign_task — task entry carries relationship_ids
    DB-->>AR: wake
    end

    rect rgb(240, 240, 240)
    Note over AR,SA: in-process — no triggers at this layer
    AR->>SA: run-rules relationship-004, then start-batches
    SA->>DB: write matches to recon_data, append the run with its gate
    SA-->>AR: counts — a function return
    end

    rect rgb(240, 250, 240)
    Note over AR,U: UPSTREAM — write first, the write wakes
    AR->>DB: write recon_agent_submitTo_orch — gate plus produced refs
    DB-->>O: wake — proceed only if every task this round has returned
    O->>DB: resolve produced refs through read tools
    O->>DB: write orch_submitTo_user and an assistant turn
    DB-->>U: change feed
    end
```



#### The wake guard

An orch invocation holds nothing between wakes — `orch_state.json` is harness-owned and external
(`orch-memory.md` A1), so **any** invocation can continue any thread. There is no live process to
route a wake back to, which is what makes `R-37`'s answer *no claim* rather than *claim carefully*.

When a round dispatches more than one task, each completion wakes; all but the last exit immediately:

```
on wake:
    load orch_state.json
    round_tasks = tasks for the current round
    if any is not returned or failed:  exit      # another wake is coming
    else:                              run the round
```

A **counting barrier**, not a timer — no TTL, no clock. It is code at wake time, the same class as
every other gate here.

🚩 `**R-58` — two limits of the no-claim design, recorded so they are not rediscovered.**
(a) If the last two tasks of a round complete in the same instant, both wakes see "all returned" and
both run the round. Impossible while a round dispatches one task; it arrives with orch-level
concurrency (several tasks in flight) and needs either an atomic check-and-claim or
idempotent rounds.
(b) If an invocation dies having written nothing, no wake re-fires and the work simply stalls — with a
single process that is visible, in a distributed one it is silent. **That is the only case where a
lease would earn its keep**, and it is the escape hatch, not the design.

---

## 3 · Orch Agent Arch

Five phases per round. Code owns 1 and 4; the model owns 2 and 3; phase 5 is both.

```
Round N:
  1. OBSERVE    code assembles the round's input — deterministic, idempotent
  2. THINK      read-only reasoning loop: what changed, what else to fetch
  3. COMMIT     typed tool calls that mutate state / dispatch work
  4. GATE       code routes: another round, or close out
  5. CLOSE-OUT  only when the gate says so — draft → critic → assemble → reply
```

### 3.1 · What actually happens in a round

✅ `**R-39` — THINK loops.** It is not a single prompt. The orch cannot know what to fetch until it
has fetched something: `case_overview()` returns counts, the counts decide which records matter,
those records change what else is worth reading. So THINK is a **read-only ReAct sub-loop** inside the
round:

```
Round N:
  OBSERVE    code assembles context                      no LLM call
  ┌─ THINK ─────────────────────────────────────────────────────────┐
  │  LLM call → thought + read tool call(s)                          │
  │  ← tool results appended to the transcript                       │
  │  repeat while the model keeps calling READ tools                  │
  └──────────────────────────────────────────────────────────────────┘
  COMMIT     the LLM call whose tool_calls are ACTION tools — ends THINK
  GATE       code                                        no LLM call
  CLOSE-OUT  only if the gate says so
```

So a round is **one code step + N LLM calls (N ≥ 1) + one code step**. Phases 2 and 3 are not two
API calls; they are one loop that transitions.

✅ `**R-78` · The phase boundary is the tool class, not a signal.** Read tools keep you in THINK; the first
action tool moves you to COMMIT. Code can detect the transition with no extra machinery and no
model-set flag — the same principle as the gate.

Nothing in THINK mutates state. That is what makes the loop safe to run several times: it is
read-only, so an extra iteration costs tokens and nothing else.

---

## 4 · Orch Context Eng & Read Tools

Phases 1–2: everything that gets information *in front of* the orch, whether injected or fetched.

### 4.1 · Phase 1 — OBSERVE

Assembled **by code**, never fetched by the model. Same state ⇒ same observation, so the loop is
debuggable and resumable.

✅ `**R-02` — three sources.**


| Source    | What it answers                       | Origin                                 |
| --------- | ------------------------------------- | -------------------------------------- |
| **World** | what is true about the case           | database — **read tools only**         |
| **Self**  | what the plan is and how far it's got | orch memory (the plan render)          |
| **Gate**  | why we are still looping              | code — last round's verdict + manifest |


✅ `**R-03` — the gate verdict is the outer loop's Observation.**

In ReAct, `Thought → Action → Observation`, and the **Observation is the environment's response to
the action just taken**. That response is what makes the next thought *grounded* rather than
speculative — it is the entire mechanism.

The orch's outer loop dispatches in parallel, so it cannot be strictly ReAct (`R-01`). But each
round's thinking still has to be grounded in something that came back. Two things do: findings from
dispatched tasks, and **the gate's judgement of where the plan now stands**.

The second is easy to miss, because the gate is *code* rather than a tool. But from the model's side
that distinction does not exist — code is part of the environment, and the gate is the part that
answers "am I done?". So the gate is not merely a control-flow branch; it is the observation that
grounds the next round.

Which is why a bare `false` is useless: the model learns nothing from it and has to re-derive the
deficit by rescanning the whole plan. Reporting *why* hands it a grounded statement of what is
missing:

```
verdict = converged
  require_user_action:            gap-05 → q-02
  remaining_require_user_action:  gap-03 (no task resolved it)
  satisfied:                      obj-01 (2/2 gaps resolved)
```

Now THINK opens from a fact about the world — *gap-05 is waiting on q-02, gap-03 was never
attempted* — instead of a re-derivation. Second-order benefit: every round has a **recorded reason
for continuing**, so a loop that will not terminate is diagnosable after the fact rather than only
observable while it spins.

✅ `**R-04` — round 1 orients, rounds 2+ deliver deltas.** Never re-dump what was already observed;
that is what keeps the transcript append-only and cost flat across rounds.

#### Hot — round 1 (orientation)


| Group            | Artifacts                                       | Defined in                               |
| ---------------- | ----------------------------------------------- | ---------------------------------------- |
| **system**       | system prompt, `user_query`                     | `orch-memory.md` § C1 · `database.md` B4 |
| **tools**        | tool schemas                                    | `tools.md`                               |
| **conversation** | `chat_compaction`                               | `database.md` B4                         |
| **progress**     | `orch_state.json` (inherited plan), `fetched[]` | `orch-memory.md` § A1                    |


`user_query` is the **most recent** user turn, verbatim; everything earlier is in `chat_compaction`.

✅ `**R-26` — retired: there is no pre-fetch, and no case data is hot.** `file_relationship_report` and
pre-fetched records both moved to tools. Round 1 now injects **nothing about the case** — the orch
opens with the prompt, the query, the conversation, its own plan, and the tool schemas. Everything
it learns about this case, it asks for.

Consequences, stated plainly:

- ✅ **The tool catalogue becomes the index.** With `case_navigation.md` deleted and nothing
case-shaped injected, the *only* thing telling the orch what kind of thing exists is the schema
list — which is always hot. That is the `R-28` asymmetry carrying the whole load, and it resolves
the reopened index question (`orch-memory.md` M-06) by taking the third option: **no manifest,
rely on tools.**
- ✅ `**R-38` — resolved by `case_overview()`, a navigation *tool* rather than an artifact.**
Schemas alone say what *kinds* of thing exist, not what *is* there — so the orch would have had to
probe speculatively, and a defect nobody thought to look for would stay invisible. One tool
returning **counts only** closes that: every non-zero count points at something worth fetching,
every zero says do not bother. See `tools.md` § 1.
  Why a tool and not a hot artifact — the reasoning generalises:
  - Live counts in tool *descriptions* would sit in the `tools` array, the **first** cache block, so
  every case edit would invalidate the whole prefix including the system prompt. Worst possible
  placement for the most volatile data.
  - A tool *result* lands at the tail, append-only — cache-safe, and fresh by construction because it
  is computed per call.
  - This holds **even though the orch calls it every run**: same bytes, better position. Injecting it
  would cost an invalidation above; fetching it costs a cache write below.
  Counts are what make it affordable. Rows were the reason `case_navigation.md` was too heavy; a
  count is one integer, and `software_defects: 1` is exactly the signal that was missing.

#### Hot — round N (delta)


| Group            | Artifacts                                        | Defined in            |
| ---------------- | ------------------------------------------------ | --------------------- |
| **system**       | *(unchanged — never re-sent)*                    | —                     |
| **tools**        | *(unchanged)*                                    | —                     |
| **conversation** | `questions` answered since cursor                | `database.md` B3      |
| **case**         | `orch_findings_log` entries **since the cursor** | `orch-memory.md` § B  |
| **progress**     | plan render, `fetched[]`, convergence, budget    | `orch-memory.md` § A1 |
| **gate**         | `orch_gate`                                      | `orch-memory.md` § B  |


✅ `**R-29` — a dispatched task's result is HOT, not cold.** It arrives through `orch_findings_log`.
Gating it behind a fetch would be wrong twice over: the orch *asked* for it, so there is no case
where it does not want the outcome; and in ReAct terms the result **is the observation for the
action the orch just took** — if the consequence of dispatching is not in context, the loop is
broken. What stays cold is *granularity*, not the record: the headline (run, exit, batches) is
injected; the matches themselves are pulled only if needed.

✅ `**R-30` — reads return the LATEST result by default.** `file_relationship.runs[]` is an append-only
time series; the default read is its newest run, history opt-in via `include_history`
(`file_relationship_report` already assumes this). A run never reasons over a stale result
because it fetched an older one.

✅ `**R-31` — resolved by making the log immutable rather than by detecting supersession.** The
problem: the orch pulled recon-004 in round 2, a task updated it in round 4, and the round-2 copy is
still in the transcript. My earlier fix was to mark the older reading superseded. That was wrong on
two counts:

- It requires code to decide which reading is *correct*, and code has no basis for that. A later
reading may itself be the error.
- Marking the earlier one superseded **discards the disagreement**, which is often the most
interesting thing in the round.

So `orch_findings_log` (`orch-memory.md` M-08) is append-only and never edited. When a later entry concerns
a `ref` that appeared earlier, code sets `restates: <earlier seq>` — a **factual** pointer (same ref,
later reading), carrying no correctness claim. The rule the orch is given: *later entries restate
earlier ones for the same ref, so the newest is current; if two disagree, that is a finding — say so,
do not silently pick one.*

✅ `**R-27` — the retrieval ledger must be injected, not just recorded.** Without seeing `fetched[]`
the orch re-pulls records it already has, and the completeness check at close-out cannot tell a
never-fetched entry from a fetched one.

**Amended by R-122** below: a bare pointer says an id was touched, not what the touch found, and
that gap is exactly what kept the orch re-pulling anyway.

✅ `**R-122` — the ledger entry carries the outcome of the read, not just the fact of it.** Bare
`file:file-002` told the model an id had been touched and nothing else — not whether the call
succeeded, came back empty, or refused. A model that cannot tell those apart from the pointer alone
has one way to find out: read it again. So each `fetched[]` entry is now `{ref_type, ref_id,
outcome}`, where `outcome` is a short, tool-shape-aware summary (`"2 sheet(s): Sheet1, Sheet2"`,
`"status=open"`, `"error: no p1 output"`, `"empty"`) computed once at the read tool that produced it
(`tools_read.py::_summarize_outcome`) and updated in place on a later re-read rather than duplicated
— a later reading of the same id can have a different outcome (a task ran between rounds), and the
ledger should say the current one, not every one. Still a pointer, not a copy of the record: the
summary is one line, so the "stays cheap" half of R-27 holds. The system prompt states the
consequence explicitly — an id listed in `Already fetched` is current and re-fetching it is not
warranted absent a task returning or a round committing.

A failed read (`NotFound` or similar) is never recorded: every call site fetches the record first
and calls `_note_fetch` only with what it actually got, so a refusal is never mistaken for "already
fetched" — it simply is not in the ledger, and the model is free to try again or try something else.

✅ `**R-05` — the cursor is a per-source tuple, not a single `seq`.** `orch_findings_log` is a **view** over
three append-only sources (`file_relationship.runs`, `case_state_working_notes`, `append_note_accrued`), so
a `seq` assigned when the view is built is not durable across rebuilds. The cursor records the last
position **in each source**:

```jsonc
"last_seen": { "file_relationship.runs":    { "relationship-004": 3, "relationship-005": 1 },
               "case_state_working_notes":  "wn-014",
               "append_note_accrued":       "note-007" }
```

Exact, survives a rebuild, and well-defined because every source is append-only. Rejected: a
**timestamp** cursor — clocks collide and skew across processes, and under `R-50` several results
commit in the same instant. This matters more than it looks: `entries.length == 0` is the convergence
signal that ends the loop, so a wrong cursor either never converges or converges early and reports an
incomplete answer as complete.

---

### 4.2 · Phase 2 — THINK: a read-only loop, not one call

Mechanics are in **Orch Agent Arch → What actually happens in a round** (`R-39`): THINK is a
read-only ReAct sub-loop, and the first action tool ends it.

✅ `**R-40` — THINK needs a read budget, and it is a flat constant: `_MAX_READS = 40` per round.**
Otherwise the orch can read forever without ever committing.

**A scaling formula was proposed and rejected.** The proposal was
`floor + (per_gap × open gaps)` capped at a ceiling, sized from `case_overview()`. Two reasons it lost:

- **Every other budget in the system is a flat constant** — `_MAX_TURNS = 14` / `_MAX_TOOL_CALLS = 48`
(`agent_recon.py:146`), `_MAX_TURNS = 10` / `_MAX_TOOL_CALLS = 18` (`suba_tie_ai.py:43`),
`max_rounds = 8` (`orch-memory.md` A1). A single scaled budget among flat ones is inconsistency
bought for nothing.
- **A fuse does not need to scale.** It must sit above the ceiling of normal operation and below
runaway. If a small case normally reads 8 and a large one 30, a constant of 40 is a correct fuse for
both — it never binds in normal use either way. The formula would only win if the *runaway
threshold itself* scaled with case size, which is unknowable without telemetry we do not have.

It also removes a flaw in the formula: `open gaps` is set by the **model**, so the orch could widen its
own budget by decomposing into more gaps. A fuse the fused thing controls is not a fuse.

The budget is a **fuse, not an optimiser** — it should never bind in normal operation, only stop a
runaway. Revisit only if telemetry shows one number cannot separate normal from runaway.

**Exhaustion forces COMMIT; it does not abort the round.** Aborting throws away reads already paid
for. Forcing a commit makes the orch act on what it has, which degrades gracefully and leaves a
recorded round. Reuse the existing pattern from `agent_recon.py:283`, which returns the budget message
*as the tool result* rather than raising:

```python
{"error": "read budget exhausted for this round — commit with what you have"}
```

✅ `**R-121` — a cache hit does not spend the fuse.** `ReadTools.call()` already memoizes every read
for the life of the instance (cleared on commit, since a commit is the only thing that can make a
cached read stale). But `loop.py` was charging `_MAX_READS` for a repeat call anyway — the memo saved
the database round-trip, not the budget, so a model that re-asked about the same relationship five
times still burned five of its forty reads finding that out, which is the exact "budget spent on
redundant re-fetching" failure R-40's fuse exists to catch, reproduced by the fuse's own bookkeeping.
Fixed at the dispatch site: `ReadTools.is_cached(name, args)` is checked before the budget test, so a
cache hit both skips the budget check (never blocked by `BUDGET_EXHAUSTED`, even past 40) and does
not increment `result.reads`. This is a **code-level intercept**, not a prompt instruction — it holds
even if the model never reads or ignores `Already fetched` (R-122).

✅ `**R-123` — N consecutive reads that told the model nothing new force a notice, below the fuse.**
`_MAX_READS` (R-40) is deliberately sized to never bind in normal operation, which means a model stuck
re-probing dead ends can spend most of its budget before the fuse says anything. A read counts as
*stale* here if it was a cache hit, returned an error, or came back empty; three stale reads in a row
(`_STALE_READ_STREAK`) inject one forced observation — `prompts.STALE_READS_NOTICE` — telling the
model this is a data gap, not a search problem, and to commit on what it has rather than keep probing.
The streak resets on any genuinely new result and after the notice fires, so a model that heeds it is
not nagged again next iteration, and one still determined to keep probing is not blocked — R-121 and
R-40 are what actually cannot be argued past; this is the cheap early exit that usually makes reaching
either unnecessary.

Content-wise, THINK is plain assistant text: what changed, what it implies, which gaps are now
resolvable inline, what is still unknown, what to dispatch next.

✅ `**R-06` — `assess_progress` is deleted outright, not demoted.** Reasoning must not happen inside
a JSON schema: JSON-mode measurably degrades reasoning, and *"think first, format later"* recovers
most of the loss. So the schema belongs on the COMMIT, never on the thinking.

Nothing is lost, because every field it was going to force is already carried better elsewhere:


| `assess_progress` field       | Now carried by                                                   |
| ----------------------------- | ---------------------------------------------------------------- |
| `objective_restatement`       | the hot plan render — it restates goal + objectives every round  |
| `gaps_open` / `gaps_resolved` | `orch_plan` gap statuses, mutated via `update_gap`               |
| evidence per resolved gap     | `resolved_by`, which the orch-gate already requires              |
| `next_action`                 | the COMMIT calls themselves — `assign_task` *is* the next action |


And the reason to delete rather than demote: it would be a **parallel self-report of progress that
can disagree with the actual state**. The gate reads `orch_plan`; `assess_progress` would say
something *about* `orch_plan`. Two sources of truth for the same question, one of them model-authored
— exactly the divergence the code-computed gate exists to prevent.

#### Hot

Nothing new. THINK reasons over what OBSERVE already placed in context.

#### Tools — read

Everything below is reachable **only** by calling a read tool (`tools.md` § 2). Each call
appends to the retrieval ledger.


| Group            | Artifacts                                                                                                                | Defined in       |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------ | ---------------- |
| **navigation**   | `case_overview()` — counts across every bucket; call this first                                                          | `tools.md` § 1   |
| **case**         | `file_relationship`, `file_relationship_report`, `recon_data`, `case_all_transactions`, `file_profiles/`, `append_note_accrued` | `database.md` B2 |
| **case state**   | `recon_plan`, `case_state_working_notes`                                                                                 | `database.md` B3 |
| **deliverables** | `software_defects`, `orch_submitTo_user`                                                                                 | `database.md` B6 |
| **progress**     | full gap detail, `orch_working_notes` history, prior-round records                                                       | `tools.md` § 3   |
| **quarantine**   | raw cells — **no tool exists**                                                                                           | `database.md` B1 |


✅ `**R-35` — the orch's own state is tool-gated too, not just the database.** The hot plan
render is deliberately terse (it is *recitation* — it keeps the goal in recent attention). Detail
behind it — a gap's `resolution_plan`, its full evidence list, working notes older than the last few,
anything from a previous round — is fetched, not injected. Same "index, not dump" rule the orch
applies to the case, applied to itself.

---

---

## 5 · Orch Action

Phase 3: the only phase that changes anything.

### 5.1 · Phase 3 — COMMIT: typed calls only

The state mutations and dispatches that follow from THINK. Schema-validated; malformed output is
rejected and retried at the tool layer.

✅ `**R-79` · The model never sees `orch_state.json`, and never rewrites it.** It emits typed patches and
reads back a *rendered plan* (§ OBSERVE, round N). The store exists for `goal_met(state)` — a code
predicate needs structure — not for the model. This is the split that replaced the old
"state JSON lives in the prompt" design; see `orch-memory.md § A`.

✅ `**R-07` — separation of concerns: THINK is unvalidated prose, COMMIT is validated structure.**
One round produces both, in that order.

#### Tools — action, not data

These fetch nothing; they are effects. Full catalogue: `tools.md` § 4.


| Group            | Calls                                                                                            | Mutates                                     |
| ---------------- | ------------------------------------------------------------------------------------------------ | ------------------------------------------- |
| **progress**     | `set_objectives`, `amend_gaps`, `update_gap`, `assign_task`, `cancel_task`, `orch_working_notes` | `orch_state.json` (`orch-memory.md` § A1)   |
| **conversation** | `ask_user(raised_by[], questions[])` — mints the whole assembled set (§ 10.5 `R-128`)          | `questions` (`database.md` B3), `orch_plan` |


---

### 5.2 · Enforcing think-before-commit

✅ `**R-19`** — mechanical, using machinery `agent_recon.run_loop` already has. It currently rejects
turns producing no terminal call (`agent_recon.py:268`); invert the same check:

```python
if tool_calls and not assistant_msg.get("content"):
    messages.append({"role": "user", "content":
        "State what changed and why before mutating state — a bare tool call is invalid."})
    continue
```

`assistant_msg["content"]` is already captured ("subtext — always shown"); it just isn't *required*.
Requiring it is what makes the loop ReAct-shaped.

---

---

### 5.3 · Audit — does the code match the tables above? (2026-08-27)

The orch's documented catalogue is **not** revised by this pass; this records where the
implementation and the tables have drifted, so the next edit is made from facts.


| Documented                                | In code                                                                                                                                                  | State                                                         |
| ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- |
| `orch_working_notes` as an action (§ 5.1) | **absent** — `tools_action.py` exposes 8 tools and this is not one                                                                                       | ❌ documented, never built                                     |
| —                                         | `submit_to_critic`, `synthesize_and_reply`                                                                                                               | ⚠️ built, not in the § 5.1 table — both are close-out (§ 7.1) |
| `recon_data_report` (§ 4.1)               | `query_recons` — its body *is* `build_recon_report`                                                                                                      | ⚠️ same thing, two names                                      |
| —                                         | `get_case_metadata`, `get_client_metadata`, `get_chat_compaction`, `get_findings_log`, `get_prior_session_reports`, `get_open_questions`, `get_question` | ⚠️ built, not in the § 4.1 table                              |
| raw cells — no tool exists                | no tool exists                                                                                                                                           | ✅ holds                                                       |


**Counts:** 23 read tools and 8 action tools in code. The action split matches the design — the
orch routes and speaks, and nothing there judges a number. The read split has grown past its
table rather than away from its intent.

⚠️ `**R-80` · One asymmetry worth naming, since it is a design question and not drift.** The orch holds
`query_transactions` and `get_transaction`; agent-recon does not. The layer that must not reason
about numbers can read the rows, and the layer whose whole job is deciding which rows to compare
cannot. § 9.5 gives agent-recon `query-unmatched` and `get-row`; whether the orch keeps its own is
open, and the case for removing it is that nothing in § 3–§ 7 needs a transaction.

---

## 6 · Orch Gate

Phase 4: code decides whether the round repeats or the run closes out.

### 6.1 · Phase 4 — GATE: a router, not an exit ✅

The gate does **not** end the run. It routes, and *both* destinations eventually produce output:

```
        ┌─ not satisfied ──────────────────────────────→ another round (back to OBSERVE)
GATE ───┤
        └─ satisfied (any verdict below) ──────────────→ CLOSE-OUT (phase 5)
```

No `declare_goal_achieved` tool. The model *populates* state; code *reads* it.

✅ `**R-81` · No silent exit — every terminating path emits an `orch_submitTo_user`.** An invariant, not a choice: the
original bug was *answered too early*; the opposite failure is *worked and said nothing*.

✅ `**R-08` — two orthogonal axes; do not collapse them into one field.**

**Axis 1 · verdict** — *why the loop stopped.* Exactly one:


| Verdict                    | Predicate state                                       | Reply must be                            |
| -------------------------- | ----------------------------------------------------- | ---------------------------------------- |
| `goal_met`                 | every gap resolved-with-evidence, nothing outstanding | the complete answer                      |
| `goal_met_with_exceptions` | predicate passed, but items outstanding               | the answer **+ the exceptions**          |
| `converged`                | rounds produced nothing new, gaps still open          | partial **+ what remains unexplained**   |
| `budget_hit`               | fuse blew                                             | partial **+ explicit truncation notice** |


🚩 2026-09-18 (later) — **superseded: `stopped` is no longer a verdict.** Stop no longer drafts a
partial reply through the critic — that spent more model calls after the human asked for none, and
it depended on the loop reaching a checkpoint. Stop now concludes the turn directly
(`run.stop_session`, outcome `stopped`, a plain "Stopped." reply) and in-flight work unwinds with no
close-out (§ 2, `R-37`). The paragraph below is the history.

🚩 2026-09-18 — a fifth value, `stopped`, exists but is **not** one of these four and does not
live in `gate.py`'s own `VERDICTS`: the gate never computes it, because a human clicking Stop is
not a judgment about the manifest the way the four above are. `orch.run._finish_early` stamps it
onto an already-computed `GateResult` the same way it stamps the `budget_hit` *fallback* (only
when the gate itself had no opinion) — triggered by `llm_client.check_stop` raising
`StopRequested` from `session_stop_requests` (`database-sql.md`), checked at the top of the round
loop, the THINK loop, agent-recon's task loop, and both of the batch loops. Reply shape: same as
`budget_hit` — partial **+** whatever the manifest says is outstanding, drafted through the
ordinary critic path rather than a stub. It never reaches `orch_state_accrued.verdict` (the
`orch_verdict` enum) for the same reason the `budget_hit` fallback doesn't: neither is ever
passed to the per-round log write, only to that round's close-out and its returned `dict`.


**Axis 2 · outstanding manifest** — *what is unfinished.* Independent of verdict; items co-occur:


| Field                           | Meaning                                                    | Needs the user to…                |
| ------------------------------- | ---------------------------------------------------------- | --------------------------------- |
| `require_user_action`           | gaps blocked on a human answer/decision (+ their `q-` ids) | **answer**, to unblock this run   |
| `remaining_require_user_action` | gaps the run could not resolve — handed over unfinished    | **investigate**, out of run scope |
| `flags`                         | References to defects / append-notes worth surfacing       | nothing — FYI                     |


✅ `**R-09` — confirmed.** `remaining_require_user_action` = unresolved gaps handed to the user
("I couldn't reconcile this, it's yours"), distinct from `require_user_action` (blocked *pending* an
answer).

✅ `**R-82` · The manifest is therefore mechanically derivable from `gap.status` — no judgement, no overlap.**
The two fields partition cleanly because a gap has exactly one status:


| `gap.status`          | Manifest field                            | Why                                   |
| --------------------- | ----------------------------------------- | ------------------------------------- |
| `blocked_on_user`     | `require_user_action`                     | waiting on an answer to proceed       |
| `queued` · `assigned` | `remaining_require_user_action`           | never resolved before the run stopped |
| `resolved`            | — *(cited as evidence in the reply)*      | done                                  |
| `abandoned`           | — *(merged or superseded during re-plan)* | deliberately dropped                  |


`flags` is **not** derived from gaps at all — it comes from `software_defects` / append-notes written during
the run. That is the structural reason it is a third field rather than a gap state (`R-15`).

Note the interaction, which is correct rather than a problem: `converged` and `budget_hit` will
almost always carry a non-empty `remaining_require_user_action` — that is precisely what those
verdicts mean. The axes are doing their job.

Why the axes stay separate: `**converged` and `budget_hit` can also carry all three manifest
fields.** A converged run might hold 2 resolved, 1 blocked, 1 unresolved, plus a defect to report.
One verdict column cannot express that — which is what produced the earlier duplicate `goal_met` row.

✅ `**R-32` — gates are named by entity:** `orch-gate` · `agent-recon-gate` · `recon-job-gate`.
The run-level record is `orch_gate`, which removes the collision with the relationship's
`verdict` enum (`MATCHED`, `GENUINE_VARIANCE`, …) — two different things had one word.

✅ `**R-83` · `tie-gate` was considered and rejected.** Naming the gate after the *artifact* it judges rather
than the *entity* that owns it reads as a second tool sitting inside `subA_recon` — a call embedded in a
call. `R-32`'s rule is right as written: **name it by the entity.** One entity, one gate,
`recon-job-gate`. It holds under the `recon-job` rename too: the gate belongs to that layer,
not to the tie it happens to be judging.

✅ `**R-33` — `gaps` renamed to `orch_plan`.** It is the orchestrator's **high-level** plan;
`recon_plan` (`database.md` B3) is agent-recon's **detailed per-recon todo**. Two plans at two
altitudes, now named so. Entries keep the `gap-` id prefix — a plan is a list of gaps to close, and
`plan-NN` is already taken by `recon_plan` entries.

✅ `**R-34` — closed: `phase` is already scoped by its owner, same as the gates.** The three uses are
`recon_plan.phase`, `session_metadata.phase`, and this doc's loop phases. The first two are always
written with their artifact prefix, so they cannot be confused; the loop phases are prose and now
carry explicit numbers (§ 4.1–7.1). This is `R-32`'s rule — **name it by the entity or artifact that
owns it** — applied to a field instead of a gate, so no separate fix is needed.

✅ `**R-10` — naming.** `goal_met_with_exceptions` mirrors the existing
`recon_plan.phase: tied_with_open_exception` — same concept one level up, so the vocabulary rhymes.
**Not** `blocked_on_user`: that is already a *gap status*, and reusing it as a run-level verdict
overloads one term across two scopes.

✅ `**R-11` — store the verdict per round in `orch_state_accrued.json`, until the fold exists.**

The verdict is derived from the manifest, which is derived from gap statuses, so it is always
recomputable from `orch_plan` — *except* that `orch_state.json` is overwritten every round. After round
5, the gap statuses that produced round 3's verdict are gone, so round 3's verdict is unrecoverable
unless it was written down at the time. For a product where "why did the system stop here?" may be
asked months later, that history is worth one enum and a small manifest per round.

It becomes redundant once `M-15` (`A1 = fold(A2)`) is built: A2 would then hold the patches, any round
could be replayed, and the verdict recomputed. So this is a **decision with an expiry** — store it now,
drop the stored copy when the fold lands, and never treat the stored value as authoritative over a
replay.


| Group        | Reads                                                   | Writes                                                    |
| ------------ | ------------------------------------------------------- | --------------------------------------------------------- |
| **progress** | `orch_plan`, `tasks`, `objectives`, convergence, budget | convergence, budget (`orch-memory.md` § A1)               |
| **gate**     | —                                                       | round record, `orch_gate` (`orch-memory.md` § A2, `R-11`) |


---

---

## 7 · Orch Submit

Phase 5: the only phase that produces user-facing output.

### 7.1 · Phase 5 — CLOSE-OUT: the only phase that speaks

Reached only via the gate. Same THINK→COMMIT discipline, different job.

✅ `**R-12` — the close-out sequence:**

```
THINK      how do the resolved gaps actually answer the question?   prose synthesis
COMMIT     draft_reply, claims bound to evidence
CRITIC     one refute-it pass — every claim evidence-bound? responsive?
ASSEMBLE   code builds references[] deterministically
EMIT       orch_submitTo_user
```

✅ `**R-13` — a critic rejection re-opens a gap; it does not spawn a revision loop.** Unsupported
claim or unresponsive answer ⇒ `amend_gaps` ⇒ the verdict flips ⇒ back to phase 1. The critic needs
no control flow of its own; it feeds the existing gate. This also keeps it honest: it cannot approve
its way to done, only add work.

✅ `**R-14` — `synthesize_and_reply` is a terminal tool, the exact pattern behind the original bug**
(`agent_recon`'s `closed_with_core_text`). Guard it in **code**: reject the call unless the gate has
fired *and* the critic passed. Keep it in the static `tools` array — gate at the dispatch layer so
the tool list never churns and the model cannot argue its way into submitting early.


| Group        | Reads                      | Writes                                                                                                                         |
| ------------ | -------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| **gate**     | `orch_gate`                | —                                                                                                                              |
| **progress** | `orch_plan`, `resolved_by` | `synthesis` (`orch-memory.md` § A1)                                                                                            |
| **tools**    | —                          | `submit_to_critic`, `synthesize_and_reply` (`tools.md` § 4)                                                                    |
| **output**   | —                          | `orch_submitTo_user`, `orch_submitTo_user_assembler_details`, `software_defects`, `append_note_accrued` (`database.md` B6, B2) |


#### Speaking to the user — two mechanisms, one gate concern ✅


| Kind                  | Needs an answer? | Effect on the gate                           | Home                                                |
| --------------------- | ---------------- | -------------------------------------------- | --------------------------------------------------- |
| **Blocking question** | yes              | gap → `blocked_on_user` (counts as not-open) | question record; `require_user_action`              |
| **Non-blocking flag** | no               | **none** — output, not state                 | `software_defects` (B6) / append-note (B2); `flags` |


✅ `**R-15` — do not model flags as blocked gaps.** A reportable defect (the `SUMMARY!E22`
copy-paste-bug class) blocks nothing; as a blocked gap the gate would wait forever on an answer that
never comes. Flags are reply *content* plus a DB write; questions are plan *state*.

✅ `**R-16` — implemented.** A blocking question may be a *decision*, not a fact ("treat this as
waived?"), and `questions.json` now carries `kind: fact | decision` (`database.md` B3) — so decisions
have a route. `recon_plan.phase` already had `waived` / `tied_with_open_exception`.

✅ `**R-17` — `ask_user` is a state-setter; the run never suspends.** Confirmed, and it is just
database-first (§ 2.1) applied to questions. The full cycle:

```
ask_user  ──▶ writes one questions row PER QUESTION (B3, one question each — R-136)
              + marks every gap named blocked_on_user
              │
              └──▶ QuestionsQueue reads questions.json, shows ONE open question
                      │
                      user answers ──▶ written to turns.jsonl + questions.answer
                                          │
                                          └──▶ trigger(turn-NNN) ──▶ orch starts again
```

**Where the question came from is § 10.5.** This section is the *asking*; the relay that carries a
question up from agent-recon, combines it, presents it one at a time and hands the answer back
verbatim is its own contact point (`R-125`–`R-136`).

The orch that starts again is **not a fresh run** — `answers_turn` still points at the original query,
so `orch_state.json` is found and the thread **resumes** with its plan and evidence intact
(`orch-memory.md` M-03). The answer arrives as an ordinary `orch_findings_log` entry; the blocked gap
unblocks; THINK proceeds. No pause primitive, no suspended process, no timeout to manage.

Note the symmetry: an answer enters the system by exactly the same path as the original query — write
to the database, then trigger with an id. One mechanism, not two.

✅ `**R-18` — the reply surfaces what is outstanding, and hides how the work was done.**

The answer first, then up to three labelled sections drawn straight from the manifest:


| Section             | From                            | Present when |
| ------------------- | ------------------------------- | ------------ |
| **I need from you** | `require_user_action`           | non-empty    |
| **Left unresolved** | `remaining_require_user_action` | non-empty    |
| **Worth flagging**  | `flags`                         | non-empty    |


**Not included:** rounds used, hypotheses tested, tools called, which gate fired, why the loop
stopped. All of that lives in `orch_state_accrued.json` for audit — it is not the user's problem.

Worked example — card family reconciled, Feb 5/11 unexplained, `q-02` blocking recon-007, one defect:

> The card family ties for February except Feb 5 and Feb 11 (RM1,736 and RM2,051 outstanding).
>
> **I need from you:** is `SUMMARY!E22` a real check or a copy-paste bug? This blocks recon-007.
> **Left unresolved:** Feb 5 and Feb 11 card residuals — swap-netting explains Feb 6/7/16 but not these.
> **Worth flagging:** `SUMMARY!E22` is a hardcoded value where a formula is expected (def-002).

Rejected: **answer-only** is dishonest by omission — "except Feb 5 and Feb 11" inside a sentence does
not convey *unexplained* as opposed to *explained and small*. **Answer-plus-workings** leaks the
machinery and invites a conversation about the agent rather than about the books.

🚩 `**R-47` — the cost of this choice: every partial answer reads as a failure report.** Three
bolded sections under a one-line answer looks like "mostly didn't work" even on a good run. The fix is
presentational — collapse the sections in the UI, show counts by default — not to drop the content.
Needs a UI decision, not a content one.

⏸ **Parked deliberately.** The *content* decision is settled — `R-18` Option B, and the worked example
above fixes the shape. What is left is how a UI renders three sections, and no backend artifact depends
on the answer: `orch_gate.manifest` produces the same three lists either way. Deciding it now would be
guessing at a frontend that does not exist yet, and the guess would be worth nothing when it does.
Nothing in the dependency chain runs through this.

---

## 8 · Reconciliation mechanism → `recon-crux.md`

How two sets of files are matched row by row is defined in [`recon-crux.md`](../recon-crux.md): the
Phase 0 params, Phase 1 duplicates, Phase 2 rule-based matching, Phase 3 agent-recon, grouping and
rounding, the gate, and what is stored. This doc covers how agent-recon runs it (§ 9) and how the
orch reaches agent-recon (§ 10).


| recon-crux phase                      | Run by                                  | Started by                               | Here   |
| ------------------------------------- | --------------------------------------- | ---------------------------------------- | ------ |
| Phase 0 — params                      | agent-recon proposes, the user approves | `propose-relationship` · `propose-plan`  | § 9.3  |
| grouping, Phase 1, Phase 2            | code                                    | `run-rules`                              | § 9.5  |
| Phase 3                               | agent-recon, one batch at a time        | `start-batches`                          | § 9.4  |
| gate                                  | code                                    | on each write, and at the end of the run | § 13.3 |


The earlier pipeline (batcherMatcherOrder — batcher, `matcher_job`, matcher) is archived in
[`archive/batcherMatcherOrder.md`](../archive/batcherMatcherOrder.md).

---

## 9 · Agent-Recon

> Absorbs former §§ 9–12 (Recon Context / Action / Gate / Submit), which were one layer described
> in four places. § 13–§ 16 keep their numbers so existing cross-references still resolve.

Agent-recon takes a task from the orch and reconciles files using the mechanism in `recon-crux.md`
(§ 8). It proposes which files to reconcile and with which params (Phase 0), starts the code phases
(grouping, Phase 1, Phase 2), and makes the matches code could not (Phase 3). Code checks every match
it writes, and the user reviews every one (`R-42`, § 9.5). It never writes a verdict.

A **relationship** (`file_relationship`) says which files are reconciled against which, with the
approved params. A **match** is one `recon_data` entry. A **run** is one pass of grouping and
Phases 1–3 over one relationship, recorded in `file_relationship.runs[]`.

Agent-recon runs two loops:

1. **The task loop** — one per task. OBSERVE → THINK → WRITE, repeated, then GATE and SUBMIT. It
  proposes relationships, starts runs, and reports back (§ 9.2–§ 9.3).
2. **The batch loop** — Phase 3, inside one run. Code gives agent-recon one batch at a time, each in
  a fresh context (§ 9.4).

---

### 9.1 · Input — the task from the orch

**Orch output** — `assign_task`:

```jsonc
{
  "gap_id":           "gap-01",               // required · gap_ref, must exist in orch_plan
  "relationship_ids": ["relationship-001"],   // optional, may be [] or omitted.
                                              // Empty means no approved relationship serves this
                                              // gap yet — agent-recon proposes one.
  "dispatch":         "Bank statement and invoices uploaded. Reconcile February receipts."
                                              // required · the orch's reasoning, not a copy of a record
}
```

Writes a `tasks[]` entry into `orch_state` (`orch-memory.md` A1):

```jsonc
{
  "id":               "task-001",
  "gap_id":           "gap-01",
  "round":            1,
  "entity":           "agent-recon-001",       // by_entity on everything this task writes
  "relationship_ids": [ { "ref_type": "file-relationship", "ref_id": "relationship-001" } ],   // R-43
  "dispatch":         "…",
  "status":           "queued",                // queued | dispatched | returned | failed
  "gate_errors":      []
}
```

✅ `**R-43` — the task carries ids, not copies.** A re-dispatched task reads whatever the row says
now, so there is one home for a definition and no stale duplicate.

---

### 9.2 · OBSERVE — what agent-recon sees at the start of every pass

Assembled by code from the task and the database. It costs no tool call and no read budget.

```jsonc
{
  "task_id":       "task-001",
  "gap_id":        "gap-01",
  "orch_guidance": "…",                                      // verbatim from dispatch
  "case_period":   { "start": "2026-02-01", "end": "2026-02-28" },   // R-65
  "requested":     ["relationship-001"],                     // resolved from relationship_ids

  "relationships": [                                         // one per requested id, read NOW
    { "relationship_id": "relationship-001",
      "about":   "bank statement <-> invoices",
      "lhs":     [ { "file_id": "file-003", "name": "hlb-feb.xlsx",  "sheets": ["Statement"] } ],
      "rhs":     [ { "file_id": "file-005", "name": "invoices.xlsx", "sheets": ["Sheet1"] } ],
      "params":  { … },                                      // recon-crux Phase 0, as approved
      "phase":   "confirmed",
      "latest_run": { "run": 1, "exit": "accepted", "batches": 11 },  // batches 0 = Phase 3 not started
      "verdict": "PARKED",                                   // computed, § 9.7
      "matched": 412, "unmatched": { "lhs": 7, "rhs": 3 },
      "pending_review": 12, "rejected_since_latest_run": 0, "ambiguous": 2 } ],

  "plan": [                                                  // EVERY recon_plan entry on the case
    { "plan_id": "plan-02", "about": "cash book <-> bank", "phase": "proposed",
      "file_relationship_id": null, "proposal": { … } } ],

  "files": [                                                 // every file on the case
    { "file_id": "file-003", "name": "hlb-feb.xlsx",
      "sheets": [ { "sheet": "Statement", "rows": 214,
                    "headers": ["Date", "Description", "Debit", "Credit", "Balance"] } ] } ],

  "approval": { "state": "none",                             // none | awaiting | approved | amended
                "question_id": null, "their_answer": null },
  "questions_answered": [ … ],                               // MANDATORY, [] when empty · § 10.5 R-130
                                                             // the WHOLE assembled set, in the orch's
                                                             // order: each question with its answer,
                                                             // verbatim and UNMAPPED — agent-recon
                                                             // works out what answers what
  "append_notes": [ … ]                                      // MANDATORY, [] when empty (R-106)
}
```

`relationships` holds the requested ones in full. `plan` lists every plan entry on the case, so
agent-recon sees what is already proposed or approved before it proposes anything. `files` gives the
header row of every sheet; the sample rows Phase 0 needs are a read (`get-fidelity-snapshot`).

`approval` and `questions_answered` are **not** the same block and must not be merged. `approval` is
the state of *this task's own plan proposal* — a workflow position (`none` → `awaiting` → `approved`).
`questions_answered` is the assembled question set the orch asked on this task's behalf, handed back
whole once every question in it is closed (§ 10.5 `R-135`), carrying the human's words unedited and
with no mapping from answer to problem (`R-130`). One is where the task stands; the other is what the
human said.

✅ `**R-94` · OBSERVE is inside the loop.** It is re-assembled after every write. Seeing the state of
the case must never compete with acting on it, and must never depend on the model remembering to look.

🚩 `**R-65`** — `case_period` must reach OBSERVE and every batch (§ 9.4). Nothing else bounds a run to
the case, and a row near the edge can be read as a cut-off item only if the period is shown.

---

### 9.3 · THINK — the task loop

```mermaid
flowchart TD
    IN([task from orch: a gap, plus relationship_ids that may be empty])
    IN --> OB

    OB["<b>1 · OBSERVE</b> — code, every pass<br/>relationships · plan · files · approval<br/>append-notes · questions_answered[]"]
    OB --> TH{"<b>2 · THINK</b><br/>what does this gap still need?"}

    TH -->|"nothing proposed serves the gap"| P0["<b>Phase 0</b><br/>get-fidelity-snapshot · get-file-profile<br/>propose-relationship"]
    TH -->|"proposals wait on the user"| ASK["propose-plan → park"]
    TH -->|"an approved relationship needs a run"| RR["<b>run-rules</b> — code<br/>grouping · Phase 1 · Phase 2"]
    TH -->|"the run's Phase 3 has not started"| SB["<b>start-batches</b><br/>batch loop, § 9.4"]
    TH -->|"an answer arrived and still does not resolve the gap"| RQ["<b>add-case-state-working-note</b><br/>note_type question_request, narrower · § 10.5"]
    TH -->|"nothing left to do"| STOP([stop calling tools])

    P0 --> W
    RR --> W
    SB --> W
    RQ --> W
    W["<b>3 · WRITE</b> — code, § 9.6"] --> OB

    ASK --> PARK([task ENDS · orch mints the card · a later task resumes])
    PARK -.->|"the answer arrives in OBSERVE"| OB

    STOP --> GATE["<b>4 · GATE</b> — agent-recon-gate, code only"]
    GATE --> SUB["<b>5 · SUBMIT</b> — promote notes,<br/>write recon_agent_submitTo_orch"]
    SUB --> OUT([the write wakes the orch])

    style OB fill:#E5EBF4,stroke:#27508C,stroke-width:2px,color:#161C26
    style TH fill:#FFFFFF,stroke:#27508C,stroke-width:2px,color:#161C26
    style P0 fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style RR fill:#E4EFE8,stroke:#1E6E4B,stroke-width:2px,color:#161C26
    style SB fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style W fill:#E5EBF4,stroke:#27508C,color:#161C26
    style GATE fill:#E4EFE8,stroke:#1E6E4B,color:#161C26
    style SUB fill:#E4EFE8,stroke:#1E6E4B,color:#161C26
    style ASK fill:#F6E7DF,stroke:#A8492A,color:#161C26
    style RQ fill:#F6E7DF,stroke:#A8492A,color:#161C26
    style PARK fill:#F6E7DF,stroke:#A8492A,color:#161C26
    style IN fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style STOP fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style OUT fill:#FFFFFF,stroke:#5A6675,color:#161C26
```

The branches:

1. **Nothing proposed serves the gap** → Phase 0. Agent-recon reads the headers (in OBSERVE) and
  about 20 sample rows from each side (`get-fidelity-snapshot`), and calls `propose-relationship`
  with the files on each side and the params. It may propose several.
2. **Proposals wait on the user** → `propose-plan`, and the task ends. The orch mints the card
  (§ 10.2) and the answer arrives in OBSERVE's `approval` block. On approval, code writes the
  relationship from the proposal and moves the plan to `confirmed` (`database.md` `recon_plan`).
3. **An approved relationship needs a run** — it has none yet, the user rejected matches since the
  latest one, or the latest run failed its gate in an earlier task → `run-rules`. A run that fails
  in this task is not re-run by it; the task fails up (`R-45`).
4. **The latest run has not started Phase 3** (`batches: 0`) and rows are still unmatched →
  `start-batches`.
5. **An answer arrived and still does not resolve the gap** → `add-case-state-working-note` with
  `note_type: question_request` and a **narrower** question, naming what the answer did settle and
  what it did not (§ 10.5 `R-133`). This is the branch that used to have no name: without it the only
  move left was to fail, which reads to the orch as a broken task rather than a still-open question.
6. **Nothing left to do** → stop calling tools. Code runs the gate. If agent-recon matches wait on
  review, or it raised a question, the task exits **blocked** (§ 9.7).

✅ `**R-95` · In the task loop THINK is the only model call**, and now two branches leave the loop with
a question — `propose-plan` and a `question_request` note. Neither is a second model call; both are
writes the same THINK turn makes. The other model calls are the Phase 3 batches, each in its own context (§ 9.4). The model
never declares completion — it stops calling tools, and code decides whether the stop was earned
(§ 9.7).

---

### 9.4 · The batch loop — Phase 3

`start-batches(relationship-id)` hands the run to code, which runs recon-crux Phase 3 and returns
when the run ends:

1. Pre-prepare the a+b=c combinations over the unmatched rows: every set on the many side, from
  inside each row's strike-3 space (recon-crux operation-grouping).
2. Build batch 1: the first `batch-size` unmatched rows on the left and the first `batch-size` on the
  right, sorted by date, then transaction id (by transaction id when there is no date field).
3. Open a **fresh context** holding the batch's hot context (below). Agent-recon works the batch with
  the batch tools (§ 9.5): OBSERVE is the hot context, then THINK, a read or a write, and the tool
  result is the next observation.
4. When agent-recon stops calling tools, code closes the batch. Each batch row still unmatched moves
  to its next strike, and one still unmatched after its strike-3 offer is retired (recon-crux space
  ladder). Unmatched rows carry into the next batch, topped up with the next unmatched rows to
  `batch-size` a side.
5. The run ends when every row is matched or retired. Every row is offered at most three times, and
  an undone pair cannot be matched again in the same run, so the run always ends.
6. Code runs the end-of-run gate (§ 13.3) and returns to the task loop:

```jsonc
{ "run": 2, "batches": 11,
  "matches_made": 18, "matches_undone": 2, "flagged_ambiguous": 1,
  "unmatched": { "lhs": 7, "rhs": 3 }, "retired": { "lhs": 4, "rhs": 1 },
  "gate": { "exit": "accepted" } }
```

#### Hot — every batch


| Group            | What                                                                                                                                                                                                                       | From                                    |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------- |
| **system**       | the batch prompt: the job is this one batch; what `make-match` refuses; that `sum-and-compare` does not separate rows inside a with-duplicates-group, since every row in it has the same value                            | this doc                                |
| **tools**        | the batch tool schemas                                                                                                                                                                                                     | § 9.5                                   |
| **batch**        | `batch-size` rows left and right; a grouped row (`grp-NNN`) is one row. Declared columns only: `sum-and-compare`, `match-exactly` fields, date, name (raw and resolved), `show-only` fields. Per row: its strike count and its with-duplicates-group id if it has one | `case_all_transactions`                 |
| **params**       | which column is which, the deltas, and the space bounds for each row's strike                                                                                                                                              | `file_relationship.params`              |
| **combinations** | the pre-prepared a+b=c combinations that touch batch rows                                                                                                                                                                  | step 1 above                            |
| **case notes**   | what earlier batches and runs learned — "HLB settles T+2", confirmed aliases                                                                                                                                               | `append_note_accrued` (`R-64`)          |
| **period**       | case period start and end                                                                                                                                                                                                  | `case_metadata` (`R-65`)                |


A batch holds nothing from earlier batches except what is in the database: matches already written
appear in `plusminus-range` with their `by_entity`, and case notes appear above.

Every batch starts from the same prompt for the same rows — temperature 0, rows sorted by date then
transaction id — and every call is stored in `llm_calls` with its tool calls and results, the
relationship, the run, the batch and the model (recon-crux § 5). That is what lets a batch be replayed
as a dry run.

**Budget.** Each batch has a tool-call cap of 40. Hitting it returns the budget message as the tool
result and closes the batch as if agent-recon had stopped (the `R-40` pattern). The run has no cap of
its own: step 5 bounds it.

✅ `**R-117` · Where the run state lives.** Per transaction per run — its strike, whether it is
retired, its with-duplicates-group id and its grouped-row id — in `file_relationship_run_rows`. The
pre-prepared a+b=c list in `file_relationship_run_combinations`. Every batch call in `llm_calls`,
tagged with `relationship_id`, `run` and `batch` (`database.md` B2 and B5).

✅ `**R-118` · The numbers.** `batch-size` 20 — a Phase 0 param, so a relationship can change it at
approval. Per-batch tool-call cap 40. No cap on the rows in a match, and no per-run cap.

🚩 `**R-64`** — a confirmed timing rule ("HLB settles T+2") is case knowledge, not a run detail. It
belongs in an append-note against the file, so the next batch and the next case start from it rather
than rediscovering it.

---

### 9.5 · Tools

Two sets. The task loop never sees the batch tools, and a batch sees only the batch tools.

#### Task loop — read


| Read                      | Returns                                                                                                                   |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| `get-relationship`        | One relationship in full: files, params, every run with its gate                                                          |
| `query-relationships`     | Every relationship on the case with its phase, computed verdict, and matched / unmatched / pending-review counts         |
| `get-recon-plan`          | Every plan entry, with its proposal while `proposed`                                                                      |
| `query-matches`           | `recon_data` entries for one relationship, filtered by `status`, `review`, `reason` or `by_entity`                        |
| `query-unmatched`         | The unmatched rows of one relationship, per side                                                                          |
| `get-file-profile`        | A file's per-sheet header row, date axis, money columns, anomaly notes                                                    |
| `get-fidelity-snapshot`   | ~20 rows of a sheet, from the **data region**, header row always included, `from-row` to page. The Phase 0 sample         |
| `get-working-notes`       | Case knowledge — hypotheses and findings promoted by earlier runs                                                         |
| `get-append-note-accrued` | Every note appended to anything on this case                                                                              |


#### Task loop — write


| Write                  | Effect                                                                                                                                                                                                                                                  |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `propose-relationship` | Writes a `recon_plan` entry, phase `proposed`, with `about` and `proposal { relationship_type, lhs, rhs, params }`. Refused when a file id does not exist, a field is not mapped to a column in every file on both sides, or a value is outside its list |
| `propose-plan`         | Puts the proposals to the user and stops; the task ends. Nothing runs until answered                                                                                                                                                                    |
| `amend-plan`           | Records a planning decision — waive, mark a document missing, attach rationale                                                                                                                                                                          |
| `run-rules`            | Refused unless the relationship is approved (the plan has a `file_relationship_id`). Appends a new run to `file_relationship.runs[]`, then runs `sum-grouped-by`, Phase 1 and Phase 2 over the unmatched rows. Phase 2 matches are written as `system`. Returns matched and unmatched counts         |
| `start-batches`        | Refused unless the latest run has not started Phase 3. Runs the batch loop (§ 9.4) and returns when the run ends                                                                                                                                         |
| `ensure-file-profiled` | Re-profile a stale file. Idempotent, own budget, returns a status                                                                                                                                                                                       |
| `append-note`          | Record a finding against a file, column, relationship or transaction so it survives the run                                                                                                                                                             |
| `add-case-state-working-note` | Records case knowledge into `case_state_working_notes` — a hypothesis with its findings and residual gap, investigative interpretation on a queued question, or a `question_request`: a question for the human that agent-recon cannot answer itself (§ 10.5 `R-126`) |


#### Batch — read


| Read                     | Returns                                                                                                                                                                                                                                        |
| ------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `plusminus-range(rows)`  | For each row given, the rows in its space (recon-crux § 3, space-based consideration range), matched or not, with the match each one is in and its `by_entity`. Agent-recon picks the rows; code decides how far, from the params and the row's strikes. Several rows per call |
| `get-row(id)`            | Every column of a row shown in this batch, not just the declared ones                                                                                                                                                                          |
| `lookup-name(name)`      | The alias table, for a name that did not resolve                                                                                                                                                                                               |
| `test-sum(ids, target)`  | Whether a combination sums to the target within `delta-range`. For the many-on-both-sides cases the pre-prepared list does not search                                                                                                        |


#### Batch — write


| Write                                                                        | Effect                                                                                                                                                                                                                 |
| ---------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `make-match(lhs, rhs, reason, evidence, confidence, runner-up, note)`        | Writes a `recon_data` entry: `status: live`, `review: pending`, `by_entity` the agent-recon instance. Code writes `arithmetic_done`. Refused as listed below                                                          |
| `undo-match(match-id, reason)`                                               | Sets the entry to `status: undone`; its rows are unmatched again. Refused on `by_entity: human` and on a match the user accepted. An undone pair cannot be matched again in the same run                                                               |
| `flag-ambiguous(ids, note)`                                                  | Writes a `case_state_working_notes` entry (`note_type: flag`) for the user                                                                                                                                             |
| `append-note`                                                                | Record a case note — a timing rule, an alias — for later batches and runs (`R-64`)                                                                                                                                     |


`make-match` is refused when:

1. the totals differ by more than `delta-range`. A fee is a row in the group, so every reason gets
  the same check;
2. any id was not shown in this batch — in the batch rows, the combinations, or by `plusminus-range`;
3. any row is already in a live match (undo first);
4. the dates in the match are further apart than the current ± range;
5. `evidence` names a field that is the same on the chosen rows and the runner-up;
6. the pair is on `rejected_pairs`.

A refusal comes back as the tool result, with the reason:

```jsonc
make-match({ "lhs": ["3f66dd6b"], "rhs": ["a12c9d4e", "b7710f02"],
             "reason": "fee", "evidence": ["name", "date"], "confidence": "medium",
             "runner-up": { "ids": ["9e21d4a0"], "why": "same amount, 9 days later, different payer" },
             "note": "485 receipt + 15 fee row" })
→ { "id": "recon-213",
    "arithmetic-done": { "lhs-total": 500.00, "rhs-total": 500.00, "delta": 0.00 } }
→ { "refused": "totals differ by 3.00; delta-range is 0.01" }        // or this
```

✅ `**R-42` restated — agent-recon writes matches.** It sees values, and in Phase 3 it makes and undoes
matches itself (`make-match`, `undo-match`). Every write is checked by code before it lands,
re-checked by the gate from the source rows, and reviewed by the user. What it never writes is the
**verdict**: the relationship's verdict and phase are computed by code from the match table.

✅ `**R-107` · Every list in these tools is closed.** `relationship_type`, `reason`, `evidence`,
`confidence` and every enum in the params: a value outside the list refuses the call, never coerced.
Extending a list is a design change, not a config change.

✅ `**R-96` · `get-fidelity-snapshot` is bounded on both axes** — rows and columns — and reports *that* a
cell carries a formula and its number format rather than the formula text. It exists so the model
can understand a file's shape, not to become a second cell reader.

✅ **The read budget** (`R-44`) partitions the tool-call budget rather than adding a pool, in the task
loop and in each batch: neither may spend its whole allowance reading. OBSERVE and the batch hot
context are outside both.

---

### 9.6 · WRITE — what each write changes


| Write                               | Changes                                                                                                   | `by_entity`                 |
| ----------------------------------- | --------------------------------------------------------------------------------------------------------- | --------------------------- |
| `propose-relationship`              | a `recon_plan` entry, `phase: proposed`, `proposal` set                                                   | the agent-recon instance    |
| the user approves (§ 10.2)          | one transaction: `file_relationship` written from the proposal; plan `confirmed`, `proposal` cleared      | `system`                    |
| `run-rules`                         | a new entry in `file_relationship.runs[]`; one `recon_data` entry per Phase 2 match, no `review`          | `system`                    |
| `make-match`                        | a `recon_data` entry, `status: live`, `review: pending`                                                   | the agent-recon instance    |
| `undo-match`                        | the entry's `status` → `undone`                                                                           | —                           |
| `flag-ambiguous`                    | a `case_state_working_notes` entry (`note_type: flag`)                                                    | the agent-recon instance    |
| `append-note`                       | `append_note_accrued`, and the inline note on the target                                                  | the agent-recon instance    |
| `add-case-state-working-note`       | a `case_state_working_notes` entry (`note_type: hypothesis`, `user_question` or `question_request`)       | the agent-recon instance    |
| each batch closes                   | strikes and retired rows in `file_relationship_run_rows`                                                  | `system`                    |
| the user accepts a match (§ 10.2)   | the entry's `review` → `accepted`, `reviewed_by_user_id` set                                              | —                           |
| the user rejects a match (§ 10.2)   | one transaction: the entry is deleted, the pair added to `rejected_pairs`                                 | `human`                     |
| the run ends                        | `file_relationship.runs[n].gate`                                                                          | `system`                    |
| SUBMIT (checkout, `R-120`)          | promotes a fully-resolved (`residual_gap: null`) hypothesis note into `append_note_accrued`               | `system`                    |


In the task loop every write is followed by a fresh OBSERVE (`R-94`). In a batch, the tool result is
the next observation.

---

### 9.7 · Gate, and what reaches the orch

Two questions, both code, no model:

1. **Completeness** — does every requested relationship have a finished run? A run is finished
  when every row is matched or retired, including a run whose Phase 2 left nothing unmatched. *Not*
  whether the files agreed: `GENUINE_VARIANCE` is a complete answer.
2. **Scope** — is every match inside the approved params and the case period?

✅ `**R-97` · The gate must pass on a relationship reported open, with its reason.** If it did not, the
gate would itself be the thing demanding another attempt — the layer would be marked down for
reporting the truth, and grinding would become the correct strategy. This single line is what makes
"it does not reconcile" a valid answer everywhere else in the design.

**Three exits, and the middle one is not a failure:**


| Exit         | Condition                                                                    | `gate.passed`             |
| ------------ | ---------------------------------------------------------------------------- | ------------------------- |
| **returned** | every requested relationship has a finished run, and no match waits on review | `true`                    |
| **blocked**  | a plan is with the user, agent-recon matches wait on user review, or the task raised a `question_request` (§ 10.5 `R-127`) | `true`, plus `blocked_on` |
| **failed**   | a requested relationship's run failed its gate                               | `false`, with `errors`    |


✅ `**R-98` · `blocked` is neither pass nor fail, and is reported as pass with a reference.** Agent-recon
proposed its plan, or made matches the user must review, and stopped — which is the only thing it was
permitted to do. Calling that a failure sends the orch off to re-plan work that is merely waiting on a
human — and the orch must read `blocked_on` to distinguish a parked task from an empty one.

**The verdict is computed, never stored** — from the latest run's `gate.exit` and the relationship's
live `recon_data` entries, using the `recon_verdict` enum:


| Verdict                     | When                                                                  |
| --------------------------- | --------------------------------------------------------------------- |
| `INVALID_OUTCOME`           | the recon-job-gate failed (§ 13.3)                                    |
| `PARKED`                    | agent-recon matches are waiting on user review                        |
| `GENUINE_VARIANCE`          | review done, and unmatched, retired or ambiguous rows remain          |
| `MATCHED_WITH_EXPLANATIONS` | review done, everything matched, some with a delta or a group         |
| `MATCHED`                   | everything matched exactly                                            |


While `PARKED`, the plan stays `confirmed`. When no match is `pending`, code writes the phase from
the verdict.

**Review ends the park.** Every agent-recon match carries `review: pending | accepted`. Accept sets
`review: accepted` and `reviewed_by_user_id`. Reject is one transaction: the `recon_data` entry is deleted and the pair joins `rejected_pairs`, which
`make-match` refuses. Its rows are unmatched again. No cleanup job, and nothing else is stored.

A run waiting on review exits **blocked**, with `blocked_on` pointing at the review card (`R-98`). The
card goes through the approval path in § 10.2.

**SUBMIT** writes `recon_agent_submitTo_orch` (§ 10.3 for the schema) and that write is the upward
trigger — no second signal. Before it, promotion is mandatory: a task cannot return without deciding
which of its reasoning was case knowledge (`case_state_working_notes`) and which was run narrative
(discarded). **No prose crosses**; the orch is a PULL consumer and resolves `produced[]` itself.

✅ `**R-120` · Checkout promotes on `residual_gap: null`, and nothing else.** SUBMIT's promote-notes
step looks only at `hypothesis` notes the task itself wrote (tagged via `pointed_id:
{ref_type:"task", ref_id: task_id}`) whose latest entry has `residual_gap: null` — the agent's own
signal that nothing about it is still open. A note with an open gap stays a working note; it is not
discarded, and it is not promoted either. This is code, not a second model call — `R-95` stays the
only one in the task loop.

---

## 10 · Orch ⇄ Agent-Recon — every contact point

Five contact points, three of which route through the user. Each is listed as the **exact** payload
each side reads or writes, so the two ends can be checked against each other and against the code.

Ids used below: `task_ref`, `relationship_ref`, `recon_plan_ref`, `gap_ref`, `question_ref` are the domains in
`database.md`; `ref_type` is the closed enum on `j_reference_list`.

---

### 10.1 · Dispatch — orch assigns a scoped task

The `assign_task` payload, the `tasks[]` entry it writes, and what agent-recon reads from it are
§ 9.1 and § 9.2.

---

### 10.2 · Approval — agent-recon parks, the orch asks

Agent-recon never speaks to the user. It proposes and stops; the orch mints the card.

**Agent-recon output** — `propose-plan`, and the task ends:

```jsonc
{
  "summary": "Establish that Amex takings agree across the sales summary, the payment analysis
              and the acquirer statement for February.",
  "steps": [ { "plan_id": "plan-01",          // must already exist — inventing an id is refused
               "why": "…why this check, and why here in the order" } ]
}
```

**Orch input** — the submission's gate carries the reference (§ 10.3), and the orch resolves it:

```jsonc
{ "passed": true,
  "blocked_on": { "ref_type": "question", "ref_id": "q-01" },
  "checks": [ { "check": "the plan is with the user", "result": "blocked",
                "note": "proposed as q-01; nothing dispatches until it is answered" } ] }
```

**Orch output** — `ask_user`, which writes the `questions` row:

```jsonc
{
  "id":         "q-01",
  "kind":       "plan_approval",              // fact | decision | plan_approval | match_review
  "status":     "open",                       // open | answered | withdrawn
  "question":   "…the summary, in the orch's words",
  "proposal":   { "summary": "…",             // REQUIRED on plan_approval, null on every other kind
                  "steps": [ { "plan_id": "plan-01", "about": "…", "why": "…" } ] },
  "blocks":     [ { "ref_type": "recon-plan", "ref_id": "plan-01" } ],   // no relationship exists yet
  "session_id": "session-4",
  "asked_at":   "2026-08-27T22:44:42Z",
  "answer":     null                          // null exactly while status = open
}
```

Sets `gap.status = "blocked_on_user"` and `gap.blocked_on = {ref_type: "question", ref_id: "q-01"}`.

**User answer** — a `turns` row carrying `answers_question`, which folds into the question:

```jsonc
{ "text": "Approved — run this plan.",
  "verdict": "approved",                      // approved | amended · R-66, recorded not inferred
  "answered_at": "2026-08-27T22:50:33Z",
  "by_entity": "human", "by_user_id": "usr-001", "turn_id": "turn-004" }
```

**Agent-recon input on resume** — the answer arrives in OBSERVE's `approval` block (§ 9.2), never
as a tool result the model has to go and ask for.

✅ `**R-99` · An approval covers the plan it was given.** Plan identity is the ordered `plan_id` sequence
and nothing else — `summary` and `why` are words *about* the plan, and sending a reworded rationale
back for a second signature would teach the model to say less rather than plan better.

✅ `**R-119` · The review card.** When agent-recon matches wait on review, the submission's
`blocked_on` points at a `match_review` question, minted the same way:

```jsonc
{ "id": "q-02", "kind": "match_review", "status": "open",
  "question": "12 matches on bank statement <-> invoices need your review",
  "proposal": null,
  "blocks":   [ { "ref_type": "file-relationship", "ref_id": "relationship-001" } ],
  "session_id": "session-4", "asked_at": "…", "answer": null }
```

The user accepts or rejects each match on the card. Each decision arrives as a `turns` event
(`recon_accept` · `recon_reject`, naming the match), and code writes it at once (§ 9.6). Code answers
the question when no match on the relationship is `pending`. A plan-approval card `blocks` the
`recon-plan` entry, since no relationship exists until approval.

🚩 `**R-66`** — the answer records its own verdict. Inferring approval from the presence of an
answer cannot distinguish *"yes"* from *"no, use the other document"*.

---

### 10.3 · Return — agent-recon submits, the write wakes the orch

**Agent-recon output** — one row in `recon_agent_submitTo_orch`, primary key
`(case_id, session_id, task_id)`:

```jsonc
{
  "case_id":    "chua-a-2026-02",
  "session_id": "session-4",
  "task_id":    "task-001",
  "created_at": "2026-08-27T23:45:32Z",
  "by_entity":  "agent-recon-001",
  "produced":   [ { "ref_type": "file-relationship", "ref_id": "relationship-001" } ],   // j_reference_list
  "gate": {
    "passed": true,                            // required
    "blocked_on": { "ref_type": "question", "ref_id": "q-01" },       // present only when parked
    "checks": [                                // required
      { "check":  "relationship-001 has a finished run",
        "result": "pass",                      // pass | fail | skipped | not_applicable | blocked
        "note":   "MATCHED · recon-job-gate: accepted",
        "errors": [] } ] }
}
```

**Orch input** — the orch reads exactly three things and pulls the rest:


| Reads             | Uses it for                                                                                    |
| ----------------- | ---------------------------------------------------------------------------------------------- |
| `gate.passed`     | `task.status` → `returned` or `failed`                                                         |
| `gate.blocked_on` | distinguishes a parked task from an empty one; unblocks nothing until the question is answered |
| `produced[]`      | the References it resolves through its own read tools                                          |


✅ `**R-100` · No prose column, and no `_assembler_details` counterpart.** The orch can PULL, so it fetches
what it needs (`assembler.md` `R-54`). Thoughts do not cross a layer boundary (`R-22`).

🚩 `**R-67`** — `gate.blocked_on` must be consumed. A parked task whose reference is dropped is
indistinguishable from a task that ran and produced nothing, and the orch will correctly but
uselessly conclude the data is broken.

---

### 10.4 · Failure — a task the orch must re-plan around

**Agent-recon output** — the same submission shape, with:

```jsonc
{ "gate": { "passed": false,
            "checks": [ { "check":  "relationship-003 has a finished run",
                          "result": "fail",
                          "errors": ["relationship-003: run 2 failed the recon-job-gate — re-sum of recon-418 differs by 3.00"] } ] } }
```

**Orch input** — `task.status = "failed"`, and `checks[].errors` are copied onto
`task.gate_errors[]`, which is what the orch-gate reads. A gap may not be resolved while a task
serving it has failed and no later task has superseded it (§ 6.1) — that is the composition the
three-gate chain depends on.

✅ **Fail up, do not retry locally** (`R-45`). The orch needs to know *why* before it re-plans, so
the reason travels with the task rather than being absorbed one level down.

---

### 10.5 · Question relay — agent-recon raises, the orch combines, the human answers one at a time

The fifth contact point, and the newest. § 10.2 covers questions the **workflow** generates — a plan
to approve, matches to review — both minted from a state agent-recon reached, and both carrying their
own explicit affordance. What had no route at all is a question agent-recon discovers **while
reasoning**: *"is `SUMMARY!E22` a real check or a copy-paste bug?"* Agent-recon cannot call `ask_user`
— it is an orch-only tool (`tools.md` § 4) — and until now its only outlet was a hypothesis note whose
`residual_gap` the orch had to happen to notice and re-phrase in its own words.

Two halves of this were already true and are worth separating from what is new. **Agent-recon already
cannot speak to the user**, by construction, so the orch was always going to be the one choosing the
wording — that is not a change, it is the existing invariant this relay finally uses. And **agent-recon
already re-reasons over an answer**: an unblocked gap redispatches, the answer is hot in OBSERVE, and
if it still is not enough the task fails again saying why. What is new is that neither step had a name,
a record, or a shape — so both were invisible to anything that wanted to check them.

✅ `**R-125` · The relay is five steps, every one of them a database write, and no hop carries prose
across a layer.**

```
1  RAISE      agent-recon hits a question it cannot answer and asks the orch to ask it:
              add-case-state-working-note, note_type question_request
              → the agent-recon-gate exits blocked_on the NOTE (no question exists yet)

2  ASSEMBLE   the orch AUTHORS the questions from the raise — splitting anything
              compound, merging gaps that share a blocker — and mints the whole set in
              ONE ask_user call. EXACTLY ONE QUESTION PER ROW, per card (R-136)

3  PRESENT    QuestionsQueue gives them to the human ONE BY ONE — a lightning round:
              one card, one question, one answer. The next appears only once it is answered

4  HAND BACK  when the whole set is closed (R-135), the orch redispatches the raising task
              and OBSERVE carries the set back RAW: every question with its answer,
              the orch's wording and the human's words, unedited and UNMAPPED

5  SELF-CHECK agent-recon re-enters OBSERVE and works out for itself which answer settles
              which problem → it proceeds, or raises again, narrower
```

Every hop is a database write, so the relay inherits § 2.1 whole: the frontend reads `questions` and
knows nothing about either agent, and neither agent talks to the other. The shape to hold onto is that
the **orch owns the wording and the ordering; agent-recon owns the meaning.** The orch decides what is
asked, one question at a time, and in what order; it never decides what an answer resolves.

#### The raise — a new `note_type`, not a new table

✅ `**R-126` · `case_state_working_notes.note_type` gains `question_request`, and that is the whole
mechanism.** The table is already case-scoped, already append-only, already written by every entity,
and already one of the three sources of `orch_findings_log` — so a raise reaches the orch **hot** on
its next round (`R-29`) with no new plumbing, no new tool, and no new column. The existing write tool
`add-case-state-working-note` already mirrors the table name, so nothing is renamed either.

```jsonc
{ "id": "wn-014", "by_entity": "agent-recon-001",
  "pointed_id": [ { "ref_type": "file-relationship", "ref_id": "relationship-007" },
                  { "ref_type": "task",              "ref_id": "task-004" } ],
  "note_type": "question_request",
  "note_content": [
    { "question":     "Is SUMMARY!E22 a real check or a copy-paste bug?",
      "why_blocking": "E22 is the only target for the Amex leg; if it is a bug the leg has no target",
      "residual_gap": "relationship-007 cannot run until this is settled" } ] }
```

`note_content` is an object list, so **one raise may carry several questions or issues** — agent-recon
writes what it is stuck on, not a tidy questionnaire, and reshaping that into answerable units is the
orch's job (`R-128`), not agent-recon's. `pointed_id` carries the `task` that raised it, which is what
the hand-back routes back to (`R-135`).

Why `question_request` and not the existing `user_question`: they are opposite directions. A
`user_question` note carries `question_id` and holds agent-recon's *interpretation of a question
already asked* (`database.md` B3). A `question_request` **precedes** any question and therefore cannot
carry a `question_id` — there is nothing to point at yet. Two names because they are two facts.

✅ `**R-127` · The gate exits `blocked` on the note, because the question does not exist yet.** § 9.7's
`blocked` exit needs a `blocked_on` reference, and at raise time the only durable record is the note.
So `blocked_on: {ref_type: "working-note", ref_id: "wn-014"}`, which the orch resolves with
`get_working_notes`. This keeps `R-98` intact — a parked task is reported as **pass with a reference**,
never as a failure — and it keeps `R-67`'s rule unbroken: the reference must be consumed, and now
there is a third kind of thing it can name.

#### The assembly — the orch authors the questions, exactly one per card

✅ `**R-136` · ONE QUESTION PER CARD. Never two.** This is the invariant the rest of the assembly
serves, so it is stated first and stated hard: a `questions` row holds **exactly one question**, and a
card puts **exactly one question** to the human. Not two in one row. Not *"is E22 a real check, and if
it is a bug should the leg target D12/D20?"* — that is **two** questions and therefore two rows, two
cards, two answers.

Why it is an invariant and not a preference: a compound question has no single answer, so every
downstream mechanism that assumes one answer per question breaks quietly. *"No, use D12/D20"* folds
into one `questions.answer` that satisfies `questions_answer_status`, marks the row `answered`,
unblocks every gap in `gap_ids[]` and closes the set (`R-135`) — while having addressed one half of
what was asked. Nothing in the schema, the gate or the barrier can tell; the only thing that notices
is agent-recon's self-check (`R-133`), one whole round later. A half-answered question that reports
itself as answered is the same failure class as the original *answered-too-early* bug, one level down.

Two consequences at the edges, so the rule is not misread:

- `**plan_approval` and `match_review` already comply and are not exceptions.** A plan approval is one
  question (*approve this plan?*) about an ordered list of steps; a match review is one question
  (*are these matches right?*) carrying many accept/reject actions. Many *actions* is not many
  questions — what the rule forbids is two things to **answer in prose**.
- **A card is not a form.** If the human needs to supply three facts, that is three cards in the
  lightning round, not one card with three boxes. The queue exists precisely so that costs nothing.

✅ **Enforcement is a refusal at the tool, not a line in the prompt.** `ask_user` rejects a compound
`question` at the moment of writing rather than a round later
(`tools_action._compound_question`). **Two arms, because one was not enough** — and the case that
proved it was this section's own example. *"Is E22 a real check, and should the leg target D12/D20?"*
carries **one** question mark and is two questions, so the first draft of this rule ("refuse more than
one `?`, no false positives, done") would have waved through the exact sentence written above it to
illustrate the violation. The test caught it; the doc had been wrong for an hour.

1. **More than one `?`** — catches *"A? And B?"*.
2. **A conjunction followed by the head of a second interrogative clause** — `and should`, `and did`,
  `and what`. This is **asymmetric between `and` and `or`, deliberately**: `or` usually joins
  alternatives *inside* one question (*"is this a check or is it a bug?"* is one question), so `or`
  counts only before an interrogative word (*"or what should we do?"*), never before a bare auxiliary.

It is still **not** a proof, and the aim is not to make it one. A compound phrased around both signals
gets through, which is why the tool description carries the rule in words as well. The bar the second
arm has to clear is **no false positives on well-formed input** — a guard that makes the orch write
worse questions to get past it would be worse than none — so the cases that must pass are pinned in
`test_question_relay.py`: *"…check or a copy-paste bug?"*, *"…or is it a bug?"*, *"the total of cash
and card takings"*. A guard that catches most of it in code still beats one that catches all of it in
prose, which is to say none of it.

✅ `**R-128` · Given that, the orch's job on a raise is **normalisation**: it authors the questions.**
A raise is whatever agent-recon happened to be stuck on, which is not usually shaped like a question —
it can bundle three separate facts, or three gaps can be stuck on one. Agent-recon's words are input,
not a draft to forward: the orch writes the question text itself. It reshapes in both directions, and
they are the same judgement:

- **split** — one raise carrying three independent facts becomes **three** `questions` rows, because
  `R-136` leaves no other option;
- **merge** — three gaps waiting on one fact become **one** row naming all three in `gap_ids[]`. Note
  what merges here: **gaps, never questions.** Merging gaps onto one question is legitimate because
  one answer genuinely unblocks all three; merging questions onto one card is what `R-136` forbids.

Only the orch can do this, because it is the only layer that sees every gap at once (§ 14), and it is
worth being exact that this is *authoring the question*, not answering it: the orch decides what is
asked and in what order, never what the answer is.

✅ **The whole set is minted by ONE `ask_user` call.** The signature was one question per call and one
gap per question; it becomes one call carrying the assembled set:

```jsonc
ask_user({
  // The raise(s) this set answers. [] when the orch asked on its own account.
  "raised_by": [ { "ref_type": "working-note", "ref_id": "wn-014" } ],
  "questions": [
    { "question": "Is SUMMARY!E22 a real check, or a copy-paste bug?",
      "kind": "fact",     "gap_ids": ["gap-05"] },
    { "question": "If it is a bug, should the Amex leg target D12/D20 instead?",
      "kind": "decision", "gap_ids": ["gap-05", "gap-07"] } ] })
→ { "ok": true, "questions": ["q-04", "q-05"] }
```

Three reasons it is one call and not N, and only the first is about convenience:

1. **The set needs an identity.** Both the lightning round's depth (*"1 of 3"*) and the hand-back
  barrier (`R-135`) have to know which rows belong together. Minted one per call, they are only
  incidentally related and nothing can count them.
2. **Assembly is one act of judgement.** Split across N calls, a round can end half-assembled — two
  questions asked, the third never minted, and the human answering into a set that was never whole.
3. **`question`, not `text`, as the field name.** The column is `questions.question`, and
  `tools_action.ask_user` carries a comment recording what happened when the argument was spelled
  `text`: `PgStore` rejected the unknown key, `ask_user` raised `StoreError`, and the whole round went
  down with it. Mirroring the column removes the trap rather than documenting it (`CLAUDE.md`).

What follows mechanically, all of it on existing machinery: every id in a row's `gap_ids[]` gets
`status = blocked_on_user` and `blocked_on` pointing at that row's `q-NN`; `require_user_action`
(`R-82`) still derives from `gap.status`, so every blocked gap appears in the manifest against its own
question with no change to the gate; and an answer unblocks every gap on its row in one fold, which is
what `questions` being **case-scoped** was always for (`R-72`).

✅ `**R-135` · The hand-back waits for the whole set, and that barrier is a count, not a timer.** The
orch redispatches the raising task when **every** question in the set is `answered` or `withdrawn` —
not after each answer. Redispatching per answer would put agent-recon back into OBSERVE holding one
third of the story, where its most likely move is to raise again for something the human is about to
answer anyway; and each redispatch is a task, so per-answer costs N tasks to deliver one set.

It is the **same counting barrier** as the wake guard in § 2.3, in the same shape and for the same
reason, so it is not new machinery:

```
on a question in the set being answered:
    if any question with this raised_by is still open:  exit      # another answer is coming
    else:                                               redispatch the raising task
```

Two consequences worth stating. A **withdrawn** question closes the set as surely as an answered one
(`R-72`, fourth row — abandoning a gap withdraws the question no other live gap blocks on), so a set
the human never finishes cannot wedge the thread: withdrawal is the release valve. And the barrier is
**only for relayed sets** — when `raised_by` is `[]` the orch asked on its own account, there is no
task to hand back to, and the existing unblock-and-continue path (`R-17`) is unchanged.

✅ **`questions.raised_by[]` — a `j_reference_list`, nullable.** An earlier draft of this section
specced this column and **rejected** it, on the grounds that routing already resolved through the
note's `pointed_id` and the question's `blocks` pointing at the same durable record. That reasoning
does not survive the set: *"pass it back to the sub-agent that asked"* and *"wait until the set is
closed"* both need the set to have a name, and the raise is the only honest name for it. Reversed, and
deliberately: it is one nullable column on one table, over the `j_reference_list` domain that already
exists, and it has two real consumers rather than a hypothetical parser.

🚩 `**R-131` · Nothing checks the merge, and the residual hole is narrower than it was.** The orch can
still put two gaps on one question when they do not actually share a blocker, and the human's single
answer then unblocks a gap it never addressed. No gate catches it: `require_user_action` derives from
`gap.status`, and the status is exactly what the bad merge set. Two things bound the damage. The
wrongly-unblocked gap goes back to agent-recon, which self-checks (`R-133`) and raises again, so the
error is recoverable rather than silent. And with `raised_by` now stored, a check becomes *possible*
for the first time — refuse a merge whose gaps trace to disjoint raises — which is worth recording as
available, not as built.

#### The presentation — one question at a time, and only the ambiguous ones

✅ `**R-129` · `QuestionsQueue`: the assembled set is given to the human one at a time, and the next
question appears only once the current one is answered.** A lightning round — a, then b, then c. One
card on screen, holding one question (`R-136`), taking one answer. Today
`WorkspacePane` maps over every open question and renders them all at once, so three boxes compete for
one answer — and a human who types into the shared composer instead of a card hands the
`intent-classifier` a message it must bind to one of three open questions. `intent.py` already handles
that correctly by **asking which**, which is the right behaviour and a bad experience.

Serialising removes the ambiguity rather than handling it better: if only one question is ever
answerable, there is no *"which of three does this answer"* left to get wrong, even from the plain
composer. And it is the honest shape for what the orch just did — it assembled an ordered set, so
presenting them as an ordered sequence is the set rendered, not a UI flourish laid over it.

It is **frontend-only**: no schema change and no backend change. `ReadModel.list_questions` already
returns `order by created_at, id`, so the queue is that list filtered to `open`, at index 0. Because
the whole set arrives in one `ask_user` call (`R-128`), `created_at` ordering is the orch's assembly
order — so *"a then b then c"* is the sequence the orch chose, not an accident of when rows landed.

The queue shows its own depth — *"1 of 3"* — so the human can see the round is finite, and answering
one reveals the next immediately from the already-fetched list. Nothing is submitted until the last
one, so there is no half-answered state to design for: each answer is its own `turns` row and its own
fold onto its own `questions` row, and `R-135`'s barrier is what notices the set is finished.

**`plan_approval` and `match_review` stay outside the queue.** They are not part of any assembled set
— nothing raises them, the workflow mints them one per event — and their answers cannot be misbound in
the first place: a `PlanApprovalCard` answers with an explicit verdict against a named plan and a
`MatchReviewCard` with accept/reject against a named match id (both write `answers_question`, and a
review also writes a `recon_accept` / `recon_reject` turn event naming the match). Putting them in the
queue would buy no clarity and would hold a one-word fact hostage behind a twelve-match review. So:
**an assembled set serialises; `plan_approval` and `match_review` render alongside it.** If that turns
out to be the wrong call it is a one-line change to the filter, and nothing else moves.

🚩 `**R-132` · `questions.asked_at` is null on every row the orch writes, so the queue must order by
`created_at`.** Recorded 2026-09-17 from the code. `asked_at` is documented as *"null while queued but
not yet surfaced to the human"* (`database.md` B3, `001_init.sql`), and **nothing ever sets it**:
`tools_action.ask_user`, `phase0`'s plan-approval mint and `recon_adapter._write_match_review` all
write `"asked_at": None`, and the only writer that fills it is the `intent-classifier`'s
disambiguation branch (`run.py`). So `asked_at` currently means *"minted by the intent-classifier"*,
which is not what it says. `created_at` is `not null` and already the ordering key in
`ReadModel.list_questions`, so the queue is correct as long as it does not reach for `asked_at`.
Either make `asked_at` real (set it when the queue first presents the question — which is what would
make *"surfaced"* true) or drop the column; do not leave it half-written.

#### The hand-back — the raw set, through OBSERVE, unmapped

✅ `**R-130` · The whole set goes back RAW: every question with its answer, the orch's wording and the
human's words, unedited — and with no mapping from answer to problem.** Two separate rules in one
decision, and the second is the load-bearing one.

**Raw** means nothing is summarised at any hop. **Unmapped** means the orch does not annotate which
answer settles which raise, even though it could guess: working that out is the whole of step 5, and
it belongs to the layer that raised the questions and knows what it was stuck on. An orch that
pre-mapped would be deciding what an answer resolves, which is a judgement about the case — exactly
what § 14 keeps out of this layer. So the hand-back is deliberately dumb: here is what you asked, here
is what they said, you tell me.

✅ **The delivery route is OBSERVE, not the `dispatch` string.** This replaces the obvious-looking fix, which was to tell the orch to quote the
answers verbatim when it redispatches. That fix was wrong twice: the orch writes `dispatch` as free
text so the instruction is only as good as the model's compliance, and `assign_task`'s own schema
already says the opposite in as many words — *"your reasoning for this task — new guidance, not a copy
of anything you read."* Adding "except quote the answers exactly" to a field documented as *not a
copy* is a contradiction the model gets to resolve however it likes — and it would put a whole
question set into a free-text field, where its structure is gone and nothing can check it arrived.

OBSERVE is assembled **by code** and re-assembled after every write (`R-94`), so delivering the set
there makes both properties structural rather than instructed — code cannot paraphrase and has nothing
to map with. § 9.2 gains one mandatory block, named for the field that already carries this fact on
`chat_compaction`:

```jsonc
"questions_answered": [            // MANDATORY, [] when empty — same rule as append_notes (R-106)
                                   // THE WHOLE SET, in the order the orch assembled it
  { "question_id": "q-04",
    "kind":        "fact",
    "question":    "Is SUMMARY!E22 a real check, or a copy-paste bug?",   // as the ORCH worded it
    "answer":      "copy-paste bug — should reference D12/D20",           // VERBATIM, never summarised
    "verdict":     null,                                                  // approved | amended on plan_approval
    "answered_at": "2026-09-17T22:50:33Z",
    "raised_by":   [ { "ref_type": "working-note", "ref_id": "wn-014" } ], // which raise this set answers
    "blocks":      [ { "ref_type": "file-relationship", "ref_id": "relationship-007" } ] },

  { "question_id": "q-05",
    "kind":        "decision",
    "question":    "If it is a bug, should the Amex leg target D12/D20 instead?",
    "answer":      "yes, D12 and D20",
    "verdict":     null,
    "answered_at": "2026-09-17T22:51:10Z",
    "raised_by":   [ { "ref_type": "working-note", "ref_id": "wn-014" } ],
    "blocks":      [ { "ref_type": "file-relationship", "ref_id": "relationship-007" } ] } ]
```

Notice what is **not** in that block: no field saying *"q-04 answers your E22 problem."* `raised_by`
names the raise, not the problem inside it — agent-recon reads its own note and decides.

`question` is the orch's wording and `answer` is the human's, and keeping both is what makes the
self-check possible at all: agent-recon can see that the question it caused is not quite the question
it raised, which is the single most useful thing to know when an answer does not land. Nothing is
paraphrased at any hop — `R-100`'s rule that no prose crosses a layer boundary is unaffected, because
this is not one layer's thoughts reaching another, it is a **record** being resolved by the code that
assembles the consumer's input.

#### The self-check — agent-recon works out what answers what

✅ `**R-133` · Agent-recon re-enters OBSERVE and decides for itself which answer settles which problem.
That is its existing THINK loop, with one branch made explicit.** The step the hand-back deliberately
does not do (`R-130`) is this step, and it lands in the one place designed for it: OBSERVE is inside
the loop (`R-94`), so the set is simply part of what the task sees on its next pass, alongside its own
`question_request` notes, the relationships, the plan and the append-notes. Matching one against the
other is reasoning about the case, which is what this layer is for.

Three outcomes, and the loop already has a branch for each of the first two:

1. **An answer resolves the gap** → carry on down § 9.3: `propose-relationship`, `run-rules`,
  `start-batches`. Nothing special happens; a resolved blocker is just a gap that can now proceed.
2. **An answer resolves *part* of it** → proceed on the part that is settled and raise on the rest.
  These are not exclusive in one pass, which is why the branch list is a list and not a switch.
3. **An answer does not resolve it** → the case that had no name. The model's only move used to be to
  fail, which reads to the orch as a broken task rather than a still-open question. Now:

> **An answer arrived and does not resolve the gap** → `add-case-state-working-note`, `note_type
> question_request`, with a question **narrower than the last one**, naming what the answer did settle
> and what it did not.

Three things this costs nothing on. It is **not a second model call** — `R-95` still holds, THINK is
the only model call in the task loop, and the self-check is that same call reading a bigger OBSERVE.
It is **not a new tool** — the same write, the same note type. And it **cannot loop forever**: the
task's tool-call cap bounds it, and every raise is an append-only note, so a model re-asking the same
question is visible in the note history rather than invisible inside a retry.

The symmetry with `R-105` is exact and deliberate: there, the model decides whether a user's amendment
settled a plan; here, whether a user's answer settled a gap. Both refuse to put a parser in the seat
where judgement belongs.

---

## 13 · Gates — three levels, all programmatic ✅


| Level           | Gate                                                                 | Decided by | Basis               |
| --------------- | -------------------------------------------------------------------- | ---------- | ------------------- |
| **recon-job**   | `**recon-job-gate`** — is every match valid?                                                | code       | a real oracle       |
| **agent-recon** | `**agent-recon-gate`** — does every requested relationship have a finished run? | code       | mechanical          |
| **orch**        | `**orch-gate`** — every gap resolved-with-evidence or blocked?       | code       | composes task gates |


**Every one of them judges an output.** That is what makes them oracles, and it is also their limit:
none of them can see whether the *input* was faithful. `R-56` is where that bites.

🚩 `**R-56` — the `recon-job-gate` runs, but only its weaker half.** To be exact about what exists, because
"there is no gate" would be wrong:


| Dispatch kind                       | Who produces the numbers | `run_subA`?          | schema check | re-execution           |
| ----------------------------------- | ------------------------ | -------------------- | ------------ | ---------------------- |
| `ai_simple` / `ai_composite_paired` | **an LLM worker**        | yes (`:653`)         | ✅ runs       | ❌ `reexecute_fn=None`  |
| `internal_consistency`              | **an LLM worker**        | yes (`:774`)         | ✅ runs       | ❌ arg omitted ⇒ `None` |
| `per_tender` (tie-002)              | `verify_tie`, code       | no — `_gate_not_run` | —            | —                      |
| `lag` (tie-006)                     | code                     | no — `_gate_not_run` | —            | —                      |
| `crosstie` (xtie-001)               | code                     | no — `_gate_not_run` | —            | —                      |


**The gate is real and it rejects.** `gate_schema_check` (`contracts/outcome.py:96`) runs on both LLM
paths and returns `INVALID_OUTCOME` / exit-code 2 when a verdict's required fields are missing
(`VERDICT_REQUIRED_FIELDS`). That is a genuine check and it is wired up.

**The bottom three rows are correct, not a gap.** `reexecute` means *re-run `verify_tie` and diff*
(`verifier.py:230`). On a path where `verify_tie` **is** the producer, re-running it is a tautology —
code checking itself. There is no LLM claim there to verify, so `_gate_not_run` is the right answer.

**The gap is precisely the top two rows: on both paths where an LLM produces the numbers, the check
that verifies those numbers is switched off.** The gate detail says so in as many words —
`"result": "not_configured"`, *"no outcome has actually been re-executed by the gate yet"*
(`recon_runtime.py:150-159`).

That matters for the taxonomy claim, not just for coverage. § 13.1 places this design in the
**program-verifier** row *because a program judges the numbers against an oracle*. Field-presence is a
program judging **shape**, which is the **checklist-invariant** row — the one whose listed failure mode
is *"marks things done that aren't."* Re-execution on the two LLM paths is what earns the row the
design already claims.

#### 13.2 · Fixing it without moving it ✅

**No new module, and nothing renamed.** The gate already has exactly one home — `harness.run_subA`,
which `_gate_detail` already names as `"gate_function": "agents.harness.run_subA"`. It stays there.
A separate gate module would read as a second tool nested inside `subA_recon`, which is the same
confusion that sank `tie-gate` as a name (`R-32`).

**The reason the check is off is one line, and it is the default value.** `run_subA`'s signature is
`reexecute_fn=None` (`harness.py:55`). A gate part you have to remember to inject is one that will
eventually be `None` — and it is, at both call sites (`recon_runtime.py:654`, `:774`).

✅ `**R-101` · The fix is to delete the default, not to add a module.** `reexecute_fn` becomes **required**, so
every caller has to say what it wants — the two LLM paths pass the real check, and the deterministic
kinds pass an explicit "not applicable" rather than falling into it silently. `_gate_not_run` already
records that intent for the paths that skip the harness entirely; this makes the same thing explicit
for the paths that go through it. Forgetting becomes a `TypeError` instead of a silent pass.

**Nothing else moves.** `gate_schema_check` stays in `contracts/outcome.py`, `reexecute` stays in
`verifier.py`, `verify_tie` stays the arithmetic primitive that the gate calls a second time. Two
checks, one composer, same layout as today.

✅ `**R-56` — a gate result lives on the record of the thing it judged. No separate artifact.**
Previously the only record was an undocumented `2.5_gate` stage inside `work/tie/*.json` — a file
`database.md` B2 already supersedes, so the gate's own output had nowhere to live. The fix is a key,
not a file:


| Gate               | Judges          | Home                                                                |
| ------------------ | --------------- | ------------------------------------------------------------------- |
| `recon-job-gate`   | one run         | `file_relationship.runs[].gate` (`database.md` B2)                  |
| `agent-recon-gate` | one task        | `recon_agent_submitTo_orch[].gate` (`database.md` B4)               |
| `orch-gate`        | one round       | `orch_state_accrued.rounds[]` — **already works this way** (`R-11`) |


**A parallel `gate_<entity>` family was specced and rejected.** Two arguments for it did not survive:
that a gate result is *what code decided* while `recon_data` is *measurement* — but a `results[]` entry
already carries `created_at` / `session_id` / `by_entity`, so it is already a record of a run; and that
different gates need different check shapes — but the three gates judge three **different** things and
therefore never share a record, so no union type was ever at risk. Meanwhile `orch-gate` already stored
its verdict on the round record, so a new family would have made the existing case the exception.

One read now returns the result **and** why it passed or failed, which is the actual query. The cost is
that *"every gate failure on this case"* becomes three reads instead of one — not a query anyone makes.

That is also what makes `R-45`'s failure route carry information: `tasks[].gate.gate_errors` tells the
orch *why* before it re-plans, instead of a bare `failed`.

**And there is no "report mode".** An earlier draft proposed computing the diff without changing the exit
code so a human could inspect it first — that is a one-afternoon rollout tactic, not an architectural
option, and pairing it with "enforce" as if they were peers was wrong. With `R-45` deciding the route
and the inline `gate` key recording the reason, the behaviour is already fully specified: re-execution fails
→ `INVALID_OUTCOME` → fail up → orch observes and re-plans.

**One operational note that is not a design branch.** This check has never executed once, so the first
run against the known-good case may produce a burst of `INVALID_OUTCOME`. The system now handles that
correctly, but it will *look* like a regression and will burn orch rounds. Run it once deliberately
rather than discovering it mid-session.

`**goal_met` bottoms out in oracles, not opinions.** No LLM asserts done at any level. That makes
this a *program-verifier* exit — the strongest of the six patterns below, same class as "loop until
tests pass." Not a novel bet; a well-trodden one applied one level higher than usual.

#### 13.3 · The recon-job-gate in the value pipeline

In the value pipeline agent-recon writes the matches (`R-42`, § 9.5), so this is one of the paths
`R-56` names: an LLM produces the result. Re-execution here is the check that matters, and it is not
code checking itself, because a model made the matches.

**The gate proves every match is valid. The user proves agent-recon's choices are right.** No gate
can tell whether a valid match is the correct pair — two 500 rows can both pass every check.

It runs twice:

1. **On each write**, inside `make-match`: totals within delta-range, ids only from the batch, no
  row already in a live match, dates within range, evidence that differs from the
  runner-up. Stops a bad write before it lands.
2. **At the end of the run**, re-read from the source rows: every live match re-summed, at most one
  live match per row, `sum(lhs) − sum(rhs) = Σ delta over live matches + Σ unmatched lhs − Σ
  unmatched rhs`, params unchanged since approval. Catches anything the tool's own bookkeeping got wrong.

A failure is `INVALID_OUTCOME` and fails up (`R-45`). The result lives on
`file_relationship.runs[].gate` (`R-56`).

The replay test (recon-crux § 5) is monitoring, not a gate. It measures a flip rate on a sample and
never blocks a run.

### 13.1 · Exit-condition taxonomy (reference)


| Mechanism             | What ends the loop               | Failure mode                            |
| --------------------- | -------------------------------- | --------------------------------------- |
| no-tool-call (native) | model emits prose                | stops when it *feels* done              |
| terminal tool         | a designated tool fires          | premature firing ⇒ **the original bug** |
| checklist invariant   | no pending items, prose-enforced | marks things done that aren't           |
| **program verifier**  | **a program judges**             | **needs an oracle — we have one**       |
| model verifier        | second LLM grades                | self-grading optimism; a call/round     |
| budget                | turns / tokens / clock           | a fuse, not an exit                     |


Always ≥2: one semantic, one fuse.

---

## 14 · Who decides what ✅


| Layer           | The LLM decides                                                        | The LLM never decides                              |
| --------------- | ---------------------------------------------------------------------- | -------------------------------------------------- |
| **orch**        | decomposition, routing (dispatch vs inline), dependencies, final prose | whether a gap is resolved; whether the goal is met |
| **agent-recon** | which files to reconcile and with which params; which rows match in Phase 3 | whether a match is valid; whether it stands; the verdict |
| **code**        | *nothing* — Phases 1–2 and every check                                 | —                                                  |


---

## 15 · Retained principles, and open challenges

1. ✅ **The orch layer owns the achievement decision.** ✅ `**R-23`** *Sharpen:* the orch **layer**,
  not the orch **LLM**. Code inside the layer evaluates the gate. If the LLM decides, this rebuilds
   the self-graded exam that excluding `declare_goal_achieved` was meant to prevent.
2. ✅ **Two layers (orch + agent-recon).** ✅ `**R-24*`* The standing objection is Cognition's *"share
  full traces, not distilled summaries."* Our answer: the blackboard plus `result_ref` lets the orch
   **pull the full record** when it matters, so the summary is an **index, not a replacement**. Worth
   stating as a requirement rather than leaving implicit.
3. ✅ **`R-25` — CLOSED (see appendix *"Reconciliation by transaction groups"* § 3). Was
  CHALLENGED: "agent-recon's sub-agents handle the recon for parallelism."**
   Contradicts the existing finding that `subA_recon` is a typed tool whose rigidity is the feature.
   Parallelism does not require agenthood (see `R-20`). The recommendation was to keep them pure
   functions and parallelise the *calls* — `R-60` goes further and deletes the layer, which
   settles the question by removing the thing it was about.
4. ✅ **The recon-done gate is programmatic, not LLM.** Endorsed and generalised into the three-gate
  hierarchy above. The strongest idea in the design.

---

## 16 · Flag index — open items only

Decisions already made are marked ✅ **inline** at the point they apply, each with its own id;
they are indexed in § 16.1. This table is the remaining work.


| ID     | Where        | Open question                                                                                                                     |
| ------ | ------------ | --------------------------------------------------------------------------------------------------------------------------------- |
| `R-47` | § 7.1        | ⏸ **parked** — UI rendering only; content settled by `R-18`, nothing depends on it                                                |
| `R-58` | § 2.3        | Two limits of no-claim: simultaneous last-task wakes; a silent dead invocation                                                    |
| `R-62` | appendix § 5 | What scopes the coverage population — measure + period + file is the default                                                      |
| `R-64` | § 9.4        | A confirmed timing rule is case knowledge — it belongs in an append-note                                                          |
| `R-65` | § 9.2        | `case_period` must reach OBSERVE and every batch                                                                                  |
| `R-66` | § 10.2       | The answer records its own verdict; approval must not be inferred                                                                 |
| `R-67` | § 10.3       | `gate.blocked_on` must be consumed — a parked task is not an empty one                                                            |
| `R-131` | § 10.5      | Nothing checks the orch's combine — two gaps merged onto one question, answered once                                              |
| `R-132` | § 10.5      | `questions.asked_at` is null on every row the orch writes; make it real or drop it                                                |
| —      | appendix § 6 | Three defects, all independent of the migration: the `one_sided` denominator, the null case period, the closed measure vocabulary |


`R-63`, `R-68`, `R-69` and `R-70` belonged to the order pipeline and are archived with it
(`archive/batcherMatcherOrder.md`).

`R-25` is **closed** — see appendix *"Reconciliation by transaction groups"* § 3. subA was never
an agent, and deleting the layer settles the parallelism question by removing it.

Tracked elsewhere: `R-05` → `orch-memory.md` M-08 (same question). `R-43` `R-53` `R-54` `R-55` →
`assembler.md` (kept their ids).

### 16.1 · Decision index — settled items, by id

Every ✅ / ⚠️ call in this document carries an id, so a decision can be cited rather than
restated. These are **closed**; the open list is the table above.


| ID      | Where          | Decision                                                                                      |
| ------- | -------------- | --------------------------------------------------------------------------------------------- |
| `R-02`  | § 4.1          | three sources                                                                                 |
| `R-03`  | § 4.1          | the gate verdict is the outer loop's Observation                                              |
| `R-04`  | § 4.1          | round 1 orients, rounds 2+ deliver deltas                                                     |
| `R-05`  | § 4.1          | the cursor is a per-source tuple, not a single `seq`                                          |
| `R-06`  | § 4.2          | `assess_progress` is deleted outright, not demoted                                            |
| `R-07`  | § 5.1          | separation of concerns: THINK is unvalidated prose, COMMIT is validated structure             |
| `R-08`  | § 6.1          | two orthogonal axes; do not collapse them into one field                                      |
| `R-09`  | § 6.1          | confirmed                                                                                     |
| `R-10`  | § 6.1          | naming                                                                                        |
| `R-11`  | § 6.1          | store the verdict per round in `orch_state_accrued.json`, until the fold exists               |
| `R-12`  | § 7.1          | the close-out sequence                                                                        |
| `R-13`  | § 7.1          | a critic rejection re-opens a gap; it does not spawn a revision loop                          |
| `R-14`  | § 7.1          | `synthesize_and_reply` is a terminal tool, the exact pattern behind the original bug          |
| `R-15`  | § 7.1          | do not model flags as blocked gaps                                                            |
| `R-16`  | § 7.1          | implemented                                                                                   |
| `R-17`  | § 7.1          | `ask_user` is a state-setter; the run never suspends                                          |
| `R-18`  | § 7.1          | the reply surfaces what is outstanding, and hides how the work was done                       |
| `R-26`  | § 4.1          | retired: there is no pre-fetch, and no case data is hot                                       |
| `R-27`  | § 4.1          | the retrieval ledger must be injected, not just recorded                                      |
| `R-28`  | § 0            | "cold" collapses into "tools"                                                                 |
| `R-29`  | § 4.1          | a dispatched task's result is HOT, not cold                                                   |
| `R-30`  | § 4.1          | reads return the LATEST result by default                                                     |
| `R-31`  | § 4.1          | resolved by making the log immutable rather than by detecting supersession                    |
| `R-32`  | § 6.1          | gates are named by entity                                                                     |
| `R-33`  | § 6.1          | `gaps` renamed to `orch_plan`                                                                 |
| `R-34`  | § 6.1          | closed: `phase` is already scoped by its owner, same as the gates                             |
| `R-35`  | § 4.2          | the orch's own state is tool-gated too, not just the database                                 |
| `R-37`  | § 2            | at-least-once delivery, made safe by `answers_turn`                                           |
| `R-39`  | § 3.1          | THINK loops                                                                                   |
| `R-40`  | § 4.2          | THINK needs a read budget, and it is a flat constant: `_MAX_READS = 40` per round             |
| `R-41`  | § 2.1          | streaming is wanted, and it does not need a second channel                                    |
| `R-42`  | § 9.5          | agent-recon writes matches in the value pipeline; never the verdict                           |
| `R-43`  | § 9.1          | the task carries ids, not copies                                                              |
| `R-48`  | § 2.1          | a change feed, on a relational database                                                       |
| `R-56`  | § 13.2         | a gate result lives on the record of the thing it judged. No separate artifact                |
| `R-61`  | appendix § 3   | re-execution gets stronger                                                                    |
| `R-65`  | § 9.2          | `case_period` must reach OBSERVE and every batch                                              |
| `R-70`  | archive        | The extension rule — which rows vs how numbers; the matcher takes no shape parameter          |
| `R-71`  | § 2            | Resolved — no status field                                                                    |
| `R-72`  | § 2            | Turn routing — is this message an answer, or a new ask?                                       |
| `R-73`  | § 2.1          | What a chunk is, precisely                                                                    |
| `R-74`  | § 2.1          | Why the split matters — the orch would otherwise be woken 200 times by text                   |
| `R-75`  | § 2.1          | A `chunk` event carries its text inline, and that is not a payload copy                       |
| `R-76`  | § 2.3          | The write *is* the trigger                                                                    |
| `R-77`  | § 2.3          | Boundary 3 is not a component boundary, and that is why it has no trigger                     |
| `R-78`  | § 3.1          | The phase boundary is the tool class, not a signal                                            |
| `R-79`  | § 5.1          | The model never sees `orch_state.json`, and never rewrites it                                 |
| `R-80`  | § 5.3          | One asymmetry worth naming, since it is a design question and not drift                       |
| `R-81`  | § 6.1          | No silent exit — every terminating path emits an `orch_submitTo_user`                         |
| `R-82`  | § 6.1          | The manifest is therefore mechanically derivable from `gap.status` — no judgement, no overlap |
| `R-83`  | § 6.1          | `tie-gate` was considered and rejected                                                        |
| `R-84`  | archive        | Every question about shape lands on layer 1                                                   |
| `R-85`  | archive        | Offsets are positional only; `positional_type` records why, replacing calendar stepping       |
| `R-86`  | archive        | The batcher never reads a value to decide placement                                           |
| `R-87`  | archive        | A relation is a rule; an edit is a fact                                                       |
| `R-88`  | archive        | The target may not be finer than the coarsest side                                            |
| `R-89`  | archive        | Coarsening loses information, and the report must say so                                      |
| `R-90`  | archive        | The resolution ceiling is the documents', and it is not a defect                              |
| `R-91`  | archive        | `key` is opaque                                                                               |
| `R-92`  | archive        | Subtraction needs no operator                                                                 |
| `R-93`  | archive        | `one_sided` does not exist here                                                               |
| `R-94`  | § 9.2          | OBSERVE is inside the loop                                                                    |
| `R-95`  | § 9.3          | In the task loop THINK is the only model call; each Phase 3 batch is its own context          |
| `R-96`  | § 9.5          | `get-fidelity-snapshot` is bounded on both axes                                               |
| `R-97`  | § 9.7          | The gate must pass on a relationship reported open, with its reason                           |
| `R-98`  | § 9.7          | `blocked` is neither pass nor fail, and is reported as pass with a reference                  |
| `R-99`  | § 10.2         | An approval covers the plan it was given                                                      |
| `R-100` | § 10.3         | No prose column, and no `_assembler_details` counterpart                                      |
| `R-101` | § 13.2         | The fix is to delete the default, not to add a module                                         |
| `R-102` | appendix § 2   | Decision: delete the tie catalogue from the app entirely                                      |
| `R-103` | appendix § 2.1 | Answered: the coordinates move onto the recon rows                                            |
| `R-104` | appendix § 3   | Answered: the plan lands as a question card, via the orch                                     |
| `R-105` | appendix § 3   | Answered: an amendment is a new proposal, and approval is a round the model closes            |
| `R-106` | appendix § 7   | OBSERVE carries every append-note on the case, mandatory                                      |
| `R-107` | § 9.5          | Every list is closed; extending one is a design change, not a config change                   |
| `R-108` | archive        | Name the kind, never the thing — closed `dim_type`, open `dim`                                |
| `R-109` | archive        | A level name is not a definition — `level_defs` records the resolved form                     |
| `R-110` | archive        | Identity belongs to the registry, and it is recorded                                          |
| `R-111` | archive        | The denominator is what exists, not what could                                                |
| `R-112` | archive        | A key dimension resolves on both sides, or the job is refused                                 |
| `R-113` | archive        | Order is declared, never inferred                                                             |
| `R-114` | archive        | A cycle is not an order, and it is not a refusal either                                       |
| `R-115` | archive        | A null is not a key                                                                           |
| `R-116` | archive        | Add a key dimension to localise, not to describe                                              |
| `R-117` | § 9.4          | Run state: `file_relationship_run_rows`, `file_relationship_run_combinations`, `llm_calls`    |
| `R-118` | § 9.4          | `batch-size` 20; 40 tool calls a batch; no cap on rows in a match; no run cap                 |
| `R-119` | § 10.2         | The review card is a `match_review` question; decisions arrive as turn events                 |
| `R-120` | § 9.7          | Checkout promotes on `residual_gap: null`, and nothing else — code, not a second model call    |
| `R-121` | § 4.2          | A cache hit does not spend the read fuse — code-level, not prompt-level                        |
| `R-122` | § 4.1          | The retrieval ledger carries the read's outcome, not just that it happened — amends R-27       |
| `R-123` | § 4.2          | N consecutive stale (cached/errored/empty) reads force a notice, below the `_MAX_READS` fuse   |
| `R-124` | § 0.1          | Every component has one name, and the name mirrors the artifact it owns                       |
| `R-125` | § 10.5         | The question relay is five writes, and no hop carries prose across a layer                    |
| `R-126` | § 10.5         | `case_state_working_notes.note_type` gains `question_request` — no new table, no new tool      |
| `R-127` | § 10.5         | The agent-recon-gate exits `blocked` on the NOTE, because the question does not exist yet      |
| `R-128` | § 10.5         | `ask_user(gap_ids[])` — one question may block several gaps; the orch may also split one raise  |
| `R-129` | § 10.5         | `QuestionsQueue` serialises free-text questions only; cards with their own affordance stay out  |
| `R-130` | § 10.5         | The answer reaches agent-recon verbatim through OBSERVE, never through the dispatch prose       |
| `R-133` | § 10.5         | Agent-recon's re-entry self-check is its existing THINK loop, with one branch made explicit    |
| `R-135` | § 10.5         | The hand-back waits for the whole set — a counting barrier, the § 2.3 wake guard's shape       |
| `R-136` | § 10.5         | ONE question per row and per card, never two — refused at `ask_user`, not asked for in a prompt |
| `R-134` | § 0.1          | The appendix's recon compiler and the measure planner it served are deleted; § 2.2 is history  |


---

# Appended information

# Removing the tie catalogue; agent-recon proposes its plan

Status note, 2026-08-26. Records where the recon path actually stands after the
internal-consistency work, the decision to delete the tie catalogue outright, and the two
forks that decision opens. Nothing here is built yet except what § 1 and § 3 describe as
already in place.

> **Legend.** ✅ = decided · 🚩 = open · ⏳ = decided, not yet built.

---

## 1 · Where the three checks landed

**Gates.** Three of them, no LLM at any: `subA-recon-gate` judges the numbers (schema +
re-execution, inside `run_subA`); `agent-recon-gate` asks only whether every requested recon
returned a valid `Outcome`, recording the subA exit beside each verdict; `orch-gate` is the
superset — the same programmatic chain plus gaps, evidence, questions and flags, and it now
refuses a resolved gap whose task failed below.

**Agent-recon's history.** The requested recons always arrived with their attempts, latest
verdict and residuals, and duplicate plan entries were never possible (drafting is idempotent
per recon). What was missing was the rest of the case: learning that `recon-005` already ran
last session required the decider to *choose* to call `query_recons` — the same
"trusting the model to have read first" failure as the missing wake step one layer down. Now
folded into OBSERVE, assembled by code from `recon_data_report` joined with `recon_plan`
phases:

```
case_state.directory[] = {recon_id, about, recon_type, plan_phase,
                          attempts, latest_verdict, residuals, in_this_task}
```

Free (costs none of R-44's 15 reads), unmissable, and carries **signed** residuals so a
sibling that nets against this one is visible without a fetch. Prompt rules that go with it: a
recon at `tied` is not re-fired without naming what changed (a human answer, a promoted
hypothesis, a sibling's residual); an `open_exception` re-fired unchanged gets the same answer;
and a task needing a recon that does not exist on the case dispatches what it can, says what is
missing, and stops — creating recons is not available to it.

---

## 2 · The tie catalogue is deterministic everywhere — and there are two of them

They have swapped roles.


| what it is                                                                                                                                                                                   | who consumes it                                                                                                                                                               |
| -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `recon_runtime.TIE_CATALOG` — 7 hand-mapped instances with cell coordinates                                                                                                                  | `db_runner.run_p3_for_case` (seeds `recon_data`), `store/project.py` (legacy migration), `recon_adapter.live_worker` (execution, pair/family lookup) — **all code, no model** |
| `contracts/tie_catalogue/1.0.json` — 6 tie *types* (`completeness`, `cash_custody`, `balance_roll`, `banking`, `settlement`, `aggregation`) over measure prefixes, plus 4 tolerance policies | `config.py` snapshots it into `case_metadata.tie_types` → read by nothing but the orch's `get_case_metadata`, which calls it an archival snapshot                             |


So the vocabulary designed as *judgement input* — exactly what G1's planner prompt consumed
alongside the measure inventory — is inert, and the coordinate fixture that should be a
planner's *output* is the only thing driving the pipeline. Agent-recon sees neither; it is
handed recons that already exist.

✅ `**R-102` · Decision: delete the tie catalogue from the app entirely.** Archive it if useful, but it
leaves the live tree. The premise for keeping it does not hold — reconciliation is not an
enumerable list of tie shapes. It is an accounting principle: *the records we hold must match
the real world.* Tender information, sales, expenses and their receipts each demand
reconciliation because of what they are, not because a JSON file named the pairing. A catalogue
of tie types is a list that never finishes. Replace it later with a **skill** that lets
agent-recon reason about its own recon plan from those principles; proceed without either for
now.

### 2.1 · The fork this opens 🚩

`TIE_CATALOG` conflates two things:

- the **decision** — "SS card columns tie to the MBB acquirer statement";
- the **coordinates** that make it executable — `AL`+`Z`, rows 9–36, date column `B`.

Today the recon rows carry only a bounding box (`side_a`/`side_b`). Every kind-specific
detail — the eight tender pairings, the lag offsets and their day shifts, the `E22`/`E13`
target pairs, `combine`, `pair`, `family_group` — exists nowhere but that module constant.
Deleting it naively stops execution for every case, including the ones already in the dev
database and the demo fixture the recon suite is built on.

✅ `**R-103` · Answered: the coordinates move onto the recon rows.** They become per-recon data, not a
module constant — which is where they belonged the moment recons became database records.

⏳ Still to build: the migration that lifts all seven instances onto their rows, and the
dispatcher reading the spec from the row rather than from the import.

### 2.2 · What a planner would still need — ✅ BUILT

Steps 1–2 of item 10 were in place (measures assigned; `build_measure_inventory` producing the
shape a planner plans over). Step 3 is now done too.

The missing piece was: a plan naming `clearing.card.visa` in two files still has to compile
down to `Selector(["AL","Z"], rows 9–36)` before anything can execute it, and **no model
invents coordinates.** `pipeline/recon_compiler.py` is that compilation, and it is code with no
model in it. p2a2 already records `source_cell` on every value it extracts, so a measure's
cells ARE its coordinates: filter the transactions by measure and file, parse the addresses,
and the column set and row range fall out. Verified against `case-003`, which nobody
hand-mapped — `clearing.card.visa` resolves to `SS!Sheet1` col `AL` and `SPA!Sheet1` col `P`,
the same pairing the chua-a pack hand-writes, derived for a different month.

The one coordinate `source_cell` cannot give is the **date column**, because a date is a
dimension and no transaction is extracted from it. It is established rather than guessed: the
transactions carry a `row -> period` answer key, and a candidate column wins only by agreeing
with it on every row it can be checked against. That also settles the date-layout question
from the data — SS and CIH store real datetimes, SPA stores `2/2/2026` as text, and the layout
that agrees everywhere is the one that is used. Partial agreement is rejected.

`lag` and `internal_consistency` are still not compilable, and the compiler says so with a
reason rather than refusing silently: lag offsets are a hypothesis about settlement timing,
not a fact about where cells sit, and internal-consistency needs formula structure that
`p2a2_5_formula_edges` does not carry for these workbooks.

---

## 3 · Agent-recon proposes its plan before it starts

✅ `**R-104` · Answered: the plan lands as a question card, via the orch.** Not a side channel — the
existing `orch_submitTo_user` / `questions` path, so approval is a `questions` row with the
same lifecycle (`open` → `answered`), and the plan is visible in the same place as every other
thing the orch has asked.

Shape:

- agent-recon calls a tool to **propose** its recon plan before dispatching anything;
- the orch surfaces it to the user through the existing reply path;
- the UI renders it with the plan-approval component
(`frontend/components/workspace/plan-approval-card.tsx`) — approve button plus a free-text
box to amend;
- the answer folds back the way any answered question does, and only then does agent-recon
dispatch.

✅ `**R-105` · Answered: an amendment is a new proposal, and approval is a round the model closes.** The
user's answer is handed back to agent-recon as `their_answer`; **the model** decides whether that
settled the question, not a parser. Re-proposing the same steps reads the approval and dispatch
opens; proposing different steps is a revision and goes back as a fresh card, which waits again.
The loop repeats until the model proposes what was last approved.

Two things follow, and both are enforced in code
(`recon_adapter.propose_recon_plan`, tests in `test_recon_adapter.py`):

- **An approval covers the plan it was given, not the next one.** Otherwise the record the
`agent-recon-gate` checks the dispatch against is one the user never signed — an amendment
would be applied in place, unrecorded, under an approval granted for something else.
- **Plan identity is the ordered `recon_id` sequence, and nothing else.** That is the part the
user agreed to and the part the gate checks. `summary` and `why` are the model's words *about*
the plan; sending a reworded rationale back for a second signature would teach it to say less
rather than to plan better.

An UNANSWERED proposal is still not re-asked — a second card putting the same question to the
same person is a duplicate, not a round.

---

## 4 · Consequence to keep in view — ✅ RESOLVED

This section used to read: *"Until the planner exists, coverage gaps are something agent-recon
can report but not fix."* The planner exists now, and it lives where § 2 argued it should —
inside agent-recon, reasoning from the principle rather than from a catalogue of tie types.

The shape it took:

- **The orch does not decide that planning is needed.** `assign_task` accepts an EMPTY
`recon_ids`, which is the accurate message on a case nothing has planned yet: *"here is the
gap, I know of nothing that serves it."* Routing is the orch's job; deciding what a gap needs
is agent-recon's (§ 14). The guard that rejected the empty list forced the orch to reason
about recon coverage before it was allowed to delegate — two layers thinking about one thing.
- **OBSERVE carries the measure inventory** when the case has no recons, assembled by code and
free of the `R-44` read budget, exactly as `case_state.directory` is.
- `**propose_recon` takes measures and roles, never coordinates.** `R-42` holds unchanged: the
model reasons about what should tie, code establishes where it lives. A recon that will not
compile is not written, and the reason comes back so the model can revise.
- `**ensure_measures_assigned`** mirrors `ensure_file_profiled` — idempotent, own budget, a
status and never data. Without it the inventory is empty and there is nothing to plan over.
- **Authorship splits across two buckets**, and the bucket model was right to insist. The
`recon_data` row is Bucket 2 and system-written: what is true there is what the compiler
established. That agent-recon *wanted* the check is a decision, and it lives on the Bucket 3
`recon_plan` entry and on the `plan_approval` question the user answers.
- **The gate judges a planning task on what it produced**, not on an empty request — which
passes vacuously and is therefore worthless as a check.

What is still missing is coverage the compiler cannot yet derive (§ 2.2), and a fifth document
role: `match_file_roles` recognises SS/SPA/CIH/CCR by keyword and a case with anything else has
nowhere to put it.

---

# Reconciliation by transaction groups; subA collapses to a tool

Status note, 2026-08-27. Supersedes the `Tie` / `SideSpec` selector vocabulary of §§ 9–12 and
the sub-agent boundary of § 8. Written after running the design against real `case-004` ids —
§ 4 is that result, not an argument.

> **Legend.** ✅ = decided · 🚩 = open · ⏳ = decided, not yet built · ⏸ = parked.

---

## 1 · The vocabulary ceiling, and why widening it was the wrong move

Two days of work went into naming what a check may say: `align_on`, `grain`,
`tolerance_policy`, `window`, `combine`, `composite_day_match_min`, a six-value `kind` enum.
Every new reconciliation shape needed a new field, and every field needed plumbing through
`propose_recon` → `recon_data.spec` → `Tie` → `verify_tie`.

That ceiling is real — `grain` is `day|period`, `align_on` is unreachable from the model, and a
branch-keyed or lagged case cannot be stated *even if the model reasons perfectly*. But
widening it is treating the symptom. **The parameters exist only because the executor does the
selecting.**

---

## 2 · ✅ `R-60` — the agent supplies groups; code sums and compares

One tool, one real parameter:

```
reconcile(groups: [{key, lhs: [txn_id], rhs: [txn_id]}], tolerance) -> per-group sums,
         diffs, reconciled/total, residuals, coverage, integrity
```

Every parameter dissolves, because choosing the groups *is* the decision each one encoded:


| Was                | Becomes                                                              |
| ------------------ | -------------------------------------------------------------------- |
| `align_on`         | the agent grouped — branch, invoice, SKU, date, whatever it keyed on |
| `grain`            | the agent grouped — 30 ids one side, 1 the other                     |
| `window`           | the agent grouped — the sale and its settlement in one group         |
| `combine`          | the agent grouped — both ids on one side                             |
| `kind`             | gone; there is one operation, not a taxonomy                         |
| `tolerance_policy` | survives as a number — float comparison is genuinely code's          |


**Transaction ids, not cells.** A cell is a spreadsheet concept and a transaction is the domain
concept, so keying on cells makes the scanned-PDF case unreachable by construction. Nothing is
lost: every transaction carries `source_cell`, `source_file_name`, `source_tab`. On `case-004`
**100 % of rows have an id** against 69 % with a cell — the id is the more reliable handle, and
eight hex characters means a month across eight tenders is ~2 kB.

---

## 3 · ✅ `R-25` closes — subA was never an agent

Principle 3 has been CHALLENGED since it was written: *parallelism does not require agenthood.*
This settles it. What is deleted is subA **as a layer** — its own prompt, budget and transcript.
What survives is the pure function that sums and compares, and the numeric gate that
re-executes it, now called as a tool by agent-recon rather than dispatched to.

Boundary 3 / 3′ (§ 2.3) therefore disappears rather than changing: it was already "not a
component boundary, and that is why it has no trigger." The three-gate hierarchy (§ 13) is
unchanged in substance — the `subA-recon-gate` becomes the tool's own re-execution check.

✅ `**R-61` — re-execution gets stronger.** The gate re-sums *those exact primary keys* instead
of re-resolving a selector that may have drifted. Evidence a recon cites becomes a list of ids.

---

## 4 · ✅ Verified — it reproduces the demo's hardest case exactly

Three cases expressed as groups against real `case-004` ids. **None needed a parameter.**


| Case                                      | Result                                              |
| ----------------------------------------- | --------------------------------------------------- |
| Visa + Mastercard composite, SS vs SPA    | 7/7, no residuals                                   |
| SINOPAY lag, `SS.TNG(d) == F(d) + C(d+1)` | 22/25 — residuals **Feb 5 −962.00, Feb 11 −829.00** |
| 27 daily Amex vs the monthly figure       | shape holds; surfaced the period defect below       |


The demo encodes the SINOPAY rule as a hand-written per-column table —
`[{column: F, offset_days: 0}, {column: C, offset_days: 1}, {column: O, offset_days: 0}]`.
`test_lag_residuals_are_feb_5_and_11` asserts its residuals are `[-962.0, -829.0]`.
**The grouping reproduces both to the cent**, with no offset field and no
`lag_components` — the "+1 day" is simply which id went in the group.

⏳ **The `Window` on `Tie` built this session is superseded by this and should be reverted with
the migration.** It works and is tested (`_pair_within_window`, asymmetric by construction), but
it is the parameter approach and `R-60` removes the need for it.

---

## 5 · ✅ `R-62` — coverage is what makes agent selection safe

A selector was at least mechanically complete. A hand-picked list can quietly omit three rows
and still look clean, and **silent omission is the one real risk `R-60` introduces.**

So every call reports it: *"grouped 224 of 267 transactions matching this measure, period and
file — 43 unaccounted."* Only computable because the store knows the whole population, and it
is the reason agent-side selection is safe rather than merely convenient. A duplicate id within
a side is refused outright — impossible to test against "column P rows 9–36", trivial against a
list.

✅ `**R-42` restated, not weakened.** agent-recon must now see values — grouping a sale with its
settlement requires knowing they are the same amount. The invariant was never *"it does not see
a number"*; it is **"it does not produce the verdict."** Code sums, code gates, and the only
source of a verdict is still one level down.

---

## 6 · 🚩 Defects this surfaced, all independent of the migration


| Where              | Defect                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `verifier.py:176`  | `checked = matched + within_tol + mismatched` — `**one_sided` is not counted.** A day with a value on one side and nothing on the other cannot lower the score. Live: `recon-001` reports `MATCHED 27/27` from a 61-row grid where **34 rows are one-sided** and the samples are January.                                                                                                                                                                                          |
| `case_metadata`    | `period_start` / `period_end` are null; day-grain transactions span `2026-01-01 .. 2026-03-03`. Nothing bounds the selector, which is *why* those 34 rows exist. The inventory does carry `dim_coverage.period_min/max`, so the period is visible — it is simply not enforced.                                                                                                                                                                                                     |
| measure vocabulary | 2 098 unlabelled rows, **every one carrying a `pattern_id` and flagged `ambiguous*`*. The assigner was right to refuse: `WECHATPAY`, `ALIPAY`, `BEEPIT`, `AIRASIA`, `CXMPOINT` are not in the 30-measure list. A vocabulary gap, not a pipeline failure — and `measure_path` is a free dotted-path domain over a per-case array, so extending it is an append, not a migration. Most such rows are `value: 0.0000` and should be waived as zero-activity, exactly as the demo did. |


---

## 7 · ⏳ agent-recon's tool catalogue

Reads go 5 → 9; the layer gains its first write.


| Tool                      | Note                                                                                                                                                                                                                                                                                                                         |
| ------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `get_append_note_accrued` | Same implementation the orch has. Counterpart to the write.                                                                                                                                                                                                                                                                  |
| `query_transactions`      | The rows, with values — `R-60` cannot work without them.                                                                                                                                                                                                                                                                     |
| `get_recon_data_report`   | Already exists as `query_recons`; a rename, not new code.                                                                                                                                                                                                                                                                    |
| `get_fidelity_snapshot`   | **New.** ~20 rows of a sheet, defaulting to the **data region** (`data_row_start`), header row always included, `from_row` to page. Rows 1–20 would show preamble: MBB's data begins at row 675.                                                                                                                             |
| `append_note`             | **New, and the first writer this table has ever had.** `orch/findings.py` already reads `append_note_accrued` as one of three finding sources, so anything appended surfaces in the orch's next round with no new plumbing. Accrued-only; the inline half of the dual-storage rule stays unbuilt by decision, not oversight. |


✅ `**R-106` · OBSERVE carries every append-note on the case, mandatory.** Present on every call, saying so
explicitly when empty — an absent block and an empty block must never be confusable. This is the
only route by which *"this acquirer settles on six days"* reaches the next case, since OBSERVE is
pushed and there is no later fetch.

🚩 `**R-62` · Open before migrating.** What scopes the coverage population — measure + period + file is
the obvious default, and it is the single decision that makes `R-62` a useful guard or noise.