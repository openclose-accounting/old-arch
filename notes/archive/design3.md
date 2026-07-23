# Recon Agent — Component Decisions (Discussion Record)

Status: decided 2026-07-17, from a design discussion working through the agent's components one at a time.
Relationship to the other docs: [notes2.md](notes2.md) is the design rationale (vulnerabilities V1–V8, simulation §7); [notes-design.md](notes-design.md) is the technical architecture v1. **This doc amends notes-design.md** — where the two conflict, this doc wins. The main amendments: sub-agent reporting moves from call-and-return to a findings log (blackboard), the recon agent becomes an event-driven decider with an explicit wake policy, sub-agents can park on questions, and session memory gets a two-format split. notes-design.md's storage/process topology (single writer, events inbox, client-api read layer) is unchanged and assumed throughout.

---

## 1. Agent session memory — two formats, split by consumer

**Question discussed**: markdown files appended over time, or a single file rewritten over and over (keeping all versions in JSON for audit)?

**Decision: both, split by who consumes the memory.**

| Memory kind | Consumer | Format | Write pattern |
|---|---|---|---|
| Executable memory — hypotheses with `test_spec`s, hints (suppressive/additive/parametric), tie anchors | **code** (harness runs tests, enforces suppressions, re-verifies anchors) | structured JSON (`hypotheses.json` etc., per notes-design §6.8) | tools propose → orchestrator validates and commits; LLM never writes these files |
| Narrative working memory — the agent's running understanding of the case ("MBB dates total rows by posting day", "E22 is a copy-paste bug", open-residuals table, per-family status) | **the model only** | markdown — `recon/notes.md` | append during session; **consolidate** (rewrite clean) at natural boundaries |

Why the split: a markdown sentence like "TNG settles via Alipay next day" cannot be re-executed against 28 days deterministically; a `test_spec` can. Conversely, prose understanding is denser and more natural for an LLM in markdown, and nothing parses it.

Append vs overwrite resolved as **both, in sequence**: append findings to `notes.md` during the session (append never loses information mid-flight); consolidate — rewrite into a clean summary — at session end or when the file crosses a size threshold, because appended notes accumulate contradictions and stale hunches. Every write (append or consolidation) is recorded as a revision entry in `notes_history.jsonl`:

```jsonl
{"rev": 14, "ts": "…", "cause_seq": 214, "kind": "append | consolidate", "content": "<full file text after this write>"}
```

Keep the history **in production, not just development** — it's the audit-log pattern applied to memory, costs ~nothing, and answers "what did the agent believe on the day it confirmed this tie?", which for an accounting product is a real audit question, not a nice-to-have.

`notes.md` is also the continuity mechanism for the wake model (§6): the recon agent doesn't exist between wakes, so its retained understanding *is* this file, read at every wake and updated before the wake ends. Standing sections it maintains: open residuals table, per-family status, active hypotheses (digest), pending questions.

---

## 2. Intent routing — orchestrator classifies, recon agent reasons

**Decision**: the **orchestrator owns routing** — intent classification of every inbound event, dispatch, validation, commits — and never reasons about reconciliation. The **recon agent owns reconciliation reasoning** — plans, proposals, diagnoses, answers — and is *assigned* work by the orchestrator only when the classified intent is reconciliation work. (This moves the intent router from "first stage of the chat controller" in notes-design §6.9 to the orchestrator proper; same classification stages — deterministic fast-paths first, one cheap LLM classification second — same intent vocabulary, same audit stamp on the chat row.)

Invariant preserved: classification failure degrades toward *answering*, never toward *acting* — an ambiguous message must not compile into an action.

**Extended deterministic fast path: answers to a pending question skip the classifier — but never the orchestrator.** The precise rule: *orchestrator always, classifier never (when `question_id` matches a `session.pending_questions` entry)*. These two were easy to conflate; they're different layers. The recon agent has no inbound port — it doesn't exist between wakes — so every answer still lands as an inbox event and the orchestrator still does its deterministic work: **pending check** (an answer to an already-closed or superseded question is logged and delivered with a `stale` marker, never dropped silently — the user typed information), **option validation** for choice answers, **idempotency** via `action_id`, audit logging, and the wake itself. What's skipped is only the LLM classification step, because answers to `ask_user`/`ask_user_choice` (§3) aren't unsolicited, undirected messages (the case the classifier exists for) — the system posed the question and the destination is fixed: **always the recon agent**, since sub-agents never call `ask_user` directly (they `ask_recon_agent` and PARK, §6); an escalated question is owned and re-dispatched by the recon agent, never handed to a sub-agent thread that no longer exists.

Free-text "other" answers also take the fast path — interpreting them is the recon agent's job (it has the context for why it asked; a generic classifier doesn't). The case that proves this bypass safe is the **mixed-content answer**: "it's debit — oh and ignore the CV50 column entirely." That trailing clause is a suppressive hint, and it still gets notes2 §9 V3's full ceremony, because the safety property lives on the **commit path, not the routing path**: when the recon agent proposes the hint it read out of the answer, the proposal passes the same orchestrator validation (kind classification, suppressive-confirmation exchange, audit events) as a classifier-routed hint would. Routing determines *who interprets*; commit validation determines *what may change state*. That separation is the invariant that makes this — and any future fast path — safe by construction. (It also resolves the apparent tension with "degrade to answering, never acting": that invariant targets *interpretation risk*, and a `question_id`-tagged answer has none for its primary reading — the action scope was pre-declared when the question was asked; only derived side effects re-enter the validated commit path.)

The fast path only fires when the payload actually carries a `question_id` — an unprompted message typed into the open chat rail still goes through full classification.

---

## 3. Recon agent tool list

Agreed set (mediated by the harness like every tool — validate, execute, log):

| Tool | What it does | Notes from discussion |
|---|---|---|
| `get_prepared_data(files)` | Fetches the processed materials for these files: the Sheet Profile if built (preferred — already folds in p1 schema + p2a2 shape/dims + anomaly notes), else the raw p1 (`2_schema.json`, `4_clean.json`) + p2a2 (`case_shape.json`, dims) output if the profile isn't built yet; returns `status: missing` per file if neither exists | **replaces `check_prep`** — fetch-or-report-missing in one call, so the agent can't check-then-forget-to-fetch across two steps |
| `request_prep(files)` | Requests a P1/P2 run for files `get_prepared_data` reported missing | **not** literally the agent firing HTTP: the harness enqueues the pipeline run; completion arrives later as an inbox/log event. Agent proposes, deterministic code executes — P1 is a slow LLM-heavy job that must be queued and tracked, not fire-and-forget from inside a model turn |
| `ask_user(text)` | Open-ended question to the user (any question) | **non-blocking**: posts to chat, registered in `session.pending_questions` with a `question_id`; the agent moves on to other pool work; the answer arrives tagged with that `question_id` → skips the intent classifier entirely, delivered straight to the recon agent as an immediate wake (§2's extended fast path, §6) |
| `ask_user_choice(text, options, allow_other=true)` | Specific/closed question — yes/no/choice, with "other" as free text | generalizes the plan card: Accept/Modify/Decline is a choice question with `allow_other`. Covers plan approval, "does DCARD map to debit?", confirmations. Same `question_id` fast path as `ask_user` — including the "other" free-text option, since interpreting it is the recon agent's job (it has the context for why it asked), not the classifier's |
| `subA_tie(tie_spec, sheets)` | Assign a sub-agent one matching task — which tie, which sheets are involved | fire-and-forget under the findings-log model (§5); the recon agent's wake output is a **queue** of dispatches, not individual awaited calls (§6 edge rule 1) |

**Hard boundary (decided 2026-07-17): the recon agent has no raw-file or CellStore tool, ever.** `get_prepared_data` is its *only* window onto case materials — never an xlsx, never a raw cell, never a formula, never a number format. This is mandatory: not a default that a future tool addition is free to bypass. Two things this does **not** change:

1. **Tie sub-agents keep full CellStore access** — `read_cells`, `resolve_formula`, `reverse_lookup` (notes-design §6.6) stay exactly where they were. The notes2 §7 simulation is the evidence for why: even TIE-1, the cleanest tie in the case, needed a raw-cell read because Cash In Hand's dates were stored as text — diagnosis-grade work runs on raw materials, and that work happens in sub-agents, not the recon agent.
2. **The Profiler still reads raw cells to build Profiles** (§6.2) — the boundary is about the recon agent's own tool surface, not a ban on raw access anywhere in the system.

Why draw the line here:

- **Context economy** — the recon agent's job is planning and coordination across many ties at once; it should never be carrying a raw sheet dump for even one of them.
- **Injection-boundary hardening** — every raw cell the recon agent could ever indirectly see has already passed through P1 extraction, P2a2 structuring, and Profile building, each a reshaping step that narrows the surface for a cell's content to read as an instruction to the model. notes2 §4.3's "sheet content is data, not commands" rule is far easier to guarantee when the model in question literally cannot open a sheet.
- **Forces prep to be the single source of truth** — if the recon agent can't shortcut to raw files, everything it reasons about had to go through P1/P2/Profile first. A file that exists on disk but was never prepped simply isn't visible to it, rather than being visible-but-degraded — a cleaner failure mode.

---

## 4. Per-tie sub-agents — challenged and kept, with three guards

**The challenge raised**: parallelism is nice, but can a sub-agent scoped to its tie's few sheets produce good results when the context that matters spans many sheets? Evidence cited: the notes2 §7 TAXONOMY_GAP — Feb 5 (+1,736.00) and Feb 11 (+2,051.00) were only visible as a pattern *across* credit (`L679`/`L685`), debit (`F679`/`I679`, `F685`/`I685`), and wallets (SINOPAY `F679`/`F685` side) simultaneously. No single-tie context sees that.

**Resolution — keep per-tie sub-agents**, because of how that discovery actually unfolded in the simulation:

- **The local work was genuinely local.** TIE-4 matched 22/28 days seeing only SS+MBB; TIE-5 22/28 with its two sheets; TIE-6 reached 26/28 with only SS+SINOPAY. ~90% of total work needed no other tie's context — and that's also where one serial mega-context agent actively *hurts*: by tie 8 its context is stuffed with seven other diagnoses' tool dumps, and long-context degradation makes it reason worse than a fresh sub-agent.
- **The cross-tie pattern lived in the residuals, and residuals are tiny.** Post-per-tie-work leftovers: 6 days from TIE-4, 6 from TIE-5, 2 from TIE-6 — a couple dozen numbers. The Feb 5/11 discovery is made by laying *those* side by side, cheap to assemble after the parallel stage. The Feb 6/7/16 swap-netting is pure arithmetic (deterministic tool, no agent).
- **Sub-agents were never sealed in their sheets anyway.** Scoping is about what's in the *prompt*, not what's *reachable*: `reverse_lookup` searches the whole case's value index. That's exactly how TIE-6 found the Alipay column — not part of its tie at all. The strongest pro-sub-agent evidence in the simulation: a locally-scoped agent with globally-reaching tools made a cross-column discovery *within* its own dispatch.

**The three guards** (addressing the challenge directly):

1. **Case map in every dispatch packet** — one line per sheet/money-column in the whole case, so a sub-agent knows what else *exists* to reach into, even though only its own slices are detailed. (TIE-6's agent should know SINOPAY has an ALIPAY column before reverse_lookup stumbles on it.)
2. **Structured cross-tie escape hatch** — a sub-agent that can't explain residuals locally returns them as structured residuals (day, amount, direction); it never tries to solve a neighbor's tie from inside its own context.
3. **The cross-tie stage is mandatory, not a fallback** — deterministic netting over all residuals (now automatic, §5), then one joint sub-agent whose packet contains *every* family's residuals + full case map, for whatever correlates. Feb 5/11-class discoveries happen there *by design*.

**Known cost accepted**: hypothesis timing — TIE-5 running concurrently with TIE-4 can't use a hypothesis TIE-4 hasn't finished forming. Largely absorbed by §5 (hypotheses commit the moment they're proposed and in-flight agents pick them up at their next harness turn boundary) and by the mandatory cross-tie stage re-applying everything.

---

## 5. The findings log — blackboard instead of call-and-return

**Problem raised**: if the recon agent waits for all ties to return before forming the next hypothesis, it's slow *and* one giant context later. If sub-agents report back chat-style into the recon agent's context, the context balloons.

**Decision**: sub-agents do not report into anyone's context. Results land in an append-only **findings log**; the recon agent reads the log (cursor-based) when woken. This is the blackboard architecture, and it applies the same externalize-state-from-context principle already used against pure-chat (notes-design §2) to the recon agent itself.

Mechanics:

- **Dispatch is fire-and-forget.** No call-and-return; the dispatching wake ends without waiting.
- **Single writer preserved**: sub-agents do *not* write the log file (ten threads appending to one file resurrects the multi-writer problem). A sub-agent *returns* its structured outcome exactly as before; the **orchestrator commits the digest** to the log. Identical semantics from the recon agent's view.
- **Digest discipline is make-or-break**: entries are a few hundred bytes — verdict, match fraction, residual days, pointer to the full outcome — or the log just becomes context bloat relocated into a file. Heavy material (day grids, call logs) stays in `runs/<id>/3_outcome.json`, pulled by tool only when a wake decides it needs detail.
- **Cursor reads**: the recon agent reads "entries since seq N", never the whole log. History lives in `notes.md`, not in re-reading.

Entry examples (`recon/findings_log.jsonl`):

```jsonl
{"seq":41,"type":"tie_outcome","proposal":"prop-004","verdict":"MATCHED_WITH_EXPLANATIONS",
 "match":"25/28","residuals":[{"day":"2026-02-05","diff":521.00},{"day":"2026-02-11","diff":947.00}],
 "detail":"runs/prop-004/3_outcome.json"}
{"seq":42,"type":"hypothesis_proposed","id":"hyp-alipay-lag","support":"26/28"}
{"seq":43,"type":"question_for_recon","from":"prop-006","q":"is CV50 a tender or a discount voucher?"}
{"seq":57,"type":"residual_correlation","days":["2026-02-05","2026-02-11"],
 "families":["card-credit","card-debit","wallet"],"totals":[1736.00,2051.00]}
```

**Deterministic correlation detection** (the fix for "will the agent notice a pattern spread across wakes?"): relying on the LLM to spot Feb 5/11 by rereading notes works in a demo and silently fails in production. So it's code: every time the orchestrator commits a tie outcome carrying residuals, it auto-runs `net_residuals` (pure arithmetic, free) across all residuals so far; equal-and-opposite pairs (the Feb 6/7/16 swaps) net out automatically, and when a day carries unexplained amounts in ≥2 families it emits a `residual_correlation` entry — **immediate-class** (§6). The recon agent is woken *with the discovery already made*; its job is deciding what to do about it (joint sub-agent vs human question). notes2 §3 applied again: pattern detection is arithmetic → code; judgment → LLM.

**Hypothesis flow without barriers**: `hypothesis_proposed` commits the moment the orchestrator validates it (immediate wake for the recon agent's awareness); sub-agents already check the hypothesis store at harness turn boundaries, so *in-flight* agents pick a new hypothesis up mid-run. Waves stop being synchronization points entirely — the cross-tie stage becomes the recon agent noticing at a wake that families are terminal and correlations exist, then assembling the joint dispatch.

---

## 6. Sub-agent questions — PARK, don't block

**Options considered** for `ask_recon_agent(question)` from inside a sub-agent:
- (a) hold the thread and wait for the answer — simple, but the answer might require the recon agent to ask the *human*, which can take hours; a worker slot and a half-spent budget sit pinned under an open question.
- (b) return a `PARKED` outcome carrying the question, free the slot, get re-dispatched with the answer attached.

**Decision: (b) PARKED.** Costs a re-dispatch (packet assembly again — cheap, replayable); buys slot liberation and clean budget accounting. Same routing regardless of whether the answer comes from the recon agent's own knowledge or escalates to the user: park → `question_for_recon` log entry → immediate wake → recon agent answers (re-dispatch with answer) or `ask_user` (answer arrives as inbox event → immediate wake → re-dispatch). The sub-agent's slot is free the whole time.

`PARKED` joins the outcome verdict vocabulary (notes-design §8.5).

### 6b. Where questions and answers are recorded

No new file — the Q&A threads through the existing records, each holding the piece it's responsible for. **`session.pending_questions` is the live registry** (the one place that knows what's open); **one new findings-log entry type, `user_answer`, keeps the findings log the recon agent's single read stream** — without it, answers would be the only event type living outside the log, creating a second place to look.

On ask (`ask_user` / `ask_user_choice` during a wake):

- `session.json.pending_questions[]` ← `{question_id, kind: open|choice, text, options?, allow_other?, origin, status: "pending", asked_seq}` — `origin` links the parked proposal + its `question_for_recon` findings seq when escalated on a sub-agent's behalf
- `chat.jsonl` ← the rendered question card (what the user sees and answers)
- `audit_log.jsonl` ← `question_asked`

On answer (inbox event carrying `question_id`, §2 fast path):

- `events_inbox.jsonl` ← raw answer, pre-validation (as all events)
- `audit_log.jsonl` ← `question_answered`, actor `human:<event_id>`, with `stale: true` when the pending check finds the question closed/superseded (logged and delivered, never silently dropped)
- `session.json.pending_questions[q]` ← `status: "answered"`, answer inline: `{choice|text, event_id, answered_seq, stale}`
- `chat.jsonl` ← the user's turn (question_id on the row)
- `findings_log.jsonl` ← **`user_answer` digest entry** → immediate wake (human action, per §7)

Downstream of the wake: a re-dispatched parked sub-agent receives the answer *inside its dispatch packet* (persisted in that run's `1_dispatch.json`, so the re-dispatch replays with the answer included); durable knowledge distills into `notes.md`; a standing rule becomes a hint proposal through the commit path (V3 ceremony). Every hop carries a ref to the previous one — question_id ↔ findings seqs ↔ event_id — so "why did this tie treat CV50 as non-revenue?" is answerable by walking refs backward from the dispatch packet to the human's own words in chat.

---

## 7. Recon agent wake policy

**What a wake is**: the recon agent doesn't exist between wakes — no thread, no context. The orchestrator holds a cursor over the findings log. A wake = one bounded LLM run assembled by the orchestrator: input = log tail since cursor + session digest + `notes.md`; output = actions (dispatch queue, hypothesis commits, answers to parked questions, questions to the human, notes update). Then it's gone. The design decision is purely which events trigger that run.

**Options walked** (recorded for the reasoning, not just the verdict):

1. *Wake only at pool-empty* — cheapest (~2 runs/session); rejected: hypotheses commit too late to help anyone, parked questions block for the whole session. (The original problem.)
2. *Wake per log entry* — most responsive; rejected: 30–50 wakes/session, most concluding "nothing to do"; thrashes when five sub-agents finish within a minute.
3. *Uniform debounce (K entries / T seconds)* — good balance, one knob pair; rejected because uniform is wrong: a blocking `question_for_recon` waits the same T as a routine "matched 28/28".
4. *Priority classes* — immediate / debounced / never-wakes. Accepted as the frame.
5. *Option 4 + heartbeat* — offered; heartbeat dropped in favor of a deterministic plumbing timeout (edge rule 3).

**Decision: option 4, modified — no debounced middle class.** Immediate class as designed; everything else waits for **batch done**. The debounce discussion resolved that batch size controls neither wake-context size (digests keep any batch read at ~KBs; the wake *decides*, it never re-analyzes — deep analysis is in sub-agents, endgame analysis gets its own dedicated dispatch) nor cross-wake continuity (`notes.md` carries the standing picture regardless of arrival granularity) — so nothing time-sensitive rides on tie-outcome wakes once correlations are computed by code, and the K/T knobs can be deleted.

| Trigger | Behavior |
|---|---|
| `question_for_recon` (parked sub-agent) | **wake now** |
| `hypothesis_proposed` | **wake now** |
| `residual_correlation` (auto-emitted by code, §5) | **wake now** |
| human action (inbox event: answer, hint, plan edit, confirm/reject) | **wake now** |
| `BUDGET_EXHAUSTED` outcome (incl. forced timeout outcomes, edge rule 3) | **wake now** |
| **batch done** — every dispatched proposal in the current batch terminal | **wake** |
| pool empty (endgame — cross-tie assembly, escalations, notes consolidation) | **wake** (batch-done for the final batch) |
| `tie_outcome`, findings, progress/narration lines | **never wake on their own** — read whenever a wake happens |

A 9-tie session runs the recon agent roughly 4–6 times: plan wake → batch-done wake(s) → a few immediate wakes → endgame wake.

**Three edge rules that make it airtight:**

1. **Slot refill must not need a wake.** The batch is the whole ready queue the recon agent decided at its last wake; the orchestrator auto-fills freed worker slots (cap 4) from that queue deterministically. Otherwise "wait for batch done" deadlocks at cap-size. Hence: the recon agent's wake output is a *queue*, not individual dispatches.
2. **PARKED counts as terminal for batch-done.** The park already fired its immediate wake; batch-done means "nothing is running", not "everything succeeded" — otherwise one open human question stalls the batch-done wake indefinitely. The batch-done wake sees parked entries in its digest read and plans around them.
3. **Stuck dispatches: deterministic timeout, not heartbeat wakes.** Per-dispatch wall-clock timeout (~10 min) at the orchestrator: kill → requeue once → then force a `BUDGET_EXHAUSTED`-style outcome, which is immediate-class, so pathology still surfaces promptly. The safety net moves from wake policy (LLM cost) into plumbing (free).

**Guardrails carried over from the discussion** (apply regardless of trigger):

- **Never two recon-agent runs concurrently.** Triggers firing during a run coalesce into one follow-up wake after it finishes. One reasoning thread → decisions have a total order — single-writer discipline applied to thinking.
- **Immediate ≠ one run per event.** "Immediate" means *don't wait*, not *don't batch*: three hypotheses landing during a run produce exactly one follow-up wake reading all three.

**Consequence accepted with eyes open**: no mid-batch adaptive scheduling. If tie 2's outcome would ideally reshape ties 5–9, the recon agent won't see it until batch done — *unless* it mattered enough to be a hypothesis or a correlation, which fire immediate and allow a queue reshuffle then. Right bias: the events that justify re-planning are exactly the ones classified immediate.

---

## 7b. The subA harness — loop, gate, packet, memory, tools

Spec for the tie sub-agent's runtime (decided 2026-07-18). Ports p4's `recon/harness.py` + `recon/agent.py` pattern (mediated tool loop, output validation, turn caps, 5-file run persistence), with the changes below.

### Loop shape: bounded mediated tool-use loop + a deterministic outcome gate (no LLM reviewer)

Genus: the p4 Sub-R harness (`recon/harness.py`) pattern — **one LLM role inside a code loop that controls everything entering and leaving it**. Deliberately NOT plan-then-execute, NOT generator-critic (the critic is mechanical and runs once at exit, not iteratively), NOT ReAct-with-reflection. Harness responsibilities: build turn 1 from the Assembler packet, mediate every tool call (validate args → budget check → execute → log), inject newly-activated hypotheses at turn boundaries (how an in-flight subA picks up a parallel subA's discovery, §5), enforce caps, run the gate, persist. The model never touches anything directly.

```
run_subA(packet):
    # ---- turn 0: deterministic pre-work, no LLM ----
    hyp_results = [run h.test_spec against packet.task.tie
                   for h in active hypotheses whose scope overlaps]
    context = turn1(packet, hyp_results)
    bounced = False

    for turn in 1 .. 12:                          # max_turns
        response = llm(context)

        if response is a FINAL OUTCOME:
            errors = gate(response)               # the mechanical reviewer:
                                                  #  1 schema (ports harness.validate_output)
                                                  #  2 evidence — claims cite tools actually called
                                                  #  3 RE-EXECUTION — re-run the outcome's tie spec
                                                  #    through verify_tie; reported numbers must
                                                  #    reproduce exactly; per-day explanations must
                                                  #    match test_hypothesis results the harness logged
            if not errors:        → EXIT 1: outcome accepted, persist, return
            if bounced:           → EXIT 2: forced INVALID_OUTCOME
            context += errors; bounced = True; continue     # exactly ONE repair bounce

        for call in response.tool_calls:
            if call is ask_recon_agent:
                                  → EXIT 3: PARKED (question + state digest), slot freed
            result = mediate(call)                # arg validation, budget check, execute, log
            context += result
            if budgets exhausted: → EXIT 4: forced BUDGET_EXHAUSTED (partial call_log attached)

        context += hypotheses activated since last turn      # turn-boundary refresh

    → EXIT 5: turn cap → forced BUDGET_EXHAUSTED

# outside the loop entirely:
    → EXIT 6: orchestrator wall-clock timeout (~10 min) kills the thread and forges
              the timeout outcome itself (§7 edge rule 3)
```

**Loop until what point: one of six exits; only Exit 1 is success.**

| # | Exit | Who decides | Outcome class |
|---|---|---|---|
| 1 | outcome passes gate | gate (code) | the verdict itself (MATCHED, TAXONOMY_GAP, …) |
| 2 | gate failed twice | gate (code) | `INVALID_OUTCOME` → immediate wake |
| 3 | `ask_recon_agent` called | model (via tool) | `PARKED` → immediate wake |
| 4 | tool/lookup budget spent | harness (code) | `BUDGET_EXHAUSTED` → immediate wake |
| 5 | turn cap (12) hit | harness (code) | `BUDGET_EXHAUSTED` |
| 6 | wall-clock timeout | orchestrator (code) | timeout outcome, forged externally |

Two deliberate properties: (a) **the model can never end the run on its own terms except by parking** — its "final answer" is a request the gate can refuse; (b) **the gate is not an iterative refinement partner** — one repair bounce, then out. If an outcome fails re-execution twice, the sub-agent is confused about arithmetic, and further self-revision produces plausible-looking wrongness, not correctness. Fail fast; every non-success exit is immediate-class, so the recon agent decides the response (re-dispatch with better guidance, split the tie, escalate).

Why no LLM reviewer in the base loop: verdicts are re-executable (code checks them exactly), and narratives — the only thing an LLM could judge — never gate state changes. notes2 §3 applied. An adversarial LLM verifier remains a possible later add-on for high-stakes confirmations, not part of the base.

After any exit: persist `runs/<proposal_id>/` (1_dispatch, 2_transcript, 2.1/2.2 llm io, 3_outcome) → orchestrator commits the digest to the findings log.

State-protection note: even a bad outcome that somehow passed the gate cannot mutate state — outcomes only become digests in the findings log; pool→confirmed transitions still require the human/commit path. The gate protects *quality*; the commit path protects *state*.

### Dispatch packet: task (recon-agent-authored) vs context (Assembler-attached)

The `subA_tie` tool args ARE the recon agent's instruction — the `task` block. The Assembler wraps it mechanically; the recon agent never assembles context by hand (a hurried recon agent must not be able to dispatch an under-informed subA):

```json
{
  "proposal_id": "prop-006", "attempt": 2,
  "task": {
    "objective": "verify_and_diagnose | cross_tie_resolve",
    "tie": {"relationship_type": "…", "lhs": "<side-spec>", "rhs": "<side-spec>",
             "align_on": ["period"], "grain": "day", "tolerance_policy": "exact"},
    "sheets": ["Sales Summary/Sheet1", "SINOPAY MERCHANT STATEMENT"],
    "guidance": "watch for tender swaps with MYDEBIT on divergent days",
    "answers": [{"question_id": "q-07", "text": "staff meal vouchers, not revenue"}]
  },
  "context": {
    "profile_slices": "…", "case_map": "…",
    "hypotheses": [{"id": "hyp-alipay-lag", "statement": "…", "support": "26/28"}],
    "hypothesis_test_results": ["…"],
    "hints_in_scope": ["…"],
    "prior_attempt": {"park_reason": "…", "call_log_digest": "…"}
  },
  "budgets": {"turns": 12, "tool_calls": 10, "reverse_lookups": 3}
}
```

Division of labor: recon agent decides *what and why* (tie, grain, guidance, which answers to attach on re-dispatch); Assembler guarantees *completeness and scope* (right profile slices, case map per §4 guard 1, current hypotheses + harness-run test results, hints, prior-attempt digest for PARK continuity).

**Why an Assembler at all — why not "straight assign"?** Demystified: from the recon agent's view it *is* a straight assign — one normal tool call. The Assembler is not an agent and has no judgment; it's the ~200 lines of deterministic code that turn the tool args into the sub-agent's first prompt. Every system that spawns sub-agents has this code (a coding agent's task tool silently prepends system prompt, tool schemas, and environment; RAG pipelines call the step "context assembly"); it's usually invisible — ours is named because it carries real rules. The alternative — the recon agent authoring the full context inside its tool args — fails four ways:

1. **It doesn't have the material.** The recon agent is banned from raw files (§3) and holds only digests; and the hypothesis *test results* don't exist until the harness runs them at turn 0, after dispatch. A complete packet is physically impossible for it to write.
2. **LLMs are bad copy machines.** A model reproducing a profile slice truncates, paraphrases, and occasionally hallucinates a column letter — paying output tokens to do worse than `dict.update()`.
3. **Rules must be unforgettable.** "Every dispatch includes the case map" (§4 guard 1) enforced in a prompt dies the first time the model is hurried; enforced in the packet-builder function, it cannot be skipped. What a subA *can't* see (scope) is likewise only enforceable at a code chokepoint.
4. **Decision time ≠ launch time.** The recon agent queues 9 dispatches at one wake; slots free over the following minutes; a hypothesis committed at minute 3 must reach the dispatch launching at minute 5. Packets are assembled **at launch**, when the recon agent is no longer running — only code is present then.

Plus reproducibility for free: the assembled packet persists as `1_dispatch.json`, so every dispatch is byte-for-byte replayable. Mental model: the recon agent writes a *work order*; the Assembler is the dispatcher who staples the map, the safety sheet, and today's bulletins to it before handing it to the crew. (Reading: 12-Factor Agents, Factor 3 "Own your context window"; Anthropic's multi-agent research system post on task-description hand-offs; Manus context-engineering post.)

### Memory: within-run yes, across-run no

Within a dispatch, the transcript is the working memory (persisted to `runs/<id>/2_transcript.json` for audit; never re-fed later). Across dispatches: nothing private — re-dispatch continuity comes from the packet (`prior_attempt` + `answers`), and everything durable exits as structured output (hypothesis proposals, findings, residuals). Its discoveries *are* remembered — but in shared, code-validated stores rather than a private file, because a private notes file would have hidden the Alipay-lag discovery from every other tie. Operational reasons unchanged: killable/re-dispatchable at any moment; no second writer.

### subA tool set (closed list, distinct from the recon agent's §3 list)

| Tool | Bound |
|---|---|
| `get_profile(file, tab)` | free |
| `read_cells(file, tab, range, include)` | ≤500 cells/call — the raw access the recon agent is forbidden (§3 hard boundary); diagnosis-grade work lives here |
| `resolve_formula(file, tab, addr, depth)` | depth ≤5 |
| `reverse_lookup(value, anchor, window, scope)` | ≤3/dispatch, ±35d window (notes2 V2) |
| `verify_tie(spec)` | day grain forced when both sides carry day axes (notes2 V1) |
| `test_hypothesis(id, days)` | deterministic, cheap |
| `propose_hypothesis(spec)` | pending until orchestrator validates+commits |
| `emit_finding(severity, target, desc)` | dedup-keyed |
| `ask_recon_agent(question)` | **ends the run** — PARKED outcome, slot freed (§6) |
| `budget_status()` | free |

Explicitly NOT available: `ask_user` (the recon agent owns the human channel), `subA_tie` (no recursive spawning), `net_residuals` (cross-tie by definition — only the **cross-tie subA variant** gets it, whose packet carries `objective: cross_tie_resolve` + every family's residuals + full case map), any write tool. Raw access is CellStore-scoped to the case's selected files: global reach *within* the case (how reverse_lookup finds an Alipay column outside its own tie), nothing outside it.

---

## 7c. App structure (decided 2026-07-18)

Header-level parts; **subfolders classified by pipeline stage** (pN); LLM-facing files named prefix-first.

**Pipeline vocabulary — renumbered and locked**: p1 extraction · p2 case-prep · **p3 reconciliation · p4 categorization — always.** (Encodes notes2 §1's thesis — categorization is a byproduct of reconciliation — into the folder names.)

**Naming rule**: `agent_*` = session-time actor (wake/turn model, conversation, or dispatch lifecycle inside a recon session); `suba_*` = dispatched worker; prefix first, then what it is — `agent_recon`, `agent_chat`, `agent_intent`, `suba_tie`, `suba_crosstie`.

**Boundary rule (revised)**: `agents/` holds session-time actors; `services/` holds capabilities — invoked, do the job, return — **even when a capability internally uses LLM calls as a batch step**. Hence p1/p2 live *entirely* in `services/`, none of them in `agents/` (p1's per-sheet extraction calls are batch capability, not session actor). The earlier "unit-testable without an LLM" test remains the right instinct for p3's internals (verifier, residuals, stores are all LLM-free by design) but the folder boundary is actor-vs-capability.

```
frontend/
backend/
  agents/
    orchestrator.py  harness.py  assembler.py             # RUNTIME — stage-agnostic, one copy;
                                                          #   hosts p3 and (later) p4 agents alike
    p3-reconciliation/                                     # DEFINITIONS only: prompts, tool lists,
      agent_recon.py   agent_chat.py  agent_intent.py     #   gate check-lists, packet recipes,
      suba_tie.py      suba_crosstie.py                   #   wake-trigger table (§7) as config
    p4-categorization/                                     # deferred; definitions will slot in here
  services/
    p1-extraction/        # entire existing p1 process, moved as-is
    p2-case-prep/         # entire p2a/p2a2, moved as-is; hash-keyed prep ledger lives here
    p3-reconciliation/
      cellstore.py  verifier.py  residuals.py  profiler_scan.py
      session_store.py  findings_log.py  memory_store.py
    p4-categorization/    # deferred (JE builder etc.)
  contracts/              # shared schemas: dispatch packet, outcome, findings-log entries,
                          # session, event envelope — one importable home so the three parts
                          # can't drift; also where orchestrator-side validation lives
  platform-api/           # the frontend's HTTP door + process lifecycle (spawn orchestrator,
                          # enqueue prep) + inbox appends + read routes. Grows from client-api.
cases/  clients/          # the shared state trees — the REAL backend↔backend glue
```

**Tripwire — no backend-to-backend HTTP, ever**: platform-api and the orchestrator never call each other; they meet at files (`events_inbox.jsonl` in, snapshots out). That is load-bearing (single-writer, durability, crash replay — notes2 §9 V8). If platform-api ever grows an endpoint the orchestrator calls or serves, the design has regressed. "platform-api gels the parts together" means: frontend↔backend HTTP + process management — the backend↔backend glue is `contracts/` + the case/client file trees.

**Placement notes (revised same day)**: the orchestrator/harness/assembler are the **runtime** and sit at `agents/` root, not under any pN — they're stage-agnostic hosting machinery that will run p4's agents on the same loop; pN subfolders hold *definitions only*. Discipline this enforces: **mechanism as code, policy as data** — stage-specific policy (the §7 wake-trigger table, gate check-lists, packet recipes) enters the runtime as configuration/registration from the definitions, never as `if stage == …` branches inside runtime files. Hoisted now rather than at p4-time because extraction-after-coupling is the expensive order; guarded against over-generalization by not abstracting anything speculatively — the runtime is generic only where it already is (drain, dispatch, mediate, persist), and anything uncertain stays in the p3 definitions until p4 actually demands sharing.

**Migration + the renumbering landmine**: the new vocabulary is the *reverse* of the existing repo (`backend/p3-categorization/`, `backend/p4-reconciliation/`, and per-case `cases/<id>/p3|p4/` artifact dirs all carry the old meaning). The flip must be **one atomic move** — old `p4-reconciliation/recon/` lifts into `services/p3-reconciliation/` (ties→verifier, models→contracts) + `agents/p3-reconciliation/` (harness/agent patterns) per §8's checklist; old `p3-categorization` archives (off the critical path, notes2 §2); `client-api` grows into `platform-api` (already FastAPI over case dirs); historical cases keep their old artifact dir names read-only (or get a platform-api mapping shim). The two numberings must never coexist in live code paths.

---

## 8. What this amends in notes-design.md (checklist for the merge)

- §5.2/§6.5 dispatch semantics: call-and-return → fire-and-forget + findings-log commit; `PARKED` and `INVALID_OUTCOME` verdicts added to §8.5; subA harness spec (§7b above) replaces §5.2's sketch — adds the deterministic outcome gate with re-execution check, the task/context packet split, and turn-boundary hypothesis refresh.
- §5.1 orchestrator loop: gains findings-log commits, auto `net_residuals` on residual-bearing outcomes, wake-trigger evaluation, per-dispatch timeouts, deterministic slot refill from the standing queue.
- New: recon agent as event-driven decider (wake model, §7 above) — replaces the implicit "matching agent proposes then waits" turn shape.
- §6.9 intent router moves from chat controller to orchestrator proper (§2 above).
- §6.6 tool registry: add `get_prepared_data`, `request_prep`, `ask_user`, `ask_user_choice`, `subA_tie` (recon-agent tools — distinct from the *sub-agent* tool set, and the recon agent's set is now a **closed, raw-file-free** list per §3's hard boundary); add `ask_recon_agent` to the sub-agent set.
- §6.8 memory: add `notes.md` + `notes_history.jsonl` (narrative layer); executable-memory rules unchanged.
- §7 waves: demoted from scheduling phases to emergent behavior of the wake policy + mandatory cross-tie stage.
- §8 schemas: add `findings_log.jsonl` entry types (`tie_outcome` digest, `hypothesis_proposed`, `question_for_recon`, `residual_correlation`, `user_answer`), `notes_history.jsonl`, `session.pending_questions` registry (§6b), dispatch-packet case-map + answer-attachment fields.
