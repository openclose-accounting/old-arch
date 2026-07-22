# Design — p3-recon Reconciliation (the agent session)

Companion to `[p3-recon-spec.md](./p3-recon-spec.md)`. The spec defines the
contract — inputs, the session artifact set, the shared schemas, the API surface.
This document shows **how the parts gel**: the three-process topology and why it
isn't a chat agent, the event-driven decider + parallel mediated workers, the
Assembler and the harness loop, the memory subsystem, and — in the same spirit as
p2a2-design's seam analysis — **the two seams p3 owns** and a **worked run** on real
data. It closes with the design findings the hand-run simulation
(`[recon-SIM/](../../cases/chua-a-2026-02/recon-SIM/)`) surfaced and how each was
resolved.

```
p2 (per case)                    p3 (this doc, per case)                         p4
case_all_transactions ─┐
folded_shape ──────────┤   profile → coverage plan → tie loop → cross-tie   ─▶  categorization
formula_edges ─────────┤   (agent_recon steers · suba_* grind · services       (JE build)
case_shape ────────────┤    compute · human confirms)                           DEFERRED
raw workbooks ─────────┘   ⇒ confirmed ties + findings + audit log
```

p3-recon is the redesign of the archived `p4-reconciliation` `ties.py` batch pass
into a **live, event-driven, human-in-the-loop session**. It keeps that code's
proven internals (the instance loop, tolerance application, the Sub-R mediated
harness) and rebuilds everything around them: a single-writer orchestrator, a
blackboard, a shared hypothesis store, and a three-pane UI that renders from state,
never from prose.

**Scope fence (what this design does NOT cover):** no categorization / journal
entries (p4); no cross-case memory beyond a scaffold; no SSE; no listing-shaped
source files; and — the load-bearing one — **no LLM ever computes a number or
writes a state file.** Those boundaries are what the whole design's trustworthiness
rests on.

---

## The two seams p3 owns

### Seam A — p2/p1 + selection → p3 (input contract)

p3's inputs are prep artifacts and the case selection, never a raw sheet by any
LLM-controlled path. Verified against what's actually on disk for the chua case:


| p3 needs                                    | Source                                                      | How it's obtained                                                                                                        |
| ------------------------------------------- | ----------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| file set, period, outlet tags, jurisdiction | `case.json` (assembled at Run recon)                        | loaded as-is                                                                                                             |
| values + formulas + `number_format`         | raw workbooks in `clients/<id>/files/`                      | **CellStore reads the xlsx directly** — these exist in no JSON artifact (p2's `5_formula_edges.json` is confirmed empty) |
| semantic starting point for profiles        | p1 `2_schema.json` / `4_clean.json` (hash-keyed cache)      | profiler seeds from it, then deterministic scan overrides                                                                |
| anchor/dim resolution shortcut              | p2a2 `2_records_dims.json` / `5_case_all_transactions.json` | verifier side-resolver + profiler structure                                                                              |
| tolerance policy, tie-type priors           | old p4 `catalogue.py`                                       | tolerances stay authoritative; tie *types* demote to a prompt prior                                                      |


The **prep ledger** makes this seam idempotent: P1 runs once per file *content*
(content-hash keyed), so re-selection or identical re-upload skips the slow LLM
step. An unprepped file is **invisible** (`get_prepared_data` → `status: missing`),
never a raw dump — the cleanest way to guarantee "sheet content is data, never
instructions."

### Seam B — p3 → p4 / output (output contract)

p3's deliverable is three things, all durable:


| Output                                                             | Consumer reads it as                | Invariant p3 guarantees                                                                                                         |
| ------------------------------------------------------------------ | ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `confirmed` ties (in `session.json` + each `3_outcome.json`)       | p4's basis for JE derivation        | every confirmed tie is terminal and human-confirmed; pool→confirmed never happened by an agent alone                            |
| `findings_log.jsonl` + non-tie findings                            | the accountant's exception channel  | digests only; every entry `detail`-points to a full `work/` bundle; severities per V5                                           |
| `audit_log.jsonl` (+ derived `audit_combined.json`, `timeline.md`) | audit review + harness-debug replay | seq order == append order == wall-clock == causal (the ordering invariant); every mutation actor-ref'd back to a human event id |


Deriving categories/journal entries from confirmed ties is p4 and explicitly out
of scope. p3 stops at "every plan entry is terminal, and here is why for each."

---

## Process topology — three processes, shared disk, no broker

```
┌───────────────────────────┐   HTTP    ┌──────────────────┐   reads   ┌───────────────────────────┐
│  frontend (Next.js)        │ ────────► │  platform-api    │ ────────► │  cases/<id>/recon/*       │
│  file · tie cards · chat   │           │  (FastAPI)       │  appends  │  clients/<id>/*           │
└───────────────────────────┘           │  POST actions/ ──┼─────────► │  events_inbox.jsonl       │
                                         │  POST chat ──────┘           │  (all human events)       │
                                         └──────────────────┘           └────────────▲──────────────┘
                                                                                     │ single writer
                                                                        ┌────────────┴──────────────┐
                                                                        │  orchestrator (runtime)   │
                                                                        │  `make recon case=<id>`   │
                                                                        │  agent_intent · agent_recon│
                                                                        │  agent_chat · suba_* (≤4) │
                                                                        └───────────────────────────┘
```

- **platform-api never writes session state.** Its one write path is appending
events to the inbox (plus process lifecycle: spawning the orchestrator,
enqueueing prep). Everything else is reads of orchestrator-written snapshots.
- **The orchestrator is the single writer** of all session files and consumes the
inbox at defined loop points. Sub-agents are worker threads inside it (I/O-bound
on LLM calls; `max_concurrent = 4`).
- The two backends **meet at files, never over HTTP** — the tripwire that keeps
single-writer, durability, and crash-replay simple.

**Why not a pure chat agent** (state in the transcript, tools inline): the work
runs while nobody's chatting (post-approval, ten tie jobs stream for minutes);
parallelism doesn't fit one context; transcript-resident tool results get re-sent
every turn then summarized away — losing the cell-level detail audits need; and
the UI/audit trail render from structured state, never from parsing prose. Chat is
the steering wheel; the state files are the codebase (the Cursor analogy,
literally).

---

## End-to-end flow

Entrypoint is an explicit **Run recon**, never document arrival. The seven steps
are enumerated in [spec §5](./p3-recon-spec.md#5--process-topology--end-to-end-flow);
the mechanics that matter to an implementer:

- **Upload → prep.** Filing only. P1 runs as background prep, cached by content
hash. The physical client repo (`clients/<id>/files/`) and ledger are not yet
migrated — today the four chua files are flat under `input/`; treat the p1/p2a2
outputs as "ledger says done."
- **Run recon → spawn.** `POST /cases` assembles `case.json` from the selection,
runs P2a2 case-scoped (joins across the selected set, so always runs — caching
buys little), spawns the orchestrator. 409 if a session is already live;
re-running archives `recon/` → `recon-<ts>/`.
- **Profiling.** `profiler_scan` is deterministic (header rows, date axes,
`stored_as` vs `presents_as`, parse rules with day>12 disambiguation,
`parse_confidence`, junk/total rows). One LLM annotation call per file adds
*semantic labels only* and may never override a deterministic field. Data is
never normalized upstream — normalization is transient inside the verifier
(V6); `ambiguous` parse rules emit warnings and block date-keyed alignment until
settled.
- **Coverage plan — the only blocking gate.** agent_recon drafts tie families +
`missing_document` flags from profiles; a deterministic post-check verifies every
money column is claimed (or one re-prompt, then an `expected_counterpart: unknown` auto-entry). Proposed as a chat card: Accept / Modify / Decline. After
approval, deviations proceed without re-gating.
- **The tie loop → termination.** Covered below. Done = every plan entry terminal.

---

## The agents

### agent_recon — the event-driven decider

Does not exist between wakes. A **wake** = one bounded LLM run assembled by the
orchestrator: input = findings-log tail since cursor + session digest + `notes.md`;
output = actions (dispatch queue, hypothesis commits, answers to parked questions,
`ask_user`* calls, plan edits, notes update). Its job is *deciding*, never
grinding — deep analysis lives in sub-agents; the wake stays small regardless of
pool size because the log carries digests.

**Wake policy** (no debounced middle class):


| Trigger                                                                                                                                                                 | Behavior                                        |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------- |
| `question_for_recon` (parked subA) · `hypothesis_proposed` · `residual_correlation` (code-emitted) · human action · `BUDGET_EXHAUSTED`/`INVALID_OUTCOME`/forced-timeout | **wake now** (immediate class)                  |
| **batch done** — every dispatched proposal in the current batch terminal                                                                                                | wake                                            |
| pool empty (endgame: cross-tie, escalations, notes consolidation)                                                                                                       | wake                                            |
| `tie_outcome`, findings, progress lines                                                                                                                                 | never wake on their own — read at the next wake |


Edge rules: (1) **slot refill needs no wake** — the batch is the ready queue
decided at the last wake; the orchestrator auto-fills freed slots deterministically;
(2) **PARKED counts as terminal** for batch-done (its immediate wake already fired);
(3) **stuck dispatches** get a deterministic ~10-min wall-clock timeout (kill →
requeue once → forced timeout outcome), not heartbeat wakes. Guardrail: never two
agent_recon runs concurrently — triggers coalesce into one follow-up wake, so
decisions get a total order. Accepted consequence: no mid-batch adaptive
scheduling (anything justifying a re-plan is already immediate-class).

**Tools** (closed list): `get_prepared_data(files)` (Sheet Profile preferred;
fetch-or-report-missing) · `request_prep(files)` (harness enqueues; completion is
an event) · `ask_user(text)` (open-ended, **non-blocking** — registers a
`question_id`, agent moves on) · `ask_user_choice(text, options, allow_other)`
(generalizes the plan card) · `subA_tie(tie_spec, sheets, guidance, answers?)`
(fire-and-forget; the wake output is a queue).

**Hard boundary (mandatory): agent_recon has no raw-file or CellStore access,
ever.** `get_prepared_data` is its only window onto case materials. Rationale:
context economy (it juggles nine ties; never carry a raw sheet dump), injection
hardening (everything it sees passed P1→P2→Profile reshaping), and prep as single
source of truth (an unprepped file is invisible, not visible-but-degraded).
Sub-agents and the profiler keep raw access — the boundary is *this agent's* tool
surface, not a system-wide ban.

### agent_intent — routing (owned by the orchestrator)

The orchestrator classifies every inbound event; agent_recon never routes. Stage 1
deterministic fast paths, no LLM: plan-card buttons; `focused_entity`-scoped
one-word verbs; **any event with a `question_id` matching a pending question** →
straight to agent_recon as an immediate wake (including free-text "other"
answers). The orchestrator still does its deterministic work on the fast path
(pending check — stale answers delivered with a `stale` marker, never dropped;
option validation; idempotency; audit; the wake). Stage 2, one cheap LLM
classification for unprompted chat: `recon_action` (only this reaches recon
machinery) · `state_question` · `file_question` · `plan_response` · `out_of_scope`.

Invariants: **classification failure degrades toward answering, never acting**;
and **routing determines who interprets — commit validation determines what may
change state.** The mixed-content answer proves the fast path safe: "it's debit —
oh and ignore CV50 entirely" skips the classifier, but the suppressive hint gets
the full V3 ceremony on the commit path. (This is exactly where sim finding 5
bites — see below.)

### agent_chat — the conversational face

Invoked per chat-classified turn from the drain step. **Cannot mutate state**:
outputs are replies into `chat.jsonl` and structured action proposals through the
same validation as buttons (a stale revision comes back as a chat reply — "that
tie changed since you saw it"). Context: recent chat window + state digest + read
tools for drill-downs ("why didn't Feb 5 match?" answered by reading
`work/tie/tie-004.json`'s `3_outcome` list, replying with deep-link chips). Hint capture:
classifies natural-language instructions into V3's taxonomy; suppressive ones get
the consequence played back for confirmation as one chat exchange. Routine
narration ("wave started: 5 ties dispatched") is deterministic templates from
audit events — no LLM; the model writes only replies and milestone summaries.

### suba_tie / suba_crosstie — the workers

**Harness genus:** old p4's Sub-R pattern — one LLM role inside a bounded, mediated
code loop. Not plan-execute, not generator-critic (the critic is mechanical, runs
once at exit), not ReAct-with-reflection.

```
run_subA(packet):
    # turn 0 — deterministic, no LLM
    hyp_results = [run h.test_spec vs packet.task.tie for h in in-scope active hypotheses]
    context = turn1(packet, hyp_results);  bounced = False
    for turn in 1..12:
        response = llm(context)
        if response is FINAL OUTCOME:
            errors = gate(response)          # 1 schema (verdict-conditional fields)
                                             # 2 evidence (claims cite tools actually called)
                                             # 3 RE-EXECUTION (re-run the tie spec through
                                             #   verify_tie; numbers must reproduce exactly)
            if not errors:        → EXIT 1  accepted (MATCHED / TAXONOMY_GAP / …)
            if bounced:           → EXIT 2  forced INVALID_OUTCOME
            context += errors; bounced = True; continue      # exactly ONE repair bounce
        for call in response.tool_calls:
            if call is ask_recon_agent:
                                  → EXIT 3  PARKED (question + state digest), slot freed
            context += mediate(call)          # validate args → budget check → execute → log
            if budgets exhausted: → EXIT 4  forced BUDGET_EXHAUSTED (partial call_log)
        context += hypotheses activated since last turn      # turn-boundary refresh
    → EXIT 5  turn cap → BUDGET_EXHAUSTED
# outside the loop:
    → EXIT 6  orchestrator wall-clock timeout kills the thread, forges the outcome
```

Only **Exit 1** is success. Deliberate properties: the model can't end the run on
its own terms except by parking (its "final answer" is a *request* the gate may
refuse); the gate is not an iterative refinement partner (an outcome failing
re-execution twice means arithmetic confusion — fail fast; every non-success exit
is immediate-class and agent_recon decides re-dispatch/split/escalate); no LLM
reviewer in the base loop because verdicts are re-executable and narratives never
gate state. **State protection is layered: the gate protects *quality*; the commit
path protects *state* (outcomes only become log digests — pool→confirmed still
requires the human path).**

**subA tools** (closed list): `get_profile` · `read_cells` (≤500/call — the raw
access agent_recon is denied) · `resolve_formula` (depth ≤5) · `reverse_lookup`
(≤3/dispatch, ±35d window, scoped per V2) · `verify_tie` (day grain forced when
both sides carry day axes, V1) · `test_hypothesis` · `propose_hypothesis` (pending
until orchestrator commits) · `emit_finding` (dedup-keyed) · `ask_recon_agent`
(ends the run → PARKED) · `budget_status`. **Not** available: `ask_user`
(agent_recon owns the human channel), `subA_tie` (no recursion), `net_residuals`
(cross-tie by definition — only suba_crosstie gets it, with every family's
residuals + full case map in its packet), any write. Raw access is CellStore-scoped
to the case's files: global reach *within* the case, nothing beyond.

**Memory:** within-run = transcript (persisted, never re-fed); across runs = none,
by design (killable, single-writer, discoveries must be shared — a private notes
file would have hidden the Alipay-lag find from other ties). Continuity on
re-dispatch rides in the packet.

**Why per-tie workers** (challenged, upheld): ~90% of the real work is genuinely
local (in the chua run, TIE-4 saw two sheets on 22/28 days, TIE-6 on 26/28); the
cross-tie pattern lived in the *residuals*, which are tiny and cheap to join after
the parallel stage; and scoping is prompt-side, not reach-side. Guards: case map
in every packet; a structured residual escape hatch (a subA never solves a
neighbor's tie); the cross-tie stage is mandatory, where Feb-5/11-class discoveries
happen *by design*.

### The Assembler — packet construction (runtime, deterministic)

From agent_recon's view, `subA_tie` is a normal tool call; the Assembler is the
~200 lines that turn its args into the sub-agent's first prompt — the
prompt-composition step every sub-agent system has invisibly, named here because
it carries rules. Packet split (schema: [spec §4.1](./p3-recon-spec.md#41-dispatch-packet)):
`task` is authored by agent_recon (= the tool args); `context` is attached by the
Assembler **at launch time**.

Why not "straight assign" (agent_recon authoring full context): it *can't*
(raw-file ban; hypothesis test results don't exist until turn 0); LLMs are bad
copy machines; rules like "every packet carries the case map" survive only in code;
and **decision time ≠ launch time** — the queue is decided at one wake, slots free
over minutes, packets must fold in hypotheses committed after the wake ended. The
chua run exercised exactly this: `tie-004`'s re-dispatch (`a2`) folded in
`hyp-card-swap-netting`, which committed *after* `a1` was queued. Every packet
persists as `1_dispatch.json` → byte-for-byte replayable.

### Orchestrator loop (runtime)

```
start → profile → plan → [gate: plan approval] → loop:
  1. drain events_inbox since cursor
       fast-path (question_id / buttons) → validate (pending, options, idempotency,
         revision) → apply or stale-mark → audit
       chat turns → agent_intent classify → agent_chat reply and/or compiled actions →
         same validation path
  2. cancellations: a hint/redirect touching an in-flight dispatch sets its cancel
       flag; proposal re-queued with updated context
  3. commit finished workers: outcome digest → findings_log; hypothesis proposals →
       validate test_spec runs → commit (pending→active at support ≥2; demotion
       re-queues prior auto-resolutions); findings → session; auto-run net_residuals
       on any residual-bearing outcome → emit residual_correlation when a day carries
       unexplained amounts in ≥2 families
  4. evaluate wake triggers → at most one agent_recon run; apply its actions through
       the same validated commit path
  5. schedule: fill free slots (≤4) from the standing queue; enforce per-dispatch
       wall-clock timeouts
  6. atomic snapshot write (tmp+rename), audit append+fsync
  7. all plan entries terminal and inbox empty → phase closed; else sleep(2s) → loop
```

Crash recovery: replay snapshot + inbox (idempotent event ids); in-flight
dispatches simply re-run (workers stateless; `work/tie/` dirs get attempt
suffixes). LLM failure inside a worker: 3 retries w/ backoff → soft-fail →
requeue once → `open_exception`.

---

## Memory subsystem


| Layer                                                                                                    | File                                                          | Writer                                                                       | Notes                                                                                                                                                      |
| -------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- | ---------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Executable memory** — hypotheses (`test_spec`), hints (suppressive/additive/parametric), tie anchors   | `snapshot/hypotheses.json` (+ `log/hypotheses_history.jsonl`) | orchestrator only; tools *propose*, code validates+commits; LLM never writes | must be runnable by code: harness executes test_specs (turn-0 prework), suppressions get V3 ceremony + shadow mode, anchors re-verify by content hash (V4) |
| **Narrative memory** — running understanding, open-residuals table, per-family status, pending questions | `snapshot/notes.md`                                           | agent_recon (via cycle output, committed by orchestrator)                    | append during session; **consolidate** at session end / size threshold; the continuity mechanism across cycles                                             |
| Memory history                                                                                           | `log/notes_history.jsonl`                                     | orchestrator                                                                 | every append/consolidation full-text — "what did the agent believe when it confirmed this?"                                                                |
| Session state                                                                                            | `snapshot/session.json` + `log/session_history.jsonl`         | orchestrator, atomic replace                                                 | snapshot is the tail; the history log is durable (accrual principle)                                                                                       |
| Audit                                                                                                    | `log/audit_log.jsonl`                                         | orchestrator, append+fsync                                                   | replay source; the ordering invariant lives here                                                                                                           |
| Sub-agent memory                                                                                         | — (none across dispatches)                                    | —                                                                            | within-run = transcript; continuity rides in the packet; discoveries persist as shared, code-validated outputs                                             |
| Client memory (cross-case)                                                                               | `clients/<id>/memory.json`                                    | orchestrator at session close                                                | later phase; human-confirmed entries only; inherited hints re-validate (V3)                                                                                |


**The rule that decides format:** if a human forgetting to re-read a sentence would
break something, it must be JSON and run by code; if it's context for the model's
own reasoning, markdown.

---

## The findings log (blackboard)

Sub-agents never report into anyone's context and never write shared files. A
worker *returns* its outcome; the **orchestrator commits a digest** (single writer
preserved) to `log/findings_log.jsonl`; agent_recon cursor-reads the tail at each
cycle. Digest discipline is make-or-break: a few hundred bytes per entry, `detail`
pointers into `work/tie/`. Schema + real rows in [spec §4.3](./p3-recon-spec.md#43-findings-log-entries).

`residual_correlation` is emitted by **code** (auto `net_residuals` on every
residual-bearing commit — equal-and-opposite swap days net out automatically):
relying on an LLM to notice a pattern spread across wakes works in a demo and
silently fails in production; here agent_recon is woken *with the discovery already
made*. Hypothesis flow needs no barriers: proposals commit immediately; in-flight
workers pick them up at turn boundaries; "waves" are emergent, not scheduled.

**Q&A lifecycle** (ask → answer, fully recorded): on ask — a `pending_questions[]`
entry (with `origin` linking a parked proposal + its findings seq), a chat card, a
`question_asked` audit event. On answer — inbox raw event; `question_answered`
audit (stale-marked if closed meanwhile); pending entry updated inline; user turn
in chat; a `**user_answer` findings entry** (keeps the log the single read stream)
→ immediate wake. Downstream: re-dispatch carries the answer *inside the packet*
(replayable); durable knowledge distills into notes.md; standing rules become hint
proposals via the commit path. Every hop refs the previous (question_id ↔ seqs ↔
event_id) — any answer-driven decision walks back to the human's own words.

---

## Services (all LLM-free)

- **cellstore.py** — one instance per case; each selected workbook opened twice
(`data_only=True` values; formulas) + `number_format` per cell (the `A703`
"1-Mar-26" display trap); range reads capped at 500 cells; plus the **ValueIndex**:
one build-time pass, `round(value,2)` → `[(file,tab,addr,row_date)]`, persisted —
makes `reverse_lookup` O(1). (Scope of the build pass for multi-year statements
is an open question — sim finding 3.)
- **verifier.py** — kept from old `ties.py`: the per-key instance loop + one-sided
accounting, `_apply_tolerance` (extended to typed verdicts: `explained_rounding`
requires attribution to a named cell, `fee_explained` against per-instrument
rates harvested from the client's own fee formulas, `lag_explained`,
`genuine_variance` — V6), `_best_offset_key`, `_MIN_CHECKED/_CONFIRM_SCORE` (0.9
for composite sides, V1). New: the anchor/selector/transform **side-spec resolver**
(semantic anchors + `file_sha256` + content hashes, V4; transient normalization
per profile parse rules, refusing `ambiguous`; every resolved address recorded
into `cell_refs`). Also hosts the gate's re-execution check.
- **residuals.py** — `net_residuals` + correlation thresholds; the incremental
re-emission rule (sim finding 6) lives here.
- **profiler_scan.py** — deterministic profile builder; the LLM annotation half
lives in agents.
- **session_store / findings_log / memory_store** — the single-writer file stores:
atomic snapshot, append-only logs, notes + history, hypotheses lifecycle
(pending → active at support ≥2 → demoted on contradiction).
- **p1-extraction / p2-case-prep** — moved as-is; wrapped by a thin invocation
layer + the hash-keyed prep ledger.

---

## Worked example — chua-a-2026-02 (the simulation)

The design was hand-executed end-to-end against four real Malaysian POS/bank
workbooks before a line of code existed; the full run is in
`[recon-SIM/](../../cases/chua-a-2026-02/recon-SIM/)` with a narrative in
`[SIMULATION_REPORT.md](../../cases/chua-a-2026-02/recon-SIM/SIMULATION_REPORT.md)`.
Every number below was independently re-derived from the raw `.xlsx` via
`openpyxl`; all 34 assertions from the prior informal run reproduced exactly. What
the run proved out, mechanism by mechanism:

**Profiling caught real anomalies deterministically.** `CIH!L40 = '=#REF!'`
(warning) and `CCR!SUMMARY!E22 = '=D5-D21'` (a cross-period formula comparing Feb
against December, warning) were both flagged by the deterministic scan; the
annotation pass declined to guess at intent, correctly.

**Coverage plan — nine entries, not the design.md §11 baseline of "4 + 1."** The planner
drafted six tender-to-counterpart families + the `ONLINETRANSFER` missing-document
flag; the deterministic post-check then caught two **orphan** money columns (`CV50`
and 17 zero-activity tender columns) and forced a reprompt — exactly the flow
[spec §5 step 4](./p3-recon-spec.md#5--process-topology--end-to-end-flow) specifies.
The human edited plan-09's auto-generated "unknown" to "waived: zero activity" at
approval — a real instance of the Accept/Modify/Decline gate mattering.

**The tie loop, the hard cases:**


| Tie                      | Outcome                                | What it exercised                                                                                                                                  |
| ------------------------ | -------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| cash ↔ CIH               | `MATCHED` 28/28, RM8,637.45            | clean baseline; still needed a `read_cells` fallback because CIH's date column is text — a "mini `STRUCTURAL_MISPARSE`" that never reached a human |
| SS ↔ SPA                 | `STRUCTURAL_MISPARSE_RESOLVED` 224/224 | self-correction: first `verify_tie` assumed header row 1, hit banner text; one diagnostic bounce found the real header at row 10                   |
| AMEX ↔ MBB               | `LABEL_MISMATCH_RESOLVED` 28/28        | `MBB!C703` dated "1-Mar-26" holds February's total; resolved via two independent corroborators (V2 cleared twice)                                  |
| card-credit / card-debit | both `MATCHED_WITH_EXPLANATIONS` 26/28 | the composite-threshold + swap-netting story, below                                                                                                |
| TNG ↔ SINOPAY            | `MATCHED_WITH_EXPLANATIONS` 26/28      | the Alipay-lag hypothesis (`SS.TNG(d) = SINOPAY.TnG(d) + Alipay(d+1) + GrabPay(d)`): naive 15/28 → 26/28                                           |


**The card family is the design's hardest single mechanism, and it worked exactly
as specified.** The composite bar (0.9, V1) correctly refused a 22/28 = 0.79
pre-diagnosis pass and forced continued diagnosis; at the non-composite 0.8 default
it would nearly have passed and the diagnosis never happened. `tie-004`'s first
attempt then hit a **forced `BUDGET_EXHAUSTED`** (EXIT 4) — Feb 7's +72.60 returned
8 candidate reverse-lookup hits (round amounts recur, V1), Feb 16 returned zero,
and with 3 of 6 days unexamined the worker correctly reported rather than guessed.
Meanwhile `tie-005` (the *other* side) discovered `hyp-card-swap-netting` by
reading `MBB!L`'s cells directly (a sibling family, still inside the case-wide raw
boundary) and finding Feb 6/7/16 net to exactly zero; it committed active at 3/3
support. `tie-004`'s re-dispatch (`a2`) was already running and received the
hypothesis via the **turn-boundary refresh**, closing all three days with one
`test_hypothesis` call and no new reverse-lookup spend — the exact mechanism the
harness loop above describes, working on its first real exercise.

**Cross-family escalation.** `net_residuals` fired twice on the same Feb-5/11
day-pair as evidence accrued: a 2-family correlation (seq 9) upgraded to 3-family
(seq 13, RM1,736.00 / RM2,051.00 — design.md §8's own worked JSONL, reproduced
with real numbers). `xtie-001` got every family's residuals + the full case map,
ran its own reverse-lookup sweep, found **zero in-scope unaccounted hits**, and
terminated `TAXONOMY_GAP` with a scoped client question — a *successful* run, not a
stuck one, cleanly distinct from PARK.

**The natural PARK case.** An agent-initiated, unplanned dispatch (`tie-007`,
launched once the pool was empty) decoded four SUMMARY in-transit cells cleanly but
hit a genuine wall on `E22` — arithmetically consistent, a pure question about the
author's *intent*. It `ask_recon_agent` → `PARKED`; agent_recon couldn't resolve it
either and `ask_user` (`q-01`); the human answered ("copy-paste bug, should
reference D12 not D5"); the answer rode back inside the re-dispatch packet. The full
`ask → PARK → ask_user → answer → user_answer finding → re-dispatch-with-answer`
chain walked end to end.

---

## Design findings & resolutions

The simulation is simultaneously a functional test *and* a design review — the
first thing to exercise this design against real data. Fourteen findings surfaced;
none broke the run, each is resolved here and reflected in the spec's schemas. The
spec's open-questions list carries the ones that need a policy decision beyond a
schema fix.


| #   | Finding                                                                                                                                                                        | Resolution (reflected in spec)                                                                                                                                                                                                                                                                    |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | **Hints had no named file.** §5 listed only `hypotheses.json`; §6 grouped hints with hypotheses but never named a home.                                                        | Hints live in `hypotheses.json` under a top-level `hints[]` array — a *named* decision, because crash-recovery/re-upload must reload them ([spec §4.6](./p3-recon-spec.md#46-hypothesis-records--hints)).                                                                                         |
| 2   | **No anomaly-note field for semantic mislabeling.** `A703`/`A17` are cases where storage and presentation *agree* but the row's own label disagrees with its content.          | Documented via the annotation's free-form `semantics` block for now; flagged as **open question 2** — that class is invisible to code reading only `anomaly_notes`, needs a structured home.                                                                                                      |
| 3   | `**value_index.json` build scope unspecified for multi-year statements.**                                                                                                      | Scoped to case period + subtotal rows, recorded in a `_scoping_decision` key; **open question 1** — a real capacity-planning decision, worsens with history length.                                                                                                                               |
| 4   | **Dispatch packet assumed two sides; not every dispatch is a tie.** `tie-007` is a single-file internal-consistency check.                                                     | Added `objective: internal_consistency` + a `task.targets` list as the alternative to `task.tie`, exactly one present ([spec §4.1](./p3-recon-spec.md#41-dispatch-packet)).                                                                                                                       |
| 5   | **Fast-path routing and hint-playback ownership collide.** A mixed-content answer fast-paths to agent_recon, but the *agent_chat* section assigns hint playback to agent_chat. | Resolved in this design: when the surrounding message was fast-pathed, **agent_recon issues the playback** via `ask_user_choice`, documented inline in the audit. A genuine seam; noted so an implementer doesn't re-litigate it.                                                                 |
| 6   | `**residual_correlation` re-emission on incremental family arrival unspecified.**                                                                                              | An upgrade **explicitly links** the prior seq; never an independent duplicate row ([spec §4.3](./p3-recon-spec.md#43-findings-log-entries)). A literal reading of "≥2 families" would double-count.                                                                                               |
| 7   | **Card-swap diagnosis has no record of its own** — split across two outcome files via the shared hypothesis id.                                                                | Handled gracefully at the data level; the UI presentation question ("explained by a hypothesis defined elsewhere" across two cards) is **open question 3** for [spec §6](./p3-recon-spec.md#6--platform-api--ui-contract).                                                                        |
| 8   | **Post-check conflates "structurally zero" with "genuinely unknown."** Both `CV50` and 17 dead columns got `expected_counterpart: unknown`, forcing a human re-word.           | **Open question 4** — a three-way classification (claimed / zero-activity / genuinely-unclaimed) at the post-check would remove the recurring per-period edit.                                                                                                                                    |
| 9   | `**session.json` field list is illustrative, not exhaustive.** The run needed `wake_count`, `dispatch_count`, `findings_summary`.                                              | Field list is explicitly **not a closed schema** ([spec §4.4](./p3-recon-spec.md#44-session-shape)).                                                                                                                                                                                              |
| 10  | **Audit ordering invariant implied, never stated.**                                                                                                                            | Stated as contract: *seq == append == wall-clock == causal*; enforced at append (`new.ts >= last.ts` + tiebreak) ([spec §4.7](./p3-recon-spec.md#47-event-envelope--audit-ordering-invariant)). The review pass found two real timestamp regressions in the sim tree that this would have caught. |
| 11  | `**session.json` carries derived values with no drift protection.** Both counter defects the review found were derived quantities.                                             | Derived fields marked; orchestrator recomputes-and-compares on every atomic write and refuses a drifted snapshot (~10 lines).                                                                                                                                                                     |
| 12  | **Findings have no lifecycle slot — dedup swallows state transitions.** E22 went suspect → client-confirmed bug, but dedup kept the "suspect" row.                             | Added a mutable `finding.status` (`open → confirmed_defect | explained | fixed_by_client`), updated via the audit-ref'd commit path ([spec §4.3](./p3-recon-spec.md#43-findings-log-entries)).                                                                                                    |
| 13  | `**2.5_gate.json` existence contract on non-gated exits (PARK) unspecified.**                                                                                                  | v2: every dispatch round always gets a `2.5_gate` entry in `work/tie/<id>.json`, never a missing file. PARK/budget-exhausted exits (no proposed outcome yet) get a `{"check": "schema", "result": "skipped", ...}` entry instead of running the check; heuristic paths that never call `harness.run_subA` at all (tie-006, xtie-001) get `"exit": "not_gated"` — same "always present, explicit reason" contract as the v1 resolution, just per-round inside the combined file instead of a uniform on-disk `2.5_gate.json`. |
| 14  | **File tree is component-sliced; humans audit chronologically.**                                                                                                               | `timeline.md` becomes a first-class derived artifact, regenerated from `audit_log.jsonl` — served by platform-api so it can't go stale ([spec §6](./p3-recon-spec.md#6--platform-api--ui-contract)). Only works *because* finding 10's ordering invariant holds.                                  |


Plus one sub-finding: the sign convention (positive = statement excess over POS) is
now stated at contract level ([spec §2.2](./p3-recon-spec.md#22-sign-convention)).

**What held up with no friction, worth stating:** the wake-trigger table (all
triggers fired at least once, including a coalesced multi-trigger wake); the gate's
three-part check on every terminal outcome; the `BUDGET_EXHAUSTED` vs
`TAXONOMY_GAP` distinction (never conflated, per V7); the hypothesis lifecycle
(propose → pending → code-validated commit → applied across dispatches); and the
full Q&A chain — all worked exactly as specified on the first real exercise against
messy data.

---

## Edge cases (test fixtures)

The acceptance fixture for build phase 3 replays the chua run under the heuristic
backend (no LLM). Each row is a fixture the implementation must reproduce:

- [ ] Composite side below 0.9 (VISA+MASTER 22/28) → forces diagnosis, does **not** pass on a monthly-only agreement (V1)
- [ ] `reverse_lookup` returns 8 ambiguous hits (Feb 7 +72.60) → refused, not guessed; and zero hits (Feb 16) → no false attribution
- [ ] Forced `BUDGET_EXHAUSTED` (EXIT 4) with 3/6 days unexamined → partial call_log, agent_recon re-dispatches
- [ ] Hypothesis committed after a dispatch was queued → turn-boundary refresh reaches the in-flight `a2` worker
- [ ] `hyp-card-swap-netting` proposed by one family, applied to another (cross-family, still in-scope raw boundary)
- [ ] `net_residuals` re-emission: 2-family (seq 9) upgraded to 3-family (seq 13), linked not duplicated
- [ ] `TAXONOMY_GAP` (successful terminal escalation with scoped question) distinct from `PARKED` (run ended on ask)
- [ ] Full Q&A chain: `ask → PARK → agent_recon ask_user → answer → user_answer finding → re-dispatch-with-answer`
- [ ] Mixed-content answer (`q-01` + `q-02` + a bare suppressive hint) fast-paths, yet the hint still gets V3 ceremony
- [ ] Text-stored date column (CIH) → transient normalization inside the verifier, never upstream
- [ ] `STRUCTURAL_MISPARSE_RESOLVED`: header assumed at row 1, real data at row 10 → one bounce self-corrects
- [ ] `LABEL_MISMATCH_RESOLVED`: `A703` "1-Mar-26" holds Feb's total → two corroborators clear V2
- [ ] Cosmetic findings (`A17` year typo, `B19` blank label) held back from the live feed, batched to the report (V5)
- [ ] `finding.status` transition (E22 suspect → client-confirmed) not swallowed by dedup
- [ ] Re-run same case → `recon/` archived to `recon-<ts>/`, no clobber; crash mid-dispatch → attempt-suffixed re-run

---

## What p3 deliberately does not do (scope fence)

- **No categorization / journal entries** — that's p4; p3 stops at terminal ties.
- **No LLM computing a number or writing a state file** — permanent invariant.
- **No cross-case memory** beyond the later-phase `clients/<id>/memory.json` scaffold.
- **No SSE / push** — polling on freshness tokens first.
- **No listing-shaped source files** — the fold assumes report-shaped files; a
row-per-transaction record model is a phase-level change ([general-ard.md](../general-ard.md) §3).
- **No document arrival as entrypoint** — Run recon is always explicit.


---

## Implementation note (2026-07-20)

The orchestrator loop above now has a first live implementation:
`backend/agents/session_loop.py` (drain + route + commit, synchronous per
POST instead of the 2s tick) and `backend/agents/recon_runtime.py` (the
event-driven successor to the legacy one-shot `orchestrator.py` — event-driven,
v2 split layout, real open questions instead of simulated answers).
`agent_intent` (3-way: chat/recon/answer) and `agent_chat` (digest-grounded
LLM reply) exist per the sections above; see p3-recon-spec.md "Runtime
status" for the precise deltas.

## Implementation note (2026-07-21) — the workers are LLM-backed now

The previous note's "unbuilt: LLM-backed workers, the battery is heuristic"
is out of date. `backend/agents/suba_tie_ai.py` is the real `ai` backend
this doc's §7.4 always specified: a model runs the actual multi-turn
tool-calling loop (`resolve_side`/`verify_tie`/`reverse_lookup`/`read_cell`/
`resolve_formula` → `submit_outcome` or `ask_recon_agent`) for
`verify_and_diagnose` + `internal_consistency` dispatches, using
`harness.run_subA`'s existing worker contract unmodified. `agent_recon.wake()`
is a real LLM call too — the per-cycle guidance-authoring step this doc's
"agent_recon — the event-driven decider" section describes, not the
deterministic stand-in it was. `evaluate_wake_trigger` and
`draft_coverage_plan` stay deterministic on purpose (post-checks, not
judgment calls), as does the cross-family correlation-mining
(`suba_crosstie.py`), the SS↔SPA rollup, and the lag-hypothesis stats
(`tie-002`/`tie-006`) — pattern-mining across the whole pool, not a single
dispatch's verdict; a real tool surface for those is follow-up work.

Consequence worth flagging against this doc's own invariants: outcomes are
no longer perfectly reproducible run to run (real model judgment varies),
so anyone re-reading the "Worked example" section above should
treat its exact numbers as illustrative of the *shape* of a run, not a
guaranteed reproduction.

Still unbuilt and ahead: drill-down read tools for agent_chat, hint
capture/V3 ceremony, plan edits via chat, a detached loop with worker slots
+ wall-clock timeouts, `timeline.md` for v2 sessions, and a real tool
surface for the still-heuristic pattern-mining paths.

## Implementation note (2026-07-22) — work/tie/ collapsed to one file per tie

`recon_runtime.py` (v2, live) no longer writes `work/tie/<id>/a<attempt>/
{1_dispatch,2.5_gate,3_outcome}.json` folders. Each tie now gets a single
`work/tie/<id>.json` — a **round-major** JSON array. Each round entry's own
header is `round` (1, 2, … — replaces the `a1`/`a2` folder name) and
`dispatched_to` (the worker module id — `suba_tie` or `suba_tie_ai`, same
value as that round's own `3_outcome.produced_by` — replaces inferring "who
ran this" from context), with the three stage bodies (`1_dispatch`,
`2.5_gate`, `3_outcome`) nested underneath. See p3-recon-spec.md's "Layout
history" section for the full shape.

Two real gaps this closed along the way, not just a rename:

- `_run_tie()`'s `2.5_gate.json` used to be `{"exit": result.exit_name}`
  and nothing else — the harness's own transcript (which already records
  the proposed outcome, which schema fields were checked, and whether
  re-execution ran) was computed and then discarded. The new `_gate_detail()`
  reads that transcript instead of re-deriving anything, so the gate entry
  now says *what* was checked (verdict-conditional required fields per
  `contracts.outcome.VERDICT_REQUIRED_FIELDS`) and honestly reports that
  re-execution is `not_configured` (recon_runtime still passes
  `reexecute_fn=None` — unchanged behavior, just no longer misrepresented
  as absent-because-untracked).
- tie-007's two `run_subA` call sites (the initial PARK dispatch and the
  answered-question re-dispatch, `agents/recon_runtime.py`) called the
  harness and got a real `HarnessResult` back but never persisted its gate
  result at all — `2.5_gate.json` was simply missing for both rounds. Now
  captured like every other dispatch.
- `_audit(case_id, "outcome", "suba_tie", ...)` hardcoded `"suba_tie"` as
  the producer for every tie outcome, even the ones (all of them, in
  practice — every `_run_tie` call site passes `self._ai_worker()`)
  actually produced by `suba_tie_ai`. Now uses the outcome's real
  `produced_by`.

`tie-006` and `xtie-001` are built directly by deterministic heuristics
(`suba_tie.diagnose_lag_tie`, `suba_crosstie.run`) that never call
`harness.run_subA` — they get `"exit": "not_gated"` with a note explaining
why, rather than a silently-absent gate file that looks identical to "not
run yet."

`session-0` (the frozen v1 `orchestrator.py` fixture) is untouched and
still uses the old per-attempt-folder layout verbatim — orchestrator.py is
dead code (nothing imports it; `test_orchestrator.py` was already failing
before this change, for an unrelated pre-existing `RECON_ROOT` path
mismatch) and this doc already called session-0 "frozen history" that "new
code writes v2 and does not migrate." `services/p3-reconciliation/
timeline.py`'s tie-outcome lookup (used only by `orchestrator.py` today —
no v2 code path calls `build_audit_combined`/`build_timeline_md` yet, per
"still unbuilt" above) now tries the new combined-file shape first and
falls back to the old per-attempt-folder shape, so it keeps working against
both `session-0` and the live v2 sessions.
