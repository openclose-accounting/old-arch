# ReAct loops — agent architecture

Control flow **and context injection**: what runs when, and what is in front of the model at each
phase.

**Scope discipline:**

- **This doc** — the loops (phases, ordering, enforcement, exits) and **what gets injected where**.
- `orch-memory.md` — a straight reference for orch-owned artifacts. Definitions only, no plan.
- `database.md` — case/session data. Facts live there; never redefined here.
- `tools.md` — the tool catalogue: every tool the orch can call.
- `assembler.md` — how a `Reference` becomes a record: the registry, PUSH/PULL, the boundary register.
- `dashboard.md` — what is **not yet true**: provisioning, code-behind-spec, and deferred decisions.

> **Legend.** ✅ = decided · 🚩 = open, **each carries an ID** (`R-nn`) — full index at the end.

---

## 0 · The whole system, one picture

Four layers, three boundaries, one direction of travel per boundary. Downstream carries an **id**;
upstream writes a **record**, and that write is the trigger (§ 2.3).

```mermaid
flowchart TD
    U([user])
    U -->|"turn-042 · text never travels"| DB1[(turns)]
    DB1 --> IC{{"intent-classifier<br/>answer, new query, or pleasantry?"}}
    IC -->|new query / answer| ORCH

    subgraph ORCHL ["ORCH — decomposes and routes. Never touches a number."]
      ORCH["OBSERVE → THINK → COMMIT → GATE → CLOSE-OUT"]
      OP["objectives → gaps → tasks"]
      ORCH --- OP
    end

    ORCH -->|"assign_task: gap_id + recon_ids + dispatch"| AR

    subgraph ARL ["AGENT-RECON — decides WHAT to compare and WHICH rows"]
      AR["OBSERVE → THINK → ACT → GATE → SUBMIT"]
      ARP["groups transaction ids into lhs / rhs"]
      AR --- ARP
    end

    AR -->|"N in parallel · groups of txn ids"| RJ
    RJ["<b>recon-job</b> — pure function, no model<br/>sums, compares, re-executes"]
    RJ -->|"Outcome + recon-job-gate"| AR

    AR -->|"recon_agent_submitTo_orch<br/>gate + produced[] · no prose"| ORCH
    ORCH -->|"orch_submitTo_user + assistant turn"| DB2[(replies)]
    DB2 --> U

    CS[("case data — the one source of truth<br/>transactions · profiles · recons · notes")]
    ORCH -.->|pull| CS
    AR -.->|pull| CS
    RJ -.->|"read + append results"| CS

    style ORCH fill:#E5EBF4,stroke:#27508C,stroke-width:2px,color:#161C26
    style AR fill:#E5EBF4,stroke:#27508C,stroke-width:2px,color:#161C26
    style RJ fill:#E4EFE8,stroke:#1E6E4B,stroke-width:2px,color:#161C26
    style IC fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style CS fill:#F6E7DF,stroke:#A8492A,color:#161C26
    style OP fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style ARP fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style U fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style DB1 fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style DB2 fill:#FFFFFF,stroke:#5A6675,color:#161C26
```



**What each layer may decide** (§ 14 in full): the orch decomposes and routes but never judges a
number; agent-recon decides which comparisons to make and which rows belong on each side, but never
declares a match; recon-job decides nothing at all. **Only code produces a verdict**, at every level.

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
| `record`     | any record lands — a `recon_data` result, a question, a `recon_agent_submitTo_orch` submission | ~20 per run                                 |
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
`result_ref`; SUBMIT returns *"a record plus an id"* (§ 9.6). A phase that needs a fact fetches it.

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
| 2   | orch → agent-recon         | down      | a `tasks` entry carrying `recon_id` (`R-43`)                             | write to `orch_state.json` (A1) |
| 2'  | agent-recon → orch         | up        | `recon_agent_submitTo_orch` (B4) — `gate` + `produced`                   | the write                       |
| 3   | agent-recon → `subA_recon` | down      | `tie_id` + `answer_ids`; the packet is assembled at launch               | **none — a function call**      |
| 3'  | `subA_recon` → agent-recon | up        | an `Outcome` — a return value                                            | **none — a function return**    |
| 4   | agent-recon → profiler     | down      | `file_id`, via `ensure_file_profiled` (§ 9.5)                            | **none — a function call**      |
| 4'  | profiler → agent-recon     | up        | a status; the *records* land in Bucket 2 under `by_entity: profiler`     | **none — a function return**    |


✅ `**R-77` · Boundary 3 is not a component boundary, and that is why it has no trigger.** `subA_recon` is a
pure function called in-process (`R-20`), so its result returns rather than being published. The
record it produces is written by agent-recon, one level up, as a `recon_data.results` entry with the
`recon-job-gate`'s verdict attached. Boundaries 1 and 2 are real component boundaries and therefore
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
    participant SA as subA_recon

    rect rgb(238, 245, 255)
    Note over U,AR: DOWNSTREAM — the ask travels as an id
    U->>DB: write turn-042 to turns.jsonl
    DB-->>O: wake — the write is the trigger
    O->>DB: read turn-042, then case_overview and reads
    O->>DB: assign_task — task entry carries recon_id
    DB-->>AR: wake
    end

    rect rgb(240, 240, 240)
    Note over AR,SA: in-process — no triggers at this layer
    AR->>DB: get_recon recon-004
    AR->>SA: subA_recon tie_id — packet assembled at launch
    SA-->>AR: Outcome — a function return
    AR->>DB: append recon_data.results entry with gate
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
concurrency (§ 9.3 — N jobs in flight) and needs either an atomic check-and-claim or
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

✅ `**R-26` — retired: there is no pre-fetch, and no case data is hot.** `recon_data_report` and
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
broken. What stays cold is *granularity*, not the record: the headline (verdict, sums, matched
count) is injected; `day_grid` / `cell_refs` are pulled only if needed. `database.md` already marks
those two "optional, bulky."

✅ `**R-30` — reads return the LATEST result by default.** `recon_data.results[]` is an append-only
time series; the default read is its newest entry, history opt-in via `include_history`
(`recon_data_report.latest_verdict` already assumes this). A run never reasons over a stale result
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
never-fetched entry from a fetched one. Pointers only, so it stays cheap.

✅ `**R-05` — the cursor is a per-source tuple, not a single `seq`.** `orch_findings_log` is a **view** over
three append-only sources (`recon_data.results`, `case_state_working_notes`, `append_note_accrued`), so
a `seq` assigned when the view is built is not durable across rebuilds. The cursor records the last
position **in each source**:

```jsonc
"last_seen": { "recon_data.results":        { "recon-004": 3, "recon-005": 1 },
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
| **case**         | `recon_data`, `recon_data_report`, `case_all_transactions`, `transaction_group`, `file_profiles/`, `append_note_accrued` | `database.md` B2 |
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
| **conversation** | `ask_user`                                                                                       | `questions` (`database.md` B3), `orch_plan` |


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
cannot. § 9.5 gives agent-recon a scoped `query_transactions`; whether the orch keeps its own is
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
The run-level record is `orch_gate`, which removes the collision with `recon_data`'s
recon-level `verdict` enum (`MATCHED`, `GENUINE_VARIANCE`, …) — two different things had one word.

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
ask_user  ──▶ writes questions.json (B3) + marks the gap blocked_on_user
              │
              └──▶ frontend reads questions.json, shows the question
                      │
                      user answers ──▶ written to turns.jsonl + questions.answer
                                          │
                                          └──▶ trigger(turn-NNN) ──▶ orch starts again
```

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

## 8 · Batchers and Matchers

### 8.1 · Overview

**Three layers, one pipeline.** Flexibility belongs to the first, arithmetic to the second,
judgement to the third, and the whole design rests on keeping those boundaries sharp.


| Layer           | Function                                          | Decides                              | Never                             | Defined in |
| --------------- | ------------------------------------------------- | ------------------------------------ | --------------------------------- | ---------- |
| **1 · batcher** | forms the groups                                  | *which rows are compared with which* | reads a value to decide placement | § 8.2.2    |
| ↓               | `matcher_job` — the only thing that crosses 1 → 2 |                                      |                                   | § 8.2.3    |
| **2 · matcher** | compares them                                     | nothing — it sums and subtracts      | forms a group, or parses a key    | § 8.2.4    |
| **3 · gate**    | judges the result                                 | whether the work is trustworthy      | re-does the work differently      | § 8.2.5    |


✅ `**R-84` · Every question about shape lands on layer 1.** A settlement lag, a coarse side against a
fine one, composites, cross-ties — all of them are *which rows*, so all of them are the batcher's. Layer 2
never grows a parameter, and that is the property that keeps this from re-accumulating a taxonomy
(`R-70`, § 8.2.4).

---

### 8.2 · batcherMatcherOrder

The whole compute path in one place: how the three layers are **reached** (§ 8.2.1), what the batcher
*decides* and how it forms the groups (§ 8.2.2), the frozen contract it emits (§ 8.2.3), what the
matcher does with it (§ 8.2.4), and how the gate is run over the result (§ 8.2.5).

#### 8.2.1 · Accessing batcher, matcher, and gate

**Two entry points, and there is no third.** Batcher and matcher are one pipeline — they are two
functions only in the sense that a frozen contract sits between them (§ 8.2.3) — and the gate is a
separate call that runs *over* what that pipeline produced rather than inside it.

One call reaches that pipeline, and it is named `**batcherMatcherJob`**. It is deliberately *not*
called a recon job: a recon job is the larger unit of work defined in § 9.2 — one attempt at one
recon, spec through gate record — and a `batcherMatcherJob` is the compute step inside it. One recon
job issues one `batcherMatcherJob` and then one gate call; naming them the same thing would hide the
fact that the second is independent of the first.


| #     | Entry                 | Call                       | What you supply                                                                                                                                                           | What comes back                                        |
| ----- | --------------------- | -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| **1** | **batcher + matcher** | `batcherMatcherJob({ … })` | **either** a batch spec — two side selections, a scope, and one grouping instruction — `key_by` **or** `relation` — **or** a complete `matcher_job` you formed and edited | the frozen `matcher_job` **and** the outcome (§ 8.2.4) |
| **2** | **gate**              | `recon-job-gate` (§ 13)    | the frozen `matcher_job` and the outcome it produced                                                                                                                      | `gate.checks[]` (§ 8.2.5)                              |


**The two input forms of entry 1 are not two pipelines.** A batch spec is the 95 % case: one call,
and the model never types a transaction id. Handing in a `matcher_job` instead is for the shapes a
relation should not be asked to express — a single entry keyed into the wrong month — where the
model calls `batch` as a **read** (§ 9.5) to preview the groups, edits the two that are wrong, and
submits the result. Both forms normalise to a frozen `matcher_job` before anything is summed, so the
matcher cannot tell which one it came from; the edit is local and inspectable, it appends to
`matcher_job_parameters.edits`, and the job stays replayable either way (§ 8.2.2.3).

**The gate is called separately because it re-executes.** It is handed the frozen job and the claim,
re-sums *those exact ids*, and diffs against what was returned; folding it into the call that
computed the numbers would make one process both the author and the auditor of the same result. It
is also the reason the `matcher_job` is frozen on issue rather than rebuilt — there would be nothing
independent to replay (§ 8.2.3).

**What is deliberately not an entry point.**

- **No matcher on its own.** Supplying a `matcher_job` looks like calling the matcher directly, but
it is still a `batcherMatcherJob`: the job is validated and frozen on the way in, and the record it
leaves is indistinguishable from one the batcher formed. A route that reached the matcher without that would
produce a verdict with no replayable job behind it.
- **No batcher on its own — into a verdict.** `batch` exists as a *read*: it reads no value and
returns no comparison, so a preview can never be mistaken for a result (`R-86`, § 8.2.2.1).
- **No second argument.** Nothing accompanies the job into the matcher; every question about shape
was answered before entry (`R-70`, § 8.2.4).

#### 8.2.2 · Batcher — forms the groups

**Input:** two side selections, a scope, and one grouping instruction. **Output:** exactly one
`matcher_job` (§ 8.2.3). Everything flexible in this design lives here.

```jsonc
batch({
  "lhs": { "measure": "clearing.card.amex",         "role": "SS"  },
  "rhs": { "measure": "bank.settlements.card.amex", "role": "CCR" },

  // what is in play at all — zero or more typed constraints, ANDed
  "scope": [
    { "dim": "txn_date", "dim_type": "ordinal", "op": "between",
      "value": ["2026-02-01", "2026-02-28"] }
  ],

  // exactly one of these two:
  "key_by": [                             // DIMENSIONAL — file each row under its own dim value
    { "dim": { "lhs": "txn_date", "rhs": "trans_dt" },   // named per side; "txn_date" alone
      "dim_type": "ordinal", "level": "day" }            //   is shorthand for both (R-112)
  ],
  "relation": "L[n] == R[n+6]"            // GEOMETRIC   — file rows by position in the series
})
→ matcher_job                             // § 8.2.3
```

**Nothing in the batch spec names a date, a period or a grain.** `txn_date` above is a *dimension
the documents happen to carry*, supplied by the caller like any other; swap it for `store_id`,
`terminal`, `invoice_no` or `sku` and the same call still means something. What the batcher is told
is never *"this is time"* — it is `**dim_type`**, which says how far the values can be reasoned
about, and that is the whole of its knowledge. This is the `{ref_type, ref_id}` construction of
§ 2 applied one layer down: **the type tag carries the context for reporting and constrains only
what may be *done* with the value; the value itself is opaque and unconstrained** (`R-108`).

**Dimensional grouping** files a row under its own dimension value. `key_by` is an **array** of
typed dimension refs and the group key is the tuple, so a composite key — day *and* store — is the
ordinary form rather than a special case. `key_by: []` is legal and means one group for the whole
selection. This is the 95 % case and it answers every question about **resolution**.

**Geometric grouping** files a row under a key that is *not* its own dimension value, which is the
one thing a dimensional rule can never do — and the reason lag and boundary cases exist at all.

##### The typed dimension ref — `{dim, dim_type, level}`

Three fields. `dim` names the thing and is open; the other two say what may be *done* with it and
are closed.


| Field      | Closed?                | What it is                                                                                                                                                                                     |
| ---------- | ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `dim`      | **no**                 | which dimension, **named per side** — `{ "lhs": "txn_date", "rhs": "trans_dt" }`. A bare string is shorthand for the same name on both, and is **expanded before the job is frozen** (`R-112`) |
| `dim_type` | **yes**                | `nominal` | `ordinal` | `cyclic` — what may be inferred from a value, and nothing else about it                                                                                                |
| `level`    | **yes, per dimension** | how a value becomes a key: `exact`, `all`, or a level the dimension publishes. Recorded *resolved*, never as a bare name (`R-109`)                                                             |


✅ `**R-108` · Name the kind, never the thing.** The batcher is given a type, not a subject. It has no
concept of *date*, *period*, *day* or *month*; it has `ordinal`, and a ladder of level names the
**dimension** publishes. Everything time-flavoured in this design is a value the caller passed in.
A `period` parameter, or a `key_at: day|week|month|quarter`, would have hard-coded one dimension's
ladder into the one function that must stay shape-free — and every recon keyed on a store, a
terminal or a contract number would then have had to lie about being a date.

`**dim_type` — three values, and the split is *what may be inferred from a value*, nothing else.**


| `dim_type` | The batcher may                                    | Legal scope `op`                    | Orderable              |
| ---------- | -------------------------------------------------- | ----------------------------------- | ---------------------- |
| `nominal`  | compare values for equality                        | `eq` | `in`                         | no                     |
| `ordinal`  | equality, plus a **declared** total order          | `eq` | `in` | `between`             | yes                    |
| `cyclic`   | equality, plus a **declared** successor that wraps | `eq` | `in` | `between` (as an arc) | no — no first, no last |


Three, because three is what the batcher does differently. **Levels are orthogonal to all of them**:
any dimension may publish a ladder, ordered or not. `country → region → continent` is a hierarchy
with no meaningful order; `day → week → month` is a hierarchy that also happens to be ordered;
`hour → part_of_day` is a hierarchy on a cycle. Coarsening needs a *parent* function, not a
comparator, and conflating the two is what would have forced `country` to pretend to be ordinal.

✅ `**R-113` · Order is declared, never inferred.** `ordinal` means *this dimension published an
order*, not *these values happen to sort*. Lexicographic fallback is banned outright, because it is
the failure that runs clean: `between "Argentina" and "Brazil"` on a `country` dim would return a
plausible, wrong, silently-empty-of-Belgium answer, and nothing downstream could tell. A dimension
with a ladder but no declared order is `nominal` — it gets levels, and it does not get `between`.

✅ `**R-114` · A cycle is not an order, and it is not a refusal either.** `time_of_day`,
`day_of_week`, `month_of_year` and a fiscal wrap have a successor but no beginning, so `between` on
them means the **forward arc** from `value[0]` to `value[1]` along the declared cycle — `["22:00", "02:00"]` is four hours spanning midnight, not the empty set an ordinal reading returns. Two
consequences follow, and both are refusals: a cyclic dim may not be the sole `order_by` for
`mode: geometric` (`R[first]` has no referent on a ring), and `R-88`'s coarsest-common-level floor
still applies but its ladder is the cycle's, not an ordering's.

**Levels carry their definition, not just their name.**

`week` is not self-describing: Monday-start and Sunday-start produce different groups from identical
rows. Nor is `month` on a fiscal calendar, nor `day` applied to a timestamp, which needs a timezone
before an instant belongs to a date at all — and two sides in different zones will fold the same
moment onto different keys.

⚠️ `**R-109` · A level name is not a definition.** A published level resolves to a definition, and it
is the **resolved** form that goes on the frozen job in `matcher_job_parameters.level_defs` —
`{"level": "week", "anchor": "monday"}`, `{"level": "day", "tz": "Europe/London"}`,
`{"level": "month", "calendar": "fiscal", "starts_on": 26}`. Two jobs quoting the same level name and
producing different groups is the reproducibility failure this closes: the gate re-executes ids, not
buckets, so nothing else in the design would catch it. A level whose definition cannot be resolved
is a refusal, not a default.

**Identity, normalisation and nulls.**

`nominal` compares values for equality — which makes *what counts as equal* the whole question, and
it is not the batcher's to answer. `"12 High St"`, `"12 High Street"` and `"12 High St."` split into
three groups, each with one side, each a residual under `R-93` — a branch that reconciles perfectly
reports as three failures.

⚠️ `**R-110` · Identity belongs to the registry, and it is recorded.** The batcher never case-folds,
trims, or canonicalises anything: a batcher that quietly decides two labels are one is making a
semantic judgement with no gate over it. Where a dimension has a canonical form the **registry**
declares it, the batcher applies it by reference, and
`matcher_job_parameters.normalised_by` records which form was applied per dimension — so a report
can say *"grouped on `branch_id`, addresses canonicalised by `uk_address_v2`"*. The guidance that
follows from this is blunt: **key on identifiers, never on descriptions.** `branch_id`, not
`branch_address`; `country_iso3`, not `"United Kingdom"`. A description is a report label, and
labels are `cell_refs`' job.

⚠️ `**R-115` · A null is not a key.** A row whose key dimension is missing goes to `unplaced` with a
reason, never into a group under `""` or `null`. Grouping the absences together would compare rows
whose only shared property is that nobody recorded the thing being compared on.

`**scope` — what is in play, and the only place a bound is expressed.**

```jsonc
"scope": [
  { "dim": "txn_date", "dim_type": "ordinal", "op": "between",
    "value": ["2026-02-01", "2026-02-28"] },
  { "dim": "currency",  "dim_type": "nominal", "op": "in", "value": ["GBP"] }
]
```

An array of typed constraints, ANDed, applied identically to both sides — `dim` takes the same
per-side form as in `key_by`. `op` is `eq | in | between`; `between` requires a declared order
(`R-113`) or a declared cycle (`R-114`), so it is a refusal on `nominal`. `**scope: []` is legal and
means the whole selection**, which is not a convenience: it is the unbounded-selector defect of
appendix § 6 made visible on the record rather than left implicit in a null period, and `R-62`
scopes the coverage population from exactly this array.

Selecting is not placing. Scope decides which rows exist for this job; `key_by` and `relation`
decide which rows are compared with which. `R-86` still holds across both — neither reads a value
to decide placement.

##### The key is a tuple, and the tuple has a cost

`key_by` is an array, so `(day, branch, currency)` is one key and composite grouping needs no new
construction. What it does need is a denominator that does not lie:

```
key_by: [day, branch_id, currency]     28 × 40 × 3  = 3,360 possible tuples
                                       613 occupied  (rows on at least one side)
                                       412 agreed
```

⚠️ `**R-111` · The denominator is what exists, not what could.** A group is emitted only for an
**occupied** tuple — one carrying rows on at least one side — so `reconciled` reads `412/613` and
never `412/3360`. The Cartesian product is not evidence of anything, and reporting against it turns
a clean recon into an apparent catastrophe the moment a second key dimension is added.
`matcher_job_parameters.key_space` records `{possible, occupied, single_sided}` so the sparsity is
*visible* rather than either hidden or fatal. This is a statistic about **keys**, not a verdict
category — `R-93` still stands, and a single-sided group is still an ordinary residual.

⚠️ `**R-116` · Add a key dimension to localise, not to describe.** `R-88` floors how *fine* each
level may go; this ceilings how *many* dimensions the key carries. Each one multiplies the tuple
space and thins every group, and a group of one row against one row is no longer a reconciliation —
it is a lookup, and it fails on any timing difference at all. **Key at the coarsest tuple that still
localises a discrepancy**, and put the rest in `scope`, where narrowing costs nothing. Currency
usually belongs there; a mixed-unit job is already a refusal, so keying on it buys nothing a scope
constraint does not.

##### Both sides must name the dimension

⚠️ `**R-112` · A key dimension resolves on both sides, or the job is refused.** `dim` is stored as
`{lhs, rhs}` on the frozen job — always, with the bare-string shorthand expanded on the way in — for
the reason `groups[].lhs` is always a list: the record must not have two shapes. Three refusals
follow, all at spec time in the batcher, none of them a coverage finding:


| Condition                                                        | Why it is a refusal, not `unplaced`                                          |
| ---------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| the dim resolves on one side only                                | 100 % of a side unplaced is a spec error wearing a coverage report's clothes |
| the two sides' dims differ in `dim_type`                         | `nominal` against `ordinal` has no common level ladder to meet on            |
| the two sides' levels resolve to different definitions (`R-109`) | Monday-weeks against Sunday-weeks is a silent mis-join                       |


**Same name is not same meaning.** Names resolve per side, against that side's own document and
role — the `txn_date` on `doc-11` and the `txn_date` on `doc-12` are two registry entries, and the
job records both. This is what makes the *transaction date vs posting date* collision visible: the
two sides are not assumed to mean one thing because they spell it one way. Where they genuinely are
different dimensions that must still align — a sale keyed on transaction date against a settlement
keyed on settlement date — that is a `relation`, not a key, and `R-87` is the reason: it is a rule
about the acquirer, worth storing and reusing, not a fact about these rows.

##### 8.2.2.1 · The relation language, in full

```
L[n]  R[n]        the nth item of a side, in its declared order
R[n+k]            k rows later in the series — the only offset the grammar has
R[n..n+k]         a RANGE — every row from n to n+k, summed
R[*]              the whole side as one member
R[first] R[last]  the endpoints — for opening/closing balances
R.F[n]            a named component, when a side draws from several columns
==  +  -          the only operators
```

That is the entire grammar. No multiplication, no conditionals, no functions.


| Real shape                               | Relation                     |
| ---------------------------------------- | ---------------------------- |
| six-day settlement cycle                 | `L[n] == R[n+6]`             |
| the demo's SINOPAY rule                  | `L[n] == R.F[n] + R.C[n+1]`  |
| a settlement covering three days         | `L[n..n+2] == R[n]`          |
| 28 daily rows against one monthly figure | `L[*] == R[n]`               |
| roll-forward                             | `L[first] + L[*] == L[last]` |


✅ `**R-85` · Offsets are positional only — there is no stepping by dimension value.** `R[n+k]` steps
to the k-th next *row*, and that is the only offset the grammar has; there is no `R[d+k]` to step
along a dimension. A second grammar for stepping by value bought nothing but a way for `[n+1]` and
`[d+1]` to silently disagree across a gap in the series — a weekend, a closed store, a skipped
invoice number — which is exactly where lags bite. Value stepping's only real use was giving a
cross-boundary jump a name a person could recognize — *"this group is the last key of one side,
matched forward into the next"* — and that naming is what `positional_type` records instead of a
second grammar: one or more rationale tags saying why an offset was used at all, drawn from a
**closed set of four** — `sequence_lag`, `boundary_crossing`, `component_split`, `coverage_span`.
It is an array because one relation can carry more than one reason. The four are defined with their shapes in § 8.2.3, and recorded as
`matcher_job_parameters.positional_type`; a value outside the set is a refusal (`R-107`).

✅ `**R-86` · The batcher never reads a value to decide placement.** It places rows by position and dimension
only. If it could look at amounts to choose a partner it would be doing the matcher's job with none
of the matcher's gate, and a wrong pairing would arrive pre-justified.

✅ `**R-87` · A relation is a rule; an edit is a fact.** *"This acquirer settles T+6"* is a relation, storable
in an append-note and reusable next case (`R-64`). *"The Feb 11 entry was keyed into March"* is one
group with one id moved — writing it as a relation would claim a pattern that does not exist.

##### 8.2.2.2 · Resolution — mixed native levels, and the rollup that is not an operation

There is no "sum the fine rows to make the coarse one" step, because a group already sums its side.
Nor do the two sides have to sit at the same native level of a dimension; that is the ordinary case.
`lhs` is a sales summary carrying 12 rows at `month`, `rhs` is a bank feed carrying 365 rows at
`day`, the scope is the whole of 2026 — one call, no relation:

```jsonc
batch({ "lhs": { … },                     // 12 rows,  native level: month
        "rhs": { … },                     // 365 rows, native level: day
        "scope":  [ { "dim": "txn_date", "dim_type": "ordinal", "op": "between",
                      "value": ["2026-01-01", "2026-12-31"] } ],
        "key_by": [ { "dim": "txn_date", "dim_type": "ordinal", "level": "month" } ] })
        //           ^ shorthand: both sides spell it the same, so it expands to
        //             { "lhs": "txn_date", "rhs": "txn_date" } on the frozen job

→ 12 groups
  { "key": "2026-01", "lhs": ["<1 coarse id>"], "rhs": ["<31 fine ids>"] },
  { "key": "2026-02", "lhs": ["<1 coarse id>"], "rhs": ["<28 fine ids>"] }, …
```

`level` is a **target applied to each side independently**, not an assertion that the sides agree.
Each row is coarsened from its own native level to the target and filed there: the fine rows fold
31-to-1, the coarse rows are identity. The rollup *is* the group, and it costs nothing — the matcher
sums each side either way. The count asymmetry, `1` against `31`, is normal and carries no meaning.
Written as a relation the same shape is `L[*] == R[n]`. Nothing above is specific to dates: the
identical call against `{ "dim": "store_id", "level": "region" }` folds 40 store rows into 6 region
groups by the same mechanism.

⚠️ `**R-88` · The target level may not be finer than the coarsest side.** `level: "day"` here is a
refusal, not a best effort: the coarse side has no honest `day` key, so the batcher names **month**
as the coarsest common level and stops rather than inventing 31 keys from one row. Equally,
`level: "all"` is legal but wasteful — it collapses the year to one group and one residual, when
`month` localises the same discrepancy to four weeks. **Group at the coarsest common level and no
coarser** — a floor, not a preference. Which level that is, code derives from the two native levels
and the dimension's published ladder; the orch may *ask* for a level in its dispatch guidance, and
if a side cannot honour it that is a reportable finding, not a negotiation. A `nominal` dimension
has no ladder, so its only common levels are `exact` and `all` and the rule is trivially satisfied.

⚠️ `**R-89` · Coarsening loses information, and the report must say so.**
`matcher_job_parameters.native_level` records the level each side reports at, per key dimension, and
`matcher_job_parameters.coarsened_to` what was actually used, so the report can say *"compared at
`txn_date/month`, because the sales summary reports at month; a within-month misposting would not be
visible"* rather than leaving a reader to infer why 365 rows produced 12 verdicts. The sentence
writes itself from the record because `dim` and the **resolved** `level` are both in it — that is
what the type tag is *for*, and `R-109` is why the level is resolved rather than named. An unstated level choice is the difference between a reconciliation and a false comfort —
it is the silent-coarsening failure, and the refusal above is what stops it happening by accident.

✅ `**R-90` · The resolution ceiling is the documents', and it is not a defect.** A fine row filed
under the adjacent coarse key nets to zero across the whole scope and shows as ±one amount on two
neighbouring keys — the residual points at a boundary, not a row. A misplacement *within* one key is
invisible at that level, because the coarse side holds no finer truth to contradict it. **Decided:
this is natural and needs no mitigation.** If a file is given at `month`, no `day` truth exists to
look into; a design that appeared to see through it would be inventing detail. The obligation is to
*state* the level compared at, not to beat it. Where a boundary is genuinely suspected, the answer
is a relation on the finer side (`L[n] == R[n+1]`, `positional_type: ["boundary_crossing"]`) —
never a finer `level`.

##### 8.2.2.3 · Callable from either side of the dispatch

The same function serves both positions, which is what keeps the odd cases open:

```
agent-recon calls batch()  ──▶ matcher_job ──▶ [edits the two groups that are wrong] ──▶ match()
agent-recon names the batch spec in the job  ──▶ recon-job runs batch() inline, feeds match()
```

Pass-through is one call and the model never types an id. When the shape is odd — a single entry
miskeyed into the wrong month — the model **edits the groups it got back**, which is local and
inspectable, rather than reaching for a new parameter. An edit rewrites `groups` **and appends to
`matcher_job_parameters.edits`**: a hand-moved id that leaves no trace would make the job
unreplayable. A
hand-written `matcher_job` with `mode: "explicit"` and no relation is always valid input.

##### 8.2.2.4 · Why groups still exist once relations do

A relation does not replace the group; it **generates** it. The two are source and object code, and
both are kept for the same reasons a compiler keeps both.


|              | relation                    | groups                                             |
| ------------ | --------------------------- | -------------------------------------------------- |
| form         | `L[n] == R.F[n] + R.C[n+1]` | 28 objects, ids enumerated, inside a `matcher_job` |
| who reads it | a person, and the next case | the matcher, and the gate                          |
| answers      | *what is the rule*          | *which rows did it actually resolve to*            |
| survives     | in an append-note, reusable | on the attempt, as the audit record                |


- **It is what makes the matcher dumb.** If the matcher took the relation it would have to order the
series and resolve `n` to an id — every piece of batcher logic, moved one layer down, into the
layer § 8.2.4 exists to keep empty.
- **It is what the gate re-executes.** Re-running a *relation* only proves the expander is
deterministic. Re-summing the *ids* proves the numbers. The second is the check worth having.
- **It is how you see a relation is wrong.** `L[n] == R[n+6]` looks right until you read the groups
and find it paired the second-to-last row with one that is outside the scope entirely. The
expansion is where a bad rule becomes visible.

#### 8.2.3 · Matcher job — the contract between layer 1 and layer 2

Nothing crosses the boundary except this: no handles to re-query, no callbacks, no reference to the
relation the matcher would have to interpret. **Once emitted it is frozen** — stored on the attempt,
re-executed by the gate (§ 13), and read six months later to see how a verdict was reached.

That immutability is the point of naming it. If the matcher could ask the batcher for more rows, or
re-expand a relation, the two layers would be one layer with a function call in the middle.

##### The schema, in full

```jsonc
{
  "matcher_job": {
    // ── identity ────────────────────────────────────────────────────────────
    "job_id":     "job-004",              // this dispatch
    "recon_id":   "recon-001",            // the durable claim being tested (§ 9.1)
    "attempt":    2,                      // monotonic per recon_id
    "issued_at":  "2026-02-28T11:04:02Z",
    "issued_by":  "agent-recon",          // ENUM: agent-recon | orch | batch_passthrough

    // ── the work ────────────────────────────────────────────────────────────
    "groups": [
      { "key": "2026-02-02",
        "lhs": ["c7c830a5"],
        "rhs": ["0236046f", "9ab41e02"] },
      { "key": "2026-02-03", "lhs": ["1f0c…"], "rhs": ["77b2…"] }
    ],

    // ── how the numbers are compared (the ONLY knob, § 8.2.4) ───────────────
    "tolerance": { "abs": 0.01 },         // KEYS: abs | pct | both; both ⇒ the looser wins

    // ── where value(id) comes from ──────────────────────────────────────────
    "value_source": {
      "table":   "transactions",
      "id_col":  "txn_id",
      "value_col": "amount",
      "unit":    "GBP",                   // one unit per job; mixed units are a refusal
      "sign":    "as_stored"              // ENUM: as_stored — the only legal value;
                                          //   "abs" is a refusal (§ 8.2.4, placement-as-sign)
    },

    // ── coverage denominator ────────────────────────────────────────────────
    "population": {
      "lhs": ["c7c830a5", "1f0c…", "…"],  // everything the lhs selection matched
      "rhs": ["0236046f", "…"]            // everything the rhs selection matched
    },
    "unplaced": {
      "lhs": [],
      "rhs": ["8f2a3c11"],                // matched the selection, landed in no group
      "reason": { "8f2a3c11": "no partner at [n+6] within scope" }
    },

    // ── matcher_job_parameters: how the groups came to exist (audit only; never executed) ─
    "matcher_job_parameters": {
      "mode":     "geometric",            // ENUM: dimensional | geometric | explicit
      "key_by":   [],                     // typed dim refs; non-empty iff mode = dimensional
                                          //   [{ dim: {lhs, rhs}, dim_type, level }]
                                          //   dim names are FREE TEXT, always per-side (R-112)
                                          //   dim_type ENUM: nominal | ordinal | cyclic
                                          //   level from that dimension's published ladder
      "relation": "L[n] == R.F[n] + R.C[n+1]",   // set iff mode = geometric
      "positional_type": ["sequence_lag"],       // ENUM[], one or more:
                                          //   sequence_lag     | boundary_crossing
                                          //   | component_split | coverage_span
                                          //   REQUIRED iff the relation uses [n±k]; else []
      "order_by": "txn_date asc, txn_id asc",    // what "the nth item" meant
      "lhs_sel":  { "measure": "clearing.card.amex",
                    "role": "SS",  "doc_id": "doc-11" },   // role ENUM: SS | SPA | CIH | CCR
      "rhs_sel":  { "measure": "bank.settlements.card.amex",
                    "role": "CCR", "doc_id": "doc-12" },
      "scope":    [ { "dim": "txn_date", "dim_type": "ordinal", "op": "between",
                      "value": ["2026-02-01", "2026-02-28"] } ],
                                          // op ENUM: eq | in | between; [] = whole selection
      "native_level": { "lhs": { "txn_date": "month" },
                        "rhs": { "trans_dt": "day"   } },
                                          // per side, per key dimension: the level each side
                                          //   reports at, before coarsening
      "coarsened_to": null,               // { dim: level } | null — null when nothing was
                                          //   forced; otherwise the level the coarser side
                                          //   compelled, rather than the one asked for (§ 8.2.2.2)
      "level_defs": { "txn_date": { "level": "month", "calendar": "gregorian" } },
                                          // R-109: the RESOLVED definition of every level used —
                                          //   week anchor, timezone, fiscal start. A name alone
                                          //   does not reproduce the buckets
      "normalised_by": { "txn_date": null },
                                          // R-110: canonical form applied per dim, by reference
                                          //   to the registry; null = values used as stored
      "key_space": { "possible": 3360, "occupied": 613, "single_sided": 201 },
                                          // R-111: groups exist for OCCUPIED tuples only; this
                                          //   records the sparsity instead of hiding it
      "edits": [
        { "key": "2026-02-11",
          "side": "rhs",                  // ENUM: lhs | rhs
          "op":   "move_in",              // ENUM: move_in | move_out
          "ids": ["3f2ab901"], "from_key": "2026-03-11",
          "by": "agent-recon", "why": "entry keyed into the wrong month" }
      ]
    },

    // ── traceability back to the documents ──────────────────────────────────
    "cell_refs": { "c7c830a5": "SS!R10", "0236046f": "CCR!E677" }
  }
}
```

##### Field by field


| Field                                    | Type      | Req | Written by  | Why it is here                                                                                                                            |
| ---------------------------------------- | --------- | --- | ----------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `job_id`                                 | string    | ✔   | dispatch    | joins the attempt, the gate record and the report                                                                                         |
| `recon_id`                               | string    | ✔   | dispatch    | the durable claim; a job without one is orphan evidence                                                                                   |
| `attempt`                                | int       | ✔   | code        | two attempts may group differently and both be right (§ 9.1)                                                                              |
| `issued_at` / `issued_by`                | ts / enum | ✔   | code        | distinguishes a `batch()` pass-through from hand-edited groups                                                                            |
| `groups[].key`                           | string    | ✔   | batcher     | **opaque to the matcher** — never parsed, never ordered                                                                                   |
| `groups[].lhs` / `.rhs`                  | string[]  | ✔   | batcher     | always a list, even of one — a scalar union would be a special case in the one function that must not have any                            |
| `tolerance`                              | object    | ✔   | agent-recon | the single *how numbers compare* parameter                                                                                                |
| `value_source`                           | object    | ✔   | code        | makes `value(id)` a lookup, not a decision                                                                                                |
| `population.lhs/.rhs`                    | string[]  | ✔   | batcher     | the coverage denominator; empty is legal, absent is not (`R-63`)                                                                          |
| `unplaced`                               | object    | ✔   | batcher     | rows the grouping *could not* place — the honest half of coverage                                                                         |
| `matcher_job_parameters`                 | object    | ✔   | batcher     | closes `R-69`: the rule that generated the groups, recorded on the attempt                                                                |
| `matcher_job_parameters.key_by`          | array     | ✔   | batcher     | the typed dim refs that formed the keys; per-side free-text `dim`, closed `dim_type` — the report's only source for *what was grouped on* |
| `matcher_job_parameters.level_defs`      | map       | ✔*  | batcher     | required for every level used; the resolved definition, so the buckets are reproducible (`R-109`)                                         |
| `matcher_job_parameters.normalised_by`   | map       | ✔   | batcher     | canonical form applied per dim, by registry reference; `null` per dim when values were used as stored (`R-110`)                           |
| `matcher_job_parameters.key_space`       | object    | ✔*  | batcher     | required when `key_by` names more than one dim; makes tuple sparsity visible without putting it in a denominator (`R-111`)                |
| `matcher_job_parameters.scope`           | array     | ✔   | batcher     | the typed constraints that bounded the job; `[]` records an unbounded selection rather than hiding it                                     |
| `matcher_job_parameters.native_level`    | map       | ✔   | batcher     | per side, per key dimension, the level it reports at; the two may differ and usually do                                                   |
| `matcher_job_parameters.positional_type` | enum[]    | ✔*  | batcher     | required whenever an offset appears; the rationale for it, from the closed set below (§ 8.2.2.1)                                          |
| `matcher_job_parameters.order_by`        | string    | ✔*  | batcher     | required for `mode: geometric` — `n` is meaningless without it                                                                            |
| `matcher_job_parameters.edits`           | array     | ✔   | agent-recon | every hand-move, with a reason; empty array when untouched                                                                                |
| `cell_refs`                              | map       | ○   | batcher     | id → source cell, for the report only                                                                                                     |


##### Enumerations — every closed vocabulary in the job

**A value outside its list is a refusal, not a passthrough.** These are closed sets, and they are
closed for the same reason the matcher takes no shape parameter (`R-70`): a free-text field here
becomes a taxonomy in six months. The rule for extending one is at the end of this section.


| Key                                          | Values                                                                       | Notes                                                                                                                              |
| -------------------------------------------- | ---------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `issued_by`                                  | `agent-recon` | `orch` | `batch_passthrough`                                 | who emitted the job; distinguishes a pass-through from hand-edited groups                                                          |
| `tolerance` *(keys)*                         | `abs` | `pct` | `both`                                                       | `both` ⇒ the looser of the two wins                                                                                                |
| `value_source.sign`                          | `as_stored`                                                                  | the only legal value — `abs` is a refusal (§ 8.2.4)                                                                                |
| `…parameters.mode`                           | `dimensional` | `geometric` | `explicit`                                     | `explicit` = hand-written groups, no relation                                                                                      |
| `…parameters.key_by[].dim_type`              | `nominal` | `ordinal` | `cyclic`                                             | what may be inferred from the values; the *only* thing the batcher knows about a dimension                                         |
| `…parameters.key_by[].dim`                   | **open — free text**, as `{lhs, rhs}`                                        | the dimension's own name on each side; never parsed, echoed into the report verbatim. Shorthand expands before freezing (`R-112`)  |
| `…parameters.key_by[].level`                 | **closed per dimension** — `exact` | `all` | a level the dimension publishes | non-empty `key_by` iff `mode: dimensional`; `key_by: []` = one group for the whole selection                                       |
| `…parameters.scope[].op`                     | `eq` | `in` | `between`                                                      | `between` needs a declared order (`R-113`) or a declared cycle, where it means the forward arc (`R-114`); a refusal on `nominal`   |
| `…parameters.positional_type`                | see the table below                                                          | one or more; required iff the relation uses `[n±k]`                                                                                |
| `…parameters.native_level.{lhs,rhs}`         | `{ dim: level }`                                                             | what each side reports at, per key dimension; no `all` — a row always sits at some level                                           |
| `…parameters.level_defs.{dim}`               | object — **open, per level**                                                 | the resolved definition; its keys are the level's own parameters (`anchor`, `tz`, `calendar`), not a vocabulary this document owns |
| `…parameters.coarsened_to`                   | `{ dim: level }` | `null`                                                    | `null` when nothing was forced; otherwise the level the coarser side compelled (§ 8.2.2.2)                                         |
| `…parameters.lhs_sel.role` / `.rhs_sel.role` | `SS` | `SPA` | `CIH` | `CCR`                                                 | the four document roles the CellStore is keyed by                                                                                  |
| `…parameters.edits[].side`                   | `lhs` | `rhs`                                                                | which side of the group was edited                                                                                                 |
| `…parameters.edits[].op`                     | `move_in` | `move_out`                                                       | a move is always recorded on both groups it touches                                                                                |


##### `positional_type` — the four rationales

Every offset in a relation exists for one of four reasons, and the tag says which. It is an
**array** because one relation can carry more than one — the SINOPAY rule below is both a lag and a
column split. It records *why*, never *what*: the offset itself is already in the relation, and the
groups are already expanded.


| Value               | The shape it names                                                                                                                                                                                                                              | Example relation                     |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------ |
| `sequence_lag`      | A settlement, clearing or processing lag — the partner row arrives k rows later in the series. § 9.4b.                                                                                                                                          | `L[n] == R[n+6]`                     |
| `boundary_crossing` | The pairing crosses a cut-off on the key dimension — the last row of one key landing under the next. The resolution issue of § 9.4c, and the named case value stepping used to serve: *"this group is one key, matched forward into the next."* | `L[n] == R[n+1]` at a key boundary   |
| `component_split`   | One side draws from several columns that do not share an offset. § 8.2.2.1.                                                                                                                                                                     | `L[n] == R.F[n] + R.C[n+1]`          |
| `coverage_span`     | One row on one side covers several on the other — a settlement covering three days, or a rollup written geometrically.                                                                                                                          | `L[n..n+2] == R[n]` · `L[*] == R[n]` |


Constructs with **no** offset need no tag and take `[]`: a plain `L[n] == R[n]`, and the endpoint
forms `R[first]` / `R[last]` used for roll-forward balances.

⚠️ `**R-107` · Extending a vocabulary is a design change, not a config change.** A new
`positional_type` is added only when a real case shows an offset whose reason none of the four
names — and it is added *here*, with its shape and an example, so the next reader learns the
vocabulary from one place. The failure mode this prevents is the tag drifting into free text, where
`"T+1 lag"`, `"lag"` and `"delayed"` are three spellings of one fact and no report can group by it.
The same applies to `role`, `dim_type`, `op` and a dimension's published `level` ladder — but **never to `dim` itself**, which is free text by design (`R-108`): the vocabulary is closed over *kinds*, open over *things*.

##### What the batcher refuses at spec time

Grouping errors, caught before a job is ever frozen. They are the batcher's because `key_by` lives
in `matcher_job_parameters`, which the matcher is defined not to read (§ 8.2.4) — a matcher that
policed these would have to breach the invariant that keeps `matcher_job_parameters` safe to grow.
The gate re-reads the frozen job and can re-assert them; the matcher cannot and should not.


| Condition                                                   | Why                                                                                                          |
| ----------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| a `key_by` dim resolves on one side only                    | `R-112` — a wholly unplaced side is a spec error, not a coverage finding                                     |
| the two sides of one `key_by` entry differ in `dim_type`    | no common ladder to meet on                                                                                  |
| the two sides' levels resolve to different definitions      | `R-109` — Monday-weeks against Sunday-weeks is a silent mis-join                                             |
| a level used with no resolvable definition                  | `R-109` — a name alone does not reproduce buckets                                                            |
| `op: between` on a `nominal` dim                            | `R-113` — lexicographic order is not an order                                                                |
| a `cyclic` dim as the sole `order_by` for `mode: geometric` | `R-114` — `R[first]` has no referent on a ring                                                               |
| `key_by` naming the same column as `value_source.value_col` | grouping by the number being compared; the pairing arrives pre-justified and the gate cannot see it (`R-86`) |
| a level finer than the coarsest side's native level         | `R-88`                                                                                                       |


##### What the matcher refuses on receipt

Structural refusals, all before any arithmetic — a bad job returns `INVALID_OUTCOME` rather than a
number:


| Condition                                                                    | Why                                                                        |
| ---------------------------------------------------------------------------- | -------------------------------------------------------------------------- |
| an id repeats within one side of one group                                   | double-counting; the diff would be silently wrong                          |
| an id appears in `groups` but not in `population`                            | the denominator does not describe the work                                 |
| a group has both sides empty                                                 | nothing to compare                                                         |
| `groups` is empty                                                            | an empty verdict is not a verdict                                          |
| mixed `unit` across the referenced rows                                      | adding GBP to EUR                                                          |
| `mode: geometric` with no `order_by`, or an offset with no `positional_type` | the expansion is not reproducible, or its rationale is undocumented        |
| any enum key carrying a value outside its list                               | a closed vocabulary that accepts one unknown value is not closed (`R-107`) |
| any field outside this schema                                                | the matcher takes no shape parameter (`R-70`)                              |


An id in **two different groups** is *not* a refusal — a row can legitimately participate in a
day comparison and a month one — but it is reported in `integrity.reused_ids` so the gate can see it.

##### What is deliberately absent


| Not here                                              | Because                                                                                          |
| ----------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| `relation` as something to execute                    | it is in `matcher_job_parameters`, for reading; the expansion already happened                   |
| any operator, sign or coefficient                     | placement is the sign (§ 8.2.4)                                                                  |
| `kind` / `strategy` / `align_on` / `grain` / `window` | the old selector vocabulary — all answered upstream by *which ids went into which group* (§ 9.1) |
| filters, date ranges, queries                         | the batcher resolved them; the matcher never selects                                             |
| `one_sided`                                           | an empty side is a residual, not a category (§ 8.2.4)                                            |


**The rule for growing it:** a field may be added when it records *how the groups were formed* — it
goes in `matcher_job_parameters`, and the matcher ignores it. A field that would change what the
matcher *does* is `R-70` (§ 8.2.4).

#### 8.2.4 · Matcher — compares the groups

Formerly `verify_tie`. **One operation, one parameter, and it stays that way.**

**Input is a `matcher_job` and nothing else** (§ 8.2.3). It reads `groups`, `tolerance`,
`value_source` and `population`; it ignores `matcher_job_parameters` entirely, which is the whole
reason `matcher_job_parameters` is safe to grow.

```jsonc
match(matcher_job)                        // no second argument, ever
→ {
  "job_id":     "job-004",
  "verdict":    "MATCHED",                // MATCHED | MATCHED_WITH_EXPLANATIONS | GENUINE_VARIANCE
                                          // | INVALID_OUTCOME | BUDGET_EXHAUSTED
  "reconciled": "26/28",                  // groups that agreed / groups compared — the
                                          //   denominator is OCCUPIED tuples, never the
                                          //   Cartesian key space (R-111)
  "groups":     [ { "key": "2026-02-02", "lhs_sum": 101.20, "rhs_sum": 101.20,
                    "diff": 0.0, "matched": true } ],
  "residuals":  [ { "key": "2026-02-05", "diff": -962.00 } ],     // SIGNED
  "coverage":   { "grouped": 224, "population": 267, "unaccounted": ["8f2a…"] },
  "integrity":  { "duplicate_ids": [], "reused_ids": [] },
  "cell_refs":  { "lhs": ["R10"], "rhs": ["E677"] },
  "gate":       { "exit": "accepted", "checks": [ … ] }
}
```

The body is four lines and will never be more:

```
for each group:  refuse if an id repeats within a side
                 lhs_sum = Σ value(id) for id in lhs
                 rhs_sum = Σ value(id) for id in rhs
                 matched = |lhs_sum − rhs_sum| ≤ tolerance
```

✅ `**R-91` · `key` is opaque.** A day, a month, a branch, an invoice, a batch — the matcher neither parses
nor orders it. Every axis question was answered upstream, which is why none of them appears here.

✅ `**R-92` · Subtraction needs no operator.** Any linear relation with ±1 coefficients rearranges so every
term is additive: `a − b = c` is `a = c + b`, and placement *is* the sign. Your sales identity
`gross − discounts + service + adj = net` becomes
`lhs = gross + service + adj` against `rhs = net + discounts` — 1281.70 both sides on 2026-02-04.
The only thing this cannot express is a **computed coefficient** (`fee = 0.02 × gross`), and in
these statements a fee is a stored row, not a rate to apply. If one ever is, the answer is a derived
transaction written by the pipeline — never a multiply inside the matcher.

✅ `**R-93` · `one_sided` does not exist here.** A group with an empty side has `rhs_sum = 0` and a diff equal
to the whole of `lhs`, and counts as a residual like anything else. It cannot vanish from a
denominator, because every group is in the denominator by construction. The counterpart rule is
`R-111`, one layer up: a tuple with rows on **neither** side never becomes a group at all, so the
denominator is what the data occupies. The two together are the whole of it — nothing that exists is
dropped, nothing that does not exist is counted.

✅ `**R-70` · Resolved — the extension rule.** Every future request will feel like it belongs in the
matcher, because that is where comparison happens. It does not. Before adding anything, ask whether
it changes *which rows are compared* or *how the numbers are compared*; only the second is the
matcher's, and there is very little of it. The moment this takes a second shape parameter it is a
taxonomy again.

Nothing here was ever undecided — the rule is `R-84` seen from below, and it is enforced in code
rather than remembered: the matcher takes a `matcher_job` and no second argument (§ 8.2.4), any field
outside that schema is `INVALID_OUTCOME`, and every vocabulary in the job is closed (`R-107`). What
remains is not an open question but a standing discipline, applied at each change.

#### 8.2.5 · Gate — judges the result

Unchanged. The numeric gate is the `recon-job-gate` of § 13: schema check, then re-execution —
re-sum *those exact primary keys* and diff against the claim. A list of ids is replayable in a way a
selector never was.

What agent-recon then reports upward, and how a parked or failed task is distinguished from an empty
one, is § 9.6.

---

### 8.3 · batcherMatcherValue

> Not yet specified.

---

## 9 · Agent-Recon

> Absorbs former §§ 9–12 (Recon Context / Action / Gate / Submit), which were one layer described
> in four places. § 13–§ 16 keep their numbers so existing cross-references still resolve.

The layer between routing and arithmetic. It receives a **gap** and returns **evidence**. Its whole
job is to decide *what should be compared with what*, and *which rows carry it* — then to hand
that decision to a function that cannot argue with it.

---

### 9.1 · Vocabulary — three things, one word

"Check" has been doing three jobs. They sit at different levels and have different lifetimes, so
each gets its own name and none of them is called a check.


| Term           | Is                                                        | Lives in                                                              | Lifetime            |
| -------------- | --------------------------------------------------------- | --------------------------------------------------------------------- | ------------------- |
| **recon**      | the claim that two sets of records must agree, and why    | `recon_data` (definition) · `recon_plan` (the decision and its phase) | permanent, per case |
| **group**      | one comparison unit inside a dispatch — `{key, lhs, rhs}` | the `recon-job` request; recorded on the attempt                      | one attempt         |
| **gate check** | an assertion *code* makes about whether the work was done | `gate.checks[]`                                                       | one submission      |


A fourth term, the **recon job**, is the unit of work that carries the other three: one execution of
the § 8.2 pipeline against one recon, producing many groups and gated by several gate checks. It is
defined in full in § 9.2, once the pipeline it runs has been described.

#### What a recon is

**A recon is a claim that two sets of records must agree, named symbolically.** Not a query, not a
procedure, and not a pair of cell ranges: *"Amex takings as reported by the sales summary must
equal Amex settlements as reported by the acquirer statement, for February."* Two **measures**, two
**document roles**, one **scope** (§ 8.2.2 — February here, but a store or a contract just as
legitimately).

That is the whole test of whether something deserves to be a recon. Reconciliation is the claim
that **the records we hold must match the real world**; a recon is one instance of it. Takings
recorded in a sales summary must appear in the bank or the cash book. Cash counted must equal cash
banked plus cash held. What deserves a recon is decided by what the documents are and what they
claim — never by a catalogue of permitted relationships, and there is deliberately not going to be
one.

A recon is **durable and user-approved**. It outlives the task that created it, accumulates
attempts, and carries a phase (`recon_phase`):

```
proposed ──▶ confirmed ──▶ tied
    │            │      └─▶ tied_with_open_exception
    │            └────────▶ open_exception
    └─▶ waived │ missing_document
```

`proposed` and `confirmed` are decisions and may be set by agent-recon. **Every phase that reports
an outcome is written by code from the verdicts** — the layer that wants the recon cannot also
grade it.

#### What a group is

**A group is one comparison the job actually performs**, and there are many per dispatch. A recon
over February is one recon and roughly 28 groups.

```jsonc
{ "key": "2026-02-02", "lhs": ["c7c830a5"], "rhs": ["0236046f"] }
```

**The recon says what must agree; the groups say how it was tested.** That split is the load-bearing
one in this design. The same recon can be tested with different groupings — by day or by month, with
a settlement pulled forward or not — and every question the old selector vocabulary tried to answer
(`align_on`, `grain`, `window`, `combine`) is answered by *which ids went into which group*.

Because the grouping is a choice rather than a property of the recon, **it is recorded on the
attempt, not on the definition.** Two attempts of one recon may group differently and both be
right; what the report must never do is state a verdict without stating how it was reached
(§ 9.4c).

#### What a gate check is

**A gate check is an assertion about the work, not about the books.** *"recon-001 returned a valid
Outcome"* — pass. It never says whether numbers agreed; that is a verdict, and it belongs to the
recon. One submission carries several, and they are the orch's evidence that the task did what it
was dispatched to do (§ 9.6).

---

### 9.2 · What a recon job is

§ 9.1 named three things and none of them moves. A **recon job** is the fourth term, and it is the
one that does: **a recon job is one execution of the § 8.2 pipeline against one recon.** It is what
an *attempt* is, seen as a unit of work rather than as a row in a history.


|             | recon                                         | recon job                                                    |
| ----------- | --------------------------------------------- | ------------------------------------------------------------ |
| is          | the claim that two sets of records must agree | one test of that claim                                       |
| lifetime    | permanent, per case                           | one attempt                                                  |
| lives in    | `recon_data` · `recon_plan`                   | the job record — `job_id`, carrying `recon_id` and `attempt` |
| authored by | the user, on a proposal                       | agent-recon, when it chooses a grouping                      |
| answers     | *what must agree*                             | *whether it did, and how that was tested*                    |
| plural      | one per claim                                 | many per claim; a recon with three attempts has three jobs   |


##### What one is made of

Four parts, produced in order and stored together on the attempt. The job **is** the four together —
an outcome without the `matcher_job` that produced it is a number nobody can replay, and a
`matcher_job` without an outcome is a plan, not a job.


| Part                                                                                           | Produced by      | Defined in     |
| ---------------------------------------------------------------------------------------------- | ---------------- | -------------- |
| the **spec** — a batch spec, or a hand-edited `matcher_job`, handed to one `batcherMatcherJob` | agent-recon      | § 8.2.1        |
| the `**matcher_job`** — frozen at issue, never re-derived                                      | batcher          | § 8.2.3        |
| the **outcome** — verdict, per-group sums, signed residuals, coverage, integrity               | matcher          | § 8.2.4        |
| the **gate record** — schema check, then re-execution of those ids                             | `recon-job-gate` | § 8.2.5 · § 13 |


The job's identity fields are the first three lines of the `matcher_job`: `job_id` is this dispatch,
`recon_id` is the durable claim it tests, and `attempt` is monotonic per `recon_id`. A job without a
`recon_id` is orphan evidence and is refused — every number this system produces has to be traceable
to a claim somebody approved.

##### Its lifecycle

```
agent-recon chooses a grouping        (THINK — the only model call, § 9.3)
        │
        ▼
batcherMatcherJob issued              job_id minted · matcher_job FROZEN
        │
        ▼
matcher runs                          pure function · no model · N jobs may be in flight
        │
        ▼
gate re-executes                      re-sum those exact ids, diff against the claim
        │
        ▼
written to the attempt                the phase advances; OBSERVE re-assembles (§ 9.3)
```

**A recon job is a dispatch, not a conversation.** Once issued it takes no further input: it cannot
ask the batcher for more rows, cannot widen its scope, and cannot be nudged toward a better answer.
If the grouping was wrong, the answer is a **second job** — a new attempt, with its own frozen
`matcher_job` — and both attempts stay on the record. Two attempts of one recon may group
differently and both be right (§ 9.1); what the report must never do is state a verdict without
stating how it was reached.

**Its verdict is not agent-recon's.** The model chose the input and reads the output; the verdict
(`MATCHED` · `MATCHED_WITH_EXPLANATIONS` · `GENUINE_VARIANCE` · `INVALID_OUTCOME` ·
`BUDGET_EXHAUSTED`) is computed by code and blessed by the gate. This is `R-42` in its narrowest
form: the layer that wants the recon cannot also grade it.

##### What a recon job is not


| Not                 | Because                                                                                    |
| ------------------- | ------------------------------------------------------------------------------------------ |
| a recon             | the recon is the claim and survives the case; the job is one attempt at it                 |
| a group             | one job carries many groups — a February recon is one job and roughly 28 groups (§ 9.1)    |
| a task              | one task from the orch may dispatch several jobs, across several recons (§ 10.1)           |
| a model call        | the job is a pure function; the model is upstream of it and downstream of it, never inside |
| a unit of judgement | it produces a verdict about numbers, never a `gate.passed` about the work (§ 9.6)          |


##### The two dispatch forms


| Tool              | The groups come from                                                                                    |
| ----------------- | ------------------------------------------------------------------------------------------------------- |
| `recon_job`       | a batch spec, or a hand-edited `matcher_job` — the two input forms `batcherMatcherJob` accepts, § 8.2.1 |
| `recon_job_cross` | other recons' **signed** residuals; the members must already hold results (§ 9.4a)                      |


Both are the same execution. `recon_job_cross` is not a different kind of job — it is a normal one
whose groups happen to be built from rows earlier jobs left unexplained, and the only thing it adds
is an ordering obligation: members first, then the job that nets them.

---

### 9.3 · The loop

```mermaid
flowchart TD
    IN([task from orch: a GAP, plus recon_ids that may be empty])
    IN --> OB

    OB["<b>1 · OBSERVE</b> — code, off-budget, every pass<br/>gap · recon directory with signed residuals · measure inventory<br/>document roles · approval state · <b>every append-note on the case</b>"]
    OB --> TH{"<b>2 · THINK</b> — the only model call<br/>what does this gap still need?"}

    TH -->|"no recon covers the gap"| C["propose_recon — measures + roles"]
    TH -->|"recons exist, unapproved"| ASK["propose_recon_plan → park"]
    TH -->|"a recon has no verdict"| G["<b>group transaction ids</b><br/>query_transactions · get_fidelity_snapshot"]
    TH -->|"every recon has a verdict"| STOP([stop calling tools])

    C --> W
    G -->|"N in parallel"| RJ["<b>recon-job</b> × N<br/>pure function · no model"]
    RJ --> W["<b>3 · WRITE</b> — code<br/>append result · advance plan phase"]
    W --> OB

    ASK --> PARK([task ENDS · orch mints the card · a later turn resumes it])
    PARK -.->|"their answer arrives in OBSERVE"| OB

    STOP --> GATE["<b>4 · GATE</b> — agent-recon-gate, code only"]
    GATE --> SUB["<b>5 · SUBMIT</b> — promote notes,<br/>write recon_agent_submitTo_orch"]
    SUB --> OUT([the write wakes the orch])

    style OB fill:#E5EBF4,stroke:#27508C,stroke-width:2px,color:#161C26
    style TH fill:#FFFFFF,stroke:#27508C,stroke-width:2px,color:#161C26
    style G fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style C fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style W fill:#E5EBF4,stroke:#27508C,color:#161C26
    style RJ fill:#E4EFE8,stroke:#1E6E4B,stroke-width:2px,color:#161C26
    style GATE fill:#E4EFE8,stroke:#1E6E4B,color:#161C26
    style SUB fill:#E4EFE8,stroke:#1E6E4B,color:#161C26
    style ASK fill:#F6E7DF,stroke:#A8492A,color:#161C26
    style PARK fill:#F6E7DF,stroke:#A8492A,color:#161C26
    style IN fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style STOP fill:#FFFFFF,stroke:#5A6675,color:#161C26
    style OUT fill:#FFFFFF,stroke:#5A6675,color:#161C26
```



✅ `**R-94` · OBSERVE is inside the loop.** It is code-assembled, costs no tool call and no read budget, and
is re-assembled after every write. Seeing the state of the case must never compete with acting on
it, and must never depend on the model remembering to look.

✅ `**R-95` · THINK is the only model call**, and only one branch of it leaves the loop with a question. The
model never declares completion — it stops calling tools, and code decides whether the stop was
earned (§ 9.6).

---

### 9.4 · Recon problems, and how this design addresses them

The three shapes every real case is made of. **None of them needs a parameter** — each is a
statement about which ids go in which group, so each is resolved in § 8.2.2. What is left here is
only what the batcher's mechanics do not say: how agent-recon *arrives* at the right grouping.

#### (a) Cross-ties — a comparison whose inputs are other comparisons

Two rails settle as one deposit; a residual on one family is explained by an equal and opposite
residual on another. Neither is knowable before the members have results.

**How it is handled.** Agent-recon reads the recon directory in OBSERVE — every recon on the case
with its **signed residuals by day** — and forms the next grouping from it. The cross-tie is not a
different *kind* of recon: it is a normal `recon-job` whose groups happen to be built from rows
that earlier jobs left unexplained.

**Why the sign is load-bearing.** `+500` on one family against `−500` on another, same day, nets to
zero: one entry booked in the wrong place, nothing missing. `+500` against `+500` sums to 1,000
genuinely unaccounted for. Same magnitudes, opposite conclusions — which is why residuals travel
signed and are never reported as magnitudes.

**Ordering is agent-recon's**, and it is the one sequencing decision this layer owns: members
first, then the comparison that nets them. A job dispatched before its inputs exist has nothing to
group.

#### (b) Timing — a transaction recorded late or early

Settlement lands six rows later. A tender registers four rows after the sale. A cut-off puts the
last takings of one key under the next one.

**How it is handled.** The sale and its settlement go in the same group — a relation when it is a
rule, an edit when it is a one-off (§ 8.2.2.1). No window, no offset, no lag type: an irregular lag, a
per-column lag and a weekend-shifted lag are the same construction.

**How agent-recon finds the offset.** After a job returns, `residuals[]` carries `{key, diff}` — so
an amount appearing on one key and its negative on another is visible *without any further fetch*.
Where the residual list is not enough, `get_fidelity_snapshot` shows the sheet itself, and the
answer is often structural rather than temporal: a statement carrying both a **transaction date**
and a **settlement date** is not a lag to be tolerated, it is a second dimension to put in `key_by`.

🚩 `**R-64`** — a confirmed timing rule is case knowledge, not a run detail. It belongs in an
append-note against the file **as a relation**, so the next case starts from `L[n] == R[n+6]`
rather than rediscovering it. This is the only route by which *"this acquirer settles on six days"*
survives a session, since OBSERVE is pushed and there is no later fetch.

#### (c) Resolution — a coarse side against a fine one

Fully answered by `key_by` in § 8.2.2.2: the mechanics, the coarsest-common-level floor, the
refusal to file a side finer than it reports, and the obligation to state the level compared at.

The only point that belongs to this layer rather than to the batcher: **resolution is not a property
of the recon.** It is the level agent-recon chose for one attempt, on one dimension, it is recorded
on that attempt (§ 9.1), and a later attempt of the same recon may legitimately choose a different
level — or a different dimension entirely.

---

### 9.5 · Tools

Ten reads, eight writes. Read tools fetch what OBSERVE deliberately caps; write tools change the
case or spend a worker.


| Read                      | Returns                                                                                                                                |
| ------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| `get_recon`               | One recon in full: definition plus latest result; `include_history` for every attempt                                                  |
| `query_recons`            | Every recon with its latest verdict and **signed** residuals                                                                           |
| `get_recon_data_report`   | One row per recon folded with its latest attempt                                                                                       |
| `get_recon_plan`          | The coverage plan — one entry per recon, with the phase it has reached                                                                 |
| `get_working_notes`       | Case knowledge — hypotheses and findings promoted by earlier runs                                                                      |
| `get_append_note_accrued` | Every note appended to anything on this case                                                                                           |
| `get_file_profile`        | A file's per-sheet header row, date axis, money columns, anomaly notes                                                                 |
| `get_fidelity_snapshot`   | ~20 rows of a sheet, from the **data region**, header row always included, `from_row` to page                                          |
| `batch`                   | Form the groups without comparing them — returns a `**matcher_job`** (§ 8.2.3) for preview and edit. Reads no verdict, so it is a read |
| `query_transactions`      | The rows themselves — id, value, dims, measure, source cell — filterable by measure, file, and any `scope` constraint (§ 8.2.2)        |



| Write                      | Effect                                                                                                                                                              |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `propose_recon`            | Create a recon on this case, naming **measures and document roles** — never a column, row or cell                                                                   |
| `propose_recon_plan`       | Put the intended recons to the user and stop; nothing dispatches until answered                                                                                     |
| `amend_plan`               | Record a planning decision — confirm, waive, mark a document missing, attach rationale                                                                              |
| `ensure_measures_assigned` | Label this case's transactions with canonical measures. Idempotent, own budget, returns a status                                                                    |
| `ensure_file_profiled`     | Re-profile a stale file. Idempotent, own budget, returns a status                                                                                                   |
| `append_note`              | Record a finding against a file, column, recon or transaction so it survives the run                                                                                |
| `recon_job`                | Dispatch one comparison — batcher, matcher, gate (§ 8.2; the unit itself is § 9.2). Takes a batch spec *or* a hand-edited `matcher_job`. N may be in flight at once |
| `recon_job_cross`          | The same, where the groups were built from other recons' residuals                                                                                                  |


✅ `**R-42` restated.** Agent-recon sees values — grouping a sale with its settlement requires
knowing they are the same amount. The invariant was never *"it does not see a number"*; it is
**"it does not produce the verdict."** Only `recon-job` computes, only the gate blesses, and no
tool here returns a match.

✅ `**R-96` · `get_fidelity_snapshot` is bounded on both axes** — rows and columns — and reports *that* a
cell carries a formula and its number format rather than the formula text. It exists so the model
can understand a file's shape, not to become a second cell reader.

✅ **The read budget** (`R-44`) partitions the tool-call budget rather than adding a pool: a task
must not be able to spend its whole allowance orienting. OBSERVE is outside both, by design.

---

### 9.6 · Gate, and what reaches the orch

Two questions, both code, no model:

1. **Completeness** — does every recon this task was asked about now hold a verdict? *Not* whether
  the numbers agreed. `GENUINE_VARIANCE` is a complete answer.
2. **Scope** — was every dispatch inside what the user approved?

✅ `**R-97` · The gate must pass on a recon reported open, with its reason.** If it did not, the gate would
itself be the thing demanding another attempt — the layer would be marked down for reporting the
truth, and grinding would become the correct strategy. This single line is what makes "it does not
reconcile" a valid answer everywhere else in the design.

**Three exits, and the middle one is not a failure:**


| Exit         | Condition                                           | `gate.passed`             |
| ------------ | --------------------------------------------------- | ------------------------- |
| **returned** | every requested recon has a verdict                 | `true`                    |
| **blocked**  | a plan is with the user; nothing was dispatched     | `true`, plus `blocked_on` |
| **failed**   | a recon was requested and produced no valid Outcome | `false`, with `errors`    |


✅ `**R-98` · `blocked` is neither pass nor fail, and is reported as pass with a reference.** Agent-recon
proposed its plan and stopped, which is the only thing it was permitted to do. Calling that a
failure sends the orch off to re-plan work that is merely waiting on a human — and the orch must
read `blocked_on` to distinguish a parked task from an empty one.

**SUBMIT** writes `recon_agent_submitTo_orch` (§ 10.3 for the schema) and that write is the upward
trigger — no second signal. Before it, promotion is mandatory: a task cannot return without deciding
which of its reasoning was case knowledge (`case_state_working_notes`) and which was run narrative
(discarded). **No prose crosses**; the orch is a PULL consumer and resolves `produced[]` itself.

---

## 10 · Orch ⇄ Agent-Recon — every contact point

Four contact points, two of which route through the user. Each is listed as the **exact** payload
each side reads or writes, so the two ends can be checked against each other and against the code.

Ids used below: `task_ref`, `recon_ref`, `gap_ref`, `question_ref` are the domains in
`database.md`; `ref_type` is the closed enum on `j_reference_list`.

---

### 10.1 · Dispatch — orch assigns a scoped task

**Orch output** — `assign_task` tool call:

```jsonc
{
  "gap_id":    "gap-01",          // required · gap_ref, must exist in orch_plan
  "recon_ids": ["recon-001"],     // OPTIONAL, may be [] or omitted.
                                  // Empty means "I know of no recon that serves this gap" —
                                  // the normal state before anything is planned, not an error.
  "dispatch":  "Four documents uploaded; nothing planned yet. Establish the card takings."
                                  // required · the orch's reasoning, not a copy of a record
}
```

Writes a `tasks[]` entry into `orch_state` (`orch-memory.md` A1):

```jsonc
{
  "id":          "task-001",
  "gap_id":      "gap-01",
  "round":       1,
  "entity":      "agent-recon-001",
  "recon_ids":   [ { "ref_type": "recon", "ref_id": "recon-001" } ],   // References, R-43
  "dispatch":    "…",
  "status":      "queued",        // queued | dispatched | returned | failed
  "gate_errors": []
}
```

**Agent-recon input** — OBSERVE assembles this from the task; it is not a copy the orch made:

```jsonc
{
  "task_id":   "task-001",
  "gap_id":    "gap-01",
  "orch_guidance": "…",                       // verbatim from dispatch
  "requested_recons": ["recon-001"],          // resolved from recon_ids
  "case_period": { "start": "2026-02-01", "end": "2026-02-28" },
  "recons": [                                 // one per requested id, resolved NOW
    { "recon_id": "recon-001", "about": "…", "recon_type": "primary-recon",
      "side_a": {...}, "side_b": {...},
      "plan_phase": "confirmed", "attempts": 0,
      "latest_verdict": null, "residuals": [] } ],
  "case_state": {
    "recons_on_case": 3,
    "directory": [                            // EVERY recon, not just the requested ones
      { "id": "recon-002", "about": "…", "phase": "tied", "attempts": 1,
        "latest_verdict": "GENUINE_VARIANCE",
        "residuals": [ { "day": "2026-02-05", "diff": -962.00 } ],   // SIGNED
        "in_this_task": false } ] },
  "planning": {                               // present when the case needs checks composed
    "measures_assigned": 2298, "transactions": 4203,
    "roles": { "SS": "…xlsx", "SPA": "…xlsx", "CIH": "…xlsx", "CCR": "…xlsx" },
    "sheets_by_file": { "…xlsx": ["Sheet1"] },
    "measure_inventory": [
      { "source_file_name": "…xlsx", "measure": "clearing.card.amex",
        "description": "Amex card tender awaiting settlement",       // R-65
        "dim_coverage": { "period_min": "2026-02-01", "period_max": "2026-02-28",
                          "grains": ["day"], "n_instances": 28 },
        "coverage_pct": 67 } ] },             // R-65
  "approval": { "state": "none",              // none | awaiting | approved | amended
                "question_id": null, "their_answer": null, "scope": null },
  "append_notes": [ ... ]                     // MANDATORY, always present, [] when empty
}
```

✅ `**R-43` — the task carries ids, not copies.** A re-dispatched task reads whatever the row says
now, so there is one home for a definition and no stale duplicate.

✅ `**R-65` — three fields OBSERVE must carry that it currently does not**: the measure
`description` (without it the *"awaiting settlement"* signal that predicts a lag never arrives),
per-file `coverage_pct` (an author told a file is 19% described plans differently from one shown a
confident list), and `case_period` (nothing else bounds a selector).

---

### 10.2 · Approval — agent-recon parks, the orch asks

Agent-recon never speaks to the user. It proposes and stops; the orch mints the card.

**Agent-recon output** — `propose_recon_plan`, and the task ends:

```jsonc
{
  "summary": "Establish that Amex takings agree across the sales summary, the payment analysis
              and the acquirer statement for February.",
  "steps": [ { "recon_id": "recon-001",       // must already exist — inventing an id is refused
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
  "kind":       "plan_approval",              // fact | decision | plan_approval
  "status":     "open",                       // open | answered | withdrawn
  "question":   "…the summary, in the orch's words",
  "proposal":   { "summary": "…",             // REQUIRED on plan_approval, null on every other kind
                  "steps": [ { "recon_id": "recon-001", "about": "…", "why": "…" } ] },
  "blocks":     [ { "ref_type": "recon", "ref_id": "recon-001" } ],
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

**Agent-recon input on resume** — the answer arrives in OBSERVE's `approval` block (§ 10.1), never
as a tool result the model has to go and ask for.

✅ `**R-99` · An approval covers the plan it was given.** Plan identity is the ordered `recon_id` sequence
and nothing else — `summary` and `why` are words *about* the plan, and sending a reworded rationale
back for a second signature would teach the model to say less rather than plan better.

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
  "by_entity":  "agent-recon",
  "produced":   [ { "ref_type": "recon", "ref_id": "recon-001" } ],   // j_reference_list
  "gate": {
    "passed": true,                            // required
    "blocked_on": { "ref_type": "question", "ref_id": "q-01" },       // present only when parked
    "checks": [                                // required
      { "check":  "recon-001 returned a valid Outcome",
        "result": "pass",                      // pass | fail | skipped | not_applicable | blocked
        "note":   "MATCHED · recon-job gate: accepted",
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
            "checks": [ { "check":  "recon-003 returned a valid Outcome",
                          "result": "fail",
                          "errors": ["recon-003: budget exhausted twice"] } ] } }
```

**Orch input** — `task.status = "failed"`, and `checks[].errors` are copied onto
`task.gate_errors[]`, which is what the orch-gate reads. A gap may not be resolved while a task
serving it has failed and no later task has superseded it (§ 6.1) — that is the composition the
three-gate chain depends on.

✅ **Fail up, do not retry locally** (`R-45`). The orch needs to know *why* before it re-plans, so
the reason travels with the task rather than being absorbed one level down.

---

## 13 · Gates — three levels, all programmatic ✅


| Level           | Gate                                                                 | Decided by | Basis               |
| --------------- | -------------------------------------------------------------------- | ---------- | ------------------- |
| **recon-job**   | `**recon-job-gate`** — do the numbers reconcile?                     | code       | a real oracle       |
| **agent-recon** | `**agent-recon-gate`** — did every requested recon return a verdict? | code       | mechanical          |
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
| `recon-job-gate`   | one measurement | `recon_data.results[].gate` (`database.md` B2)                      |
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
| **agent-recon** | which ties to test, order, how to read a residual                      | whether a tie matched                              |
| **subA**        | *nothing* — pure function                                              | —                                                  |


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
| `R-63` | § 8.2.3      | Same question at the job boundary: what `population` defaults to                                                                  |
| `R-64` | § 9.4b       | A confirmed timing rule is case knowledge — it belongs in an append-note                                                          |
| `R-65` | § 10.1       | OBSERVE must carry measure `description`, per-file `coverage_pct`, `case_period`                                                  |
| `R-66` | § 10.2       | The answer records its own verdict; approval must not be inferred                                                                 |
| `R-67` | § 10.3       | `gate.blocked_on` must be consumed — a parked task is not an empty one                                                            |
| `R-68` | § 8.2.2      | Groups by value or by query-result handle — decide at the first case that needs it                                                |
| —      | appendix § 6 | Three defects, all independent of the migration: the `one_sided` denominator, the null case period, the closed measure vocabulary |


`R-70` is **closed** — the rule is decided and enforced structurally (§ 8.2.4); what is left is
discipline at each change, not a decision.

`R-69` is **closed** — `matcher_job.matcher_job_parameters` (§ 8.2.3) carries the relation, the
ordering and every hand-edit onto the attempt.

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
| `R-42`  | appendix § 5   | restated, not weakened                                                                        |
| `R-43`  | § 10.1         | the task carries ids, not copies                                                              |
| `R-48`  | § 2.1          | a change feed, on a relational database                                                       |
| `R-56`  | § 13.2         | a gate result lives on the record of the thing it judged. No separate artifact                |
| `R-61`  | appendix § 3   | re-execution gets stronger                                                                    |
| `R-65`  | § 10.1         | three fields OBSERVE must carry that it currently does not                                    |
| `R-70`  | § 8.2.4        | The extension rule — which rows vs how numbers; the matcher takes no shape parameter          |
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
| `R-84`  | § 8.1          | Every question about shape lands on layer 1                                                   |
| `R-85`  | § 8.2.2.1      | Offsets are positional only; `positional_type` records why, replacing calendar stepping       |
| `R-86`  | § 8.2.2.1      | The batcher never reads a value to decide placement                                           |
| `R-87`  | § 8.2.2.1      | A relation is a rule; an edit is a fact                                                       |
| `R-88`  | § 8.2.2.2      | The target may not be finer than the coarsest side                                            |
| `R-89`  | § 8.2.2.2      | Coarsening loses information, and the report must say so                                      |
| `R-90`  | § 8.2.2.2      | The resolution ceiling is the documents', and it is not a defect                              |
| `R-91`  | § 8.2.4        | `key` is opaque                                                                               |
| `R-92`  | § 8.2.4        | Subtraction needs no operator                                                                 |
| `R-93`  | § 8.2.4        | `one_sided` does not exist here                                                               |
| `R-94`  | § 9.3          | OBSERVE is inside the loop                                                                    |
| `R-95`  | § 9.3          | THINK is the only model call                                                                  |
| `R-96`  | § 9.5          | `get_fidelity_snapshot` is bounded on both axes                                               |
| `R-97`  | § 9.6          | The gate must pass on a recon reported open, with its reason                                  |
| `R-98`  | § 9.6          | `blocked` is neither pass nor fail, and is reported as pass with a reference                  |
| `R-99`  | § 10.2         | An approval covers the plan it was given                                                      |
| `R-100` | § 10.3         | No prose column, and no `_assembler_details` counterpart                                      |
| `R-101` | § 13.2         | The fix is to delete the default, not to add a module                                         |
| `R-102` | appendix § 2   | Decision: delete the tie catalogue from the app entirely                                      |
| `R-103` | appendix § 2.1 | Answered: the coordinates move onto the recon rows                                            |
| `R-104` | appendix § 3   | Answered: the plan lands as a question card, via the orch                                     |
| `R-105` | appendix § 3   | Answered: an amendment is a new proposal, and approval is a round the model closes            |
| `R-106` | appendix § 7   | OBSERVE carries every append-note on the case, mandatory                                      |
| `R-107` | § 8.2.3        | Extending a vocabulary is a design change, not a config change                                |
| `R-108` | § 8.2.2        | Name the kind, never the thing — closed `dim_type`, open `dim`                                |
| `R-109` | § 8.2.2        | A level name is not a definition — `level_defs` records the resolved form                     |
| `R-110` | § 8.2.2        | Identity belongs to the registry, and it is recorded                                          |
| `R-111` | § 8.2.2        | The denominator is what exists, not what could                                                |
| `R-112` | § 8.2.2        | A key dimension resolves on both sides, or the job is refused                                 |
| `R-113` | § 8.2.2        | Order is declared, never inferred                                                             |
| `R-114` | § 8.2.2        | A cycle is not an order, and it is not a refusal either                                       |
| `R-115` | § 8.2.2        | A null is not a key                                                                           |
| `R-116` | § 8.2.2        | Add a key dimension to localise, not to describe                                              |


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