# Recon Task Pipeline

*reAct.md · §2.3 · §12.1 · appendix §3*

One reconciliation request, from the user's turn to the reply — the four layers it crosses, the two loops inside it, and what a user approval can honestly mean when the plan is necessarily incomplete when they sign it.

> **Your question:** does agent-recon ask the user, or does the orch?

The orch. Always. reAct.md §12.1 states it without qualification: "agent-recon never speaks to the user. Only the orch's CLOSE-OUT does." The appendix is just as explicit about the plan card specifically — it lands "as a question card, via the orch. Not a side channel."

Your instinct is right and it is already the written design. The code does the opposite: `propose_recon_plan` writes the questions row itself, and the string `proposal` does not appear anywhere in the orch/ package. The orch has never heard of a plan proposal.

---

## 01. The pipeline

One rule explains the whole shape: downstream carries an id, upstream writes a record, and in both directions the write is the trigger. Nothing sends a notification alongside a write, so there is no second step that can fail on its own.

```mermaid
sequenceDiagram
    actor User
    participant orch
    participant agent-recon
    participant subA
    participant DB as Database

    User->>orch: turn-042 "do recon"
    activate orch
    orch->>agent-recon: assign_task(gap-01, recon_ids: [])
    deactivate orch
    activate agent-recon
    agent-recon->>agent-recon: ensure_measures_assigned
    agent-recon->>agent-recon: propose_recon × N (measures + roles, never cells)
    agent-recon->>DB: propose_recon_plan — ordered recon_ids, then STOP
    agent-recon->>orch: submitTo_orch { gate.passed, blocked_on: proposal }
    deactivate agent-recon

    activate orch
    orch->>orch: ask_user — mints the question card
    orch->>User: orch_submitTo_user + assistant turn
    deactivate orch
    Note over User: the card renders

    User->>orch: "Approved" (answers_question: q-01)<br/>or "use SS not SPA, drop the voucher line"
    activate orch
    Note over orch: wake — SAME thread, plan and evidence intact
    orch->>agent-recon: assign_task — re-dispatch
    deactivate orch

    activate agent-recon
    loop until agent-recon stops calling dispatch tools
        agent-recon->>subA: ACT — subA_recon / subA_crosstie (recon-NNN, guidance)
        activate subA
        subA-->>agent-recon: Outcome — a function return
        deactivate subA
        agent-recon->>DB: append recon_data_results · advance recon_plan phase
        agent-recon->>agent-recon: OBSERVE — refreshed directory: which recons now<br/>have results, whose residuals coincide on which days
        opt the refreshed view shows a check that does not exist yet
            agent-recon->>DB: propose_recon — written as `proposed`,<br/>permitted INSIDE the approved scope
        end
    end
    agent-recon->>agent-recon: promote working notes → case knowledge
    agent-recon->>orch: submitTo_orch { gate, produced[] }
    deactivate agent-recon

    activate orch
    Note over orch: wake — only if every task this round returned
    orch->>DB: resolve produced refs (PULL)
    orch->>User: orch_submitTo_user + assistant turn
    deactivate orch
```

The canonical flow for a reconciliation task on a case with no recons yet. Every wake is a change feed reacting to a write — there is no separate signal anywhere in the diagram, and the only arrows that reach the user leave from the orch.

Two loops are embedded in this:

- **The approval loop** — repeats until the model proposes what was last approved (`gap-01 → blocked_on_user`, then either `[approved]` or `[amended]`; the MODEL reads `their_answer`, not a parser — SAME ordered ids means the approval is read and dispatch opens, DIFFERENT ids means a revision, so a fresh card is issued and it waits again).
- **The work loop** — repeats until agent-recon stops calling dispatch tools (THINK: which recon next, and why — R-21: no dispatch without a stated reason).

---

## 02. The walkthrough

Same flow in prose, with the boundary each step crosses. Boundary numbers are reAct.md §2.3's own — primes mark the upstream direction.

### Down: the ask becomes a scoped task

**boundary 1 · user → orch.** The user types. `POST /turns` writes a turns row and returns 202 — the reply does not exist yet. What travels is `turn-042`, never the query text.

**intent-classifier.** A router that sits above the orch, not inside it. One question: is this an answer to an open question, or a new ask? Code decides first — an explicit question id binds with no model call at all.

**orch · observe → think.** The orch wakes holding nothing; `orch_state` is external, so any invocation can continue any thread. It decomposes the request into objectives and gaps — a gap being a thing that must be established before the question can be answered honestly.

**orch · commit — boundary 2.** `assign_task` carries the gap and a `recon_ids` list that may be empty. Empty is the accurate message on a fresh case: here is the gap, I know of nothing that serves it. Routing is the orch's job; deciding what a gap needs is not.

### Across: agent-recon plans, then stops

**agent-recon · observe.** Code assembles the dispatch — the recon directory, the measure inventory, the document roles, each file's sheets. No model call. If measures are unassigned the inventory is empty, so `ensure_measures_assigned` comes first.

**agent-recon · think.** It reasons from the accounting principle, not a catalogue: the records we hold must match the real world. Each check it wants becomes one `propose_recon` call naming measures and file roles, never columns or cells — the model decides what should tie, code establishes where it physically lives.

**agent-recon · propose.** `propose_recon_plan` records the ordered `recon_id` sequence and a reason for each, and the task ends. Nothing dispatches. This is not a pause primitive — there is no suspended process anywhere in this system.

**agent-recon · submit — boundary 2′.** This is the step your question is about. The submission goes up, carrying the gate's verdict and a `blocked_on` reference pointing at the proposal. No prose crosses the boundary — thoughts are context-local, and only typed results and ids move between layers.

### Out and back: the approval turn

**orch · gate → close-out — boundary 1′.** The orch reads `blocked_on`, marks the gap `blocked_on_user`, and mints the question with its own `ask_user`. The card is surfaced in the reply under "I need from you". This is the only phase in the system that speaks.

**user.** Approve, or amend in free text. The answer enters by exactly the same path as the original query — write a turn, trigger with an id. One mechanism, not two. Because the card knows its own question id, the classifier is bypassed entirely.

**orch · resume.** Not a fresh run. `answers_turn` still points at the original query, so the thread resumes with its plan and evidence intact. The blocked gap unblocks and the task is re-dispatched.

**agent-recon · read the answer.** The user's words come back as `their_answer` and the model decides whether they settled it — not a regex. Proposing the same ordered sequence reads the approval and opens dispatch; proposing a different one is a revision that goes back as a fresh card and waits again. An approval covers the plan it was given, never the next one.

**the revision round.** An amendment is not an edit applied in place — it is a new proposal, and it re-enters at step 08. "Use SS rather than SPA, and drop the voucher line" produces a different ordered sequence, so a fresh card goes out and waits. The previous approval does not carry over to it, because the record the gate later checks the dispatch against has to be one the user actually signed.

The loop exits the moment the model proposes what was last approved. An unanswered proposal is never re-asked — a second card putting the same question to the same person is a duplicate, not a round.

### Where an amendment re-enters

Back to 05 → 06 → 07, as you'd expect — but through the orch, and that hop is not a formality. The answer lands at boundary 1, and routing is the orch's job, not agent-recon's. So the orch reads the answer and picks one of two re-entry points.

```mermaid
flowchart TD
    O3["orch: think"] --> O4["orch: assign_task"]
    O4 --> A5["agent-recon: observe"]
    A5 --> A6["agent-recon: propose_recon"]
    A6 --> A7["agent-recon: propose_plan"]
    A7 --> A8["submit / blocked_on"]
    A8 --> O9["orch: mints card"]
    O9 --> U10["user: answers"]
    U10 --> D{orch decides}
    D -->|"amends the PLAN"| A5
    D -->|"amends the GAP or objective —<br/>not a plan amendment at all"| O3

    style D fill:#f9d77e,stroke:#333,color:#000
```

Which arrow to take is the orch's call. Deciding it is routing, and routing is the only thing the orch does that agent-recon cannot.

"Use SS rather than SPA" is a plan amendment — same gap, different steps, so the task is re-dispatched and agent-recon re-enters at OBSERVE. "Forget cards, reconcile the cash" is not an amendment to anything agent-recon owns; it changes what we are trying to establish, and the orch re-plans. **Nothing in the code today tells these apart.**

Two things have to be true for the green arrow to work, and neither is true today:

1. **The re-dispatch must carry the amendment.** Each round is a fresh agent-recon with a fresh transcript — thoughts are context-local, so nothing survives except what OBSERVE assembles. And OBSERVE assembles no approval history at all: not the prior proposal, not the user's words. The model therefore has to propose blind and only discovers what the human said in the tool result that comes back. It is reasoning about an amendment it cannot see.

2. **An amendment must not be readable as an approval.** Today it is. `propose_recon_plan` returns `status: "approved"` on two conditions — an answer exists, and the ordered ids match — and it never examines what the answer said. So a model that re-proposes the same plan (very likely, since the case state has not changed and it cannot see the amendment) turns "no, use SS instead" into an approval, and `agent_recon.py:482` opens the dispatch latch before the model has read a word of it.

Neither needs a parser. The card already knows which button was pressed, so the answer can record its own verdict; the model still decides what an amendment means for the plan, and code merely refuses to read "no" as "yes".

One loose end the re-entry also leaves: the recons created for a plan that was then amended stay on the case as `proposed`, forever. That is visible in session-4 right now — recon-002 and recon-003 are still sitting there. On a revision, superseded recons should be waived with the reason. `amend_plan` already has the phase; nothing calls it.

### Down again: the numbers — and this is a loop

**agent-recon · act — boundary 3.** `subA_recon` / `subA_crosstie` is a pure function called in-process. No trigger, because it is not a component boundary. The packet is assembled at launch and pushed — subA has no tools and cannot fetch anything.

**subA — boundary 3′.** Decides nothing, computes everything. Returns an Outcome as a function return. The suba-recon-gate judges the numbers — in code, against a real oracle.

**agent-recon · write it into the plan.** The verdict is appended to `recon_data_results` with its gate attached, and the plan entry advances — to `tied`, or to `open_exception` where a residual survived. Phases that report an outcome are written by code from the verdicts; the model cannot set them, which is what stops it marking its own homework.

**agent-recon · observe again — back to 14.** This is the beat that closes the loop, and the one the current build is missing. The refreshed view is not the tool's return value — it is the case directory rebuilt: which recons now hold results, their signed residuals, and which days coincide across families. Only from that can the next question be asked.

Three things can come out of it:

- **Fire the next planned recon** — the ordinary case.
- **Create a check that does not exist yet.** An equal-and-opposite residual on the same day across two families is a family-level explanation, and confirming it takes a cross-recon that nets them — one that could not have been written down before those two returned. It is created with `propose_recon`, lands in `recon_plan` as `proposed`, and dispatches if it is inside the approved scope.
- **Stop.** What remains needs the orchestrator, or a human.

Then back to THINK, and around again. The loop runs until the model stops calling dispatch tools. It never declares itself done — there is no such tool, and claiming done is not this layer's to make.

### Up: how the result travels home

**agent-recon · gate.** The agent-recon-gate, code and never a model. The model stopping is its signal; whether that stop was earned is this gate's question, and with a growing recon set it is now two questions:

- **Completeness** — did every recon the task requested return a valid Outcome? Not whether the numbers matched: a `GENUINE_VARIANCE` is a perfectly good task completion.
- **Scope** — was every recon it dispatched inside what the user approved? Without this, the approval bounds nothing. This check does not exist today.

**agent-recon · promote.** Mandatory before returning. Run narrative stays local ("I fired recon-004 first because the residual pointed at Feb 5"); case knowledge is promoted ("card-swap netting explains the Feb 6/7/16 divergences"). A filter, not a copy — a task cannot return without deciding which was which.

**agent-recon · submit — boundary 2′.** `recon_agent_submitTo_orch`: the gate's verdict plus `produced[]`, a code-assembled list of references to everything the task wrote. No prose, no expanded payloads. The write is the upward trigger.

**orch · wake guard.** A counting barrier, no clock and no TTL: if any task this round has not returned, the orch exits the round — another wake is already coming.

**orch · observe.** It pulls. The submission is an index, not a replacement — the orch resolves the produced references through its own read tools and fetches the full record when it matters.

**orch · gate.** A pure function, exhaustively testable, and the oracle the whole design rests on. Every non-abandoned gap is resolved-with-resolving-evidence, blocked on the user, or still remaining. The verdict is a projection of that manifest — `goal_met`, `goal_met_with_exceptions`, `converged`, `budget_hit`. It is a router, not an exit: every terminating path emits a reply.

**orch · close-out — boundary 1′.** The answer first, then up to three sections drawn straight from the manifest: *I need from you* · *Left unresolved* · *Worth flagging*. Rounds used, tools called, which gate fired — none of that reaches the user. It lives in the audit log.

---

## 03. Is agent-recon really ReAct?

Half of one. It reasons before it acts and each result changes the next call — but the phase that would let it notice a cross-tie became possible sits outside the loop. You are right that you cannot see it, because it only runs once.

```mermaid
flowchart LR
    subgraph ORCH["orch · every round"]
        direction LR
        O_OBS["OBSERVE<br/>(fresh delta every round)"] --> O_THINK["THINK"] --> O_COMMIT["COMMIT"] --> O_GATE["GATE"]
        O_GATE -.-> O_OBS
    end

    subgraph AGENT["agent-recon · today"]
        direction LR
        A_OBS["OBSERVE<br/>(runs once, before the loop)"] --> A_THINK["THINK"] --> A_ACT["ACT — subA"]
        A_ACT -->|"only the tool result"| A_THINK
        A_ACT -.->|"missing edge"| A_OBS
    end

    style A_OBS fill:#eee,stroke:#999,color:#000
    linkStyle 4 stroke:#c0392b,stroke-width:2px,stroke-dasharray: 5 5
```

The orch re-observes each round and is handed an explicit delta — "## New findings (N)". agent-recon observes once, at task start, and thereafter sees only the return value of the tool it just called. The dashed red edge is what makes "think whether another tie is now possible" a thing the model can actually do — and it does not exist in the code today.

### What it has, and what it is missing

It is ReAct in the part that matters most: reasoning is enforced before acting — an assistant message carrying dispatch calls with no content is rejected and re-asked — and the next call genuinely depends on the last verdict. That is not a for-loop.

What is missing is the observation half. Three findings, and they are the same finding three times:

1. **A dispatch never triggers a re-observe.** `_RE_OBSERVE_AFTER` holds exactly two names — `ensure_measures_assigned` and `ensure_file_profiled`. The numeric tools are not in it.
2. **The one refresh that exists refreshes the wrong thing.** `reobserve` returns the measure inventory, not the recon directory. Cross-tie planning needs residuals by day across recons; that is a different artifact and it is never rebuilt.
3. **The plan goes stale while the model works.** `advance_plan_phases` is called once, after the decider loop returns — so `get_recon_plan` mid-loop reports phases from before any of this task's work landed.

The consequence is precise, and it is exactly the behaviour you were looking for and could not find: to decide whether a cross-tie is now worth making, the model needs the signed residuals of the recons it just fired, side by side, by day. That is `case_state.directory` — assembled at task start, when it is empty of results, and never rebuilt. So the model plans cross-ties from a picture that predates the numbers the cross-tie would net.

It can recover by calling `query_recons` — but that spends from the read budget (15, itself a sub-budget of the 48 tool calls), so observing competes with working, and nothing tells the model to do it. The orch never has to spend a tool call to see its own delta; agent-recon does.

---

## 04. What the user is actually approving

The loop above breaks the approval model as written, and it is worth being exact about why: this is a domain constraint, not an implementation choice.

A cross-recon nets other recons' residuals, so its members must have results first. Which means the cross-ties worth running are unknowable at approval time. Any design that requires the full recon set enumerated before the first dispatch is wrong for this domain — not inconvenient, wrong. The plan is necessarily incomplete when the user signs it.

That forces the question your point lands on: if agent-recon may add recons mid-task, what did the approval mean? Three answers, and only one survives.

- **Approve every step.** Each new recon gets a card. This is session-4: five cards for three recons, and it asks a human to sign off on arithmetic over work they already approved.
- **Approve once, then free.** What the code accidentally does today. `plan_approved` is one bool for the whole task, so the first approval opens dispatch against *any* document on the case. The approval bounds nothing.
- **Approve a scope.** The plan defines a scope — the measures and document roles it touches. Inside it agent-recon loops freely. Crossing it does not raise a second card: that line of work stops and becomes a line in the report. Checkable in code, not a model judgement.

```mermaid
flowchart TD
    SCOPE["APPROVED SCOPE<br/>card takings × {CCR, SPA, SS} × Feb 2026"]
    SCOPE --> R1["recon-001<br/>CCR ↔ SPA"]
    SCOPE --> R2["recon-002<br/>CCR ↔ SS"]
    SCOPE --> R3["recon-003<br/>SPA ↔ SS"]

    R1 & R2 & R3 -.->|"arithmetic on approved results"| RX["recon-x01<br/>cross-tie · created mid-task<br/><b>runs free — no new card</b>"]

    SCOPE -.->|"new document role"| R4["recon-004<br/>CIH ↔ bank<br/><b>not attempted — reported instead</b>"]

    style RX fill:#d4f7d4,stroke:#2a7a2a,color:#000
    style R4 fill:#f7d4d4,stroke:#a02a2a,color:#000
    style SCOPE fill:#eef,stroke:#333,color:#000
```

A cross-recon over members that are already approved is not a new decision — it is arithmetic on results the user authorised, so it dispatches. A check reaching a document role or measure the plan never named is a genuinely new ask — so it is not attempted, and it is reported rather than raised as a second card mid-flight. Both tests are set membership, which is why code can make them.

This also fixes what the card says. Today it promises a step list it cannot keep. It should promise the shape — "reconciling card takings across CCR, SPA and SS for February; here are the three checks I'll open with, and I may add cross-checks between them as results come back" — with the steps as illustration rather than contract. That is honest about the loop, and it is still one card.

An amendment redefines the scope, which is the second reason a revision cannot be applied in place: it is not a reworded rationale, it is a different boundary.

One thing the scope rule does not change: satisfaction is still never the model's to declare. It stops calling tools; code asks whether it earned the stop. A residual it could not explain is not a failure — it lands as an `open_exception` on the plan entry and travels up as case knowledge, which is exactly the reporting path that already exists.

---

## 05. Where the code leaves the design

All four defects behind session-4's fifteen questions trace to one shortcut at boundary 2′. It is a small edit with a large blast radius.

```mermaid
flowchart LR
    subgraph DESIGN["DESIGN — one writer to questions"]
        direction TB
        D_AR["agent-recon"] -->|"submission: blocked_on"| D_ORCH["orch"]
        D_ORCH -->|"ask_user mints it"| D_CARD["plan card"]
        D_CARD -->|"renders"| D_Q["questions"]
    end

    subgraph TODAY["TODAY — three writers to questions"]
        direction TB
        T_AR["agent-recon"] -->|"propose_recon_plan writes<br/>the row itself"| T_Q["questions"]
        T_AR -.->|"blocked_on dropped — run.py:505"| T_ORCH["orch (never told)"]
        T_Q --> T_CARD["plan card"]
    end

    style D_Q fill:#d4f7d4,stroke:#2a7a2a,color:#000
    style T_Q fill:#f7d4d4,stroke:#a02a2a,color:#000
    style T_ORCH fill:#f7d4d4,stroke:#a02a2a,color:#000
```

The single divergence: in the design the submission's `blocked_on` reference is what tells the orch a human is needed; in the code that field is discarded three lines after the gate computes it, and agent-recon reaches around the orch to write the card directly.

**What the orch should see:** A task that returned blocked, naming the question it is waiting on — so the gap goes to `blocked_on_user`, the gate counts it as not-open, and close-out reports it under "I need from you".

**What the orch actually sees:** A task that returned, with no gate errors and nothing produced. There is exactly one reading available to the model: I dispatched, it came back, nothing happened. So it asks you whether the data is broken.

### The four defects, by boundary

| Bnd | Design says | Code does | What you saw in session-4 |
|---|---|---|---|
| 2′ | The plan lands as a question card via the orch — not a side channel. | `recon_adapter.py:1103` writes the questions row as `by_entity: agent-recon`. `proposal` appears nowhere in `orch/`. | The orch never knows a card was raised, so it cannot report or resolve it. |
| 2′ | The submission's `blocked_on` is what the orch acts on. | `run.py:505` maps verdict → status and drops `blocked_on` entirely. | Five "no processing occurred" questions — one per parked task, four of them blocked on the same q-11. |
| 1 | An answer carries its question id; ambiguity never arises. | The API stores `turns.answers_question`; `trigger()` never reads it back. Only the CLI passes it. | Five "Which question does this answer?" — the classifier fed five open questions and the same canned string every time. |
| — | An approval covers the plan it was given. Identity is the ordered id sequence. | `recon_adapter.py:1083` consults only the latest approval, so history is a stack of one. | Five approval cards for three recons. recon-001 was signed off twice, then asked a third time. |
| — | A thread's questions belong to the thread that raised them. | `questions` is read case-wide with no session filter, in both the adapter and the classifier. | q-01 was asked by session-6 and answered inside session-4. |
| 3′ | Each observation decides the next recon — so each result must be observable. | Dispatch tools are absent from `_RE_OBSERVE_AFTER` (`agent_recon.py:312`), so a subA return never refreshes the view. | The model plans cross-ties from a directory assembled before any result existed. |
| 3′ | The refreshed view is what the next decision needs. | `reobserve` returns `_planning_view` — the measure inventory (`recon_adapter.py:1359`), not the recon directory with residuals. | Even when a refresh fires, it rebuilds the wrong artifact. |
| 3′ | The plan reflects the work as it lands. | `advance_plan_phases` runs once after the decider returns (`recon_adapter.py:1375`). | `get_recon_plan` mid-loop reports phases from before this task ran. |
| 2 | An amendment re-enters at OBSERVE carrying what the user said. | `_observe` (`recon_adapter.py:675`) assembles no approval history — no prior proposal, no answer text. The model proposes blind and learns of the amendment only afterwards. | Latent — you have only ever pressed Approve, so no amendment has been exercised. |
| — | "The model decides whether that settled the question, not a parser." | `recon_adapter.py:1092` returns approved whenever an answer exists and the ids match — the answer's content is never examined, and `agent_recon.py:482` opens the latch from that status. | An amendment the model re-proposes identically is silently converted into an approval. |
| — | A superseded plan's recons are waived with a reason. | Nothing calls `amend_plan` with `waived` on a revision. | recon-002 and recon-003 still sit at `proposed` on case-004. |
| 3 | Approval bounds what may dispatch. | `agent_recon.py:456` guards on `run_state.plan_approved` — one bool for the whole task. Once open, every dispatch is permitted against any document. | Latent. The loop works, but nothing constrains it — the approval is decorative once granted. |
| 2′ | "The plan the gate later checks the dispatch against has to be a record the user actually signed." | No such check exists. The gate compares against `task.recon_ids` (`recon_adapter.py:1325`), fixed at task start. | A recon created mid-task gets no completeness check, and out-of-scope dispatches are only noticed if they errored. |

Net result on that case: fifteen questions, one recon result. recon-002 and recon-003 are still `proposed` — they never ran.

---

## 06. The invariants to enforce

Not a new abstraction — a constraint that makes the spaghetti version fail loudly instead of quietly.

1. **Only the orch layer writes to `questions`.** Every other layer requests a question by returning a reference upward and lets the orch decide whether to ask it. If agent-recon cannot reach `questions`, then `blocked_on` is the only way a plan can reach a human — and the field stops being droppable, because dropping it visibly breaks the feature.

2. **Observation is a phase of agent-recon's loop, not a preamble to it.** A dispatch landing rebuilds the case directory the same way a round landing rebuilds the orch's — free of the read budget, assembled by code, handed over as a delta. Seeing the state of the case must not compete with acting on it, and it must not depend on the model remembering to look.

3. **An approval grants a scope, and the dispatch guard checks membership in it.** Replace the `plan_approved` bool with the approved scope itself. Then the loop is safe by construction: a cross-tie over approved members passes the check and runs, a reach into a new document fails it and comes back as a card — and the gate has something real to audit the dispatch against, which is what the appendix promised and never got.

4. **An answer carries its own verdict, and OBSERVE carries the round it answers.** The card knows which button was pressed, so approved and amended are recorded, never inferred — and the prior proposal plus the user's words go into the dispatch alongside `case_state.directory`. Both halves are needed: the verdict stops code reading "no" as "yes", and the history stops the model proposing blind into a conversation it cannot see. Neither is a parser, and neither takes the judgement away from the model.

That single constraint closes four of the five rows above. It removes the side channel, it forces `run.py:505` to read `blocked_on`, it puts approval state where the gate can see it, and it gives `questions` a thread to belong to — because the orch mints them from inside a thread and agent-recon has no thread to mint them from.

### One real design decision is still open

The orch's `ask_user(gap_id, text, kind)` has nowhere to put a structured plan — steps, ids, per-step rationale. So routing the card through the orch needs one of two things:

1. **Widen `ask_user` with an optional proposal payload.** Fewer moving parts, but it pushes agent-recon's content through the orch's prose-free boundary — which is what R-22 exists to prevent.
2. **Make the proposal a first-class record that agent-recon writes to its own bucket, and have `blocked_on` reference it by id.** The orch resolves the ref through the read tools it already has and attaches it to the card.

The second is the one consistent with everything else in §2.3 — upstream writes a record, downstream carries an id, and the consumer pulls what it needs. It is also the only one of the two where the orch never has to understand what a recon plan is.

---

*Sources: `notes/add-orch/reAct.md` §2.3 (boundaries), §7.1 (speaking to the user), §12.1 (recon submit), §13 (three gates), §14 (who decides what), and appendix §3 (agent-recon proposes its plan). Session evidence read from case-004 in organization-my-organization.*
