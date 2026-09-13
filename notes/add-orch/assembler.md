## Assembler

How a `Reference` becomes a record. `database.md` defines **what** a Reference is; this doc defines
**resolution** — who turns one into data, when, and where the result is allowed to land.

**Scope discipline:**

- **This doc** — resolution. The registry, the binding modes, the boundary register.
- `database.md` — the `Reference` type itself and the `ref_type` table. **Facts live there.**
- `orch-memory.md` · `tools.md` — surfaces that *consume* resolution; they reference this doc, never restate it.
- `reAct.md` — the loops. `R-36` and `R-43` are instances of this doc's rule, not separate rules.
- `dashboard.md` — `P-01` (nothing mints `file_id`) blocks `column` / `cell` resolution.

> **Legend.** ✅ = decided · 🚩 = open. Flags `R-53` `R-54` `R-55` keep their original ids from when
> this content lived in `reAct.md § 2.2`, so existing references still resolve. Index at the end.

---

### Governing principle ✅

> **A message carries references. Code resolves them.**

Two halves, and both are load-bearing. *References, not payloads* gives every fact one home.
*Code, not the model* keeps an LLM out of the transcription path — it may emit **new prose** or **a
reference it read**, never a copy of a record's contents.

`R-36` (the trigger carries `turn-042`) and `R-43` (the dispatch carries `recon_id`) are this rule at
two boundaries. Stating it once is what makes the remaining boundaries checkable instead of
case-by-case.

---

### Navigation & placement rules

| Layer                  | What it is                                              | Belongs here when…                                            |
| ---------------------- | ------------------------------------------------------- | -------------------------------------------------------------- |
| **1 — Registry**       | `resolve(ref) -> record`, one entry per `ref_type`      | it is **mechanical** — the same for every caller               |
| **2 — Binding mode**   | PUSH / PULL — *who* resolves, and *when*                | it varies by **boundary**, and is forced by what consumes it   |
| **3 — Assemblers**     | per-boundary shape: what to include, budget, packaging  | it is **policy** — a packet and a reply need different shapes  |
| **Register**           | every boundary, its mode, and whether it conforms       | it is a **conformance fact**, not a design decision            |

**Placing something new — ask in order:**

1. Does it turn one `ref_type` into a record, identically for everyone? → **Layer 1**.
2. Does it decide *who* resolves and *when*? → **Layer 2**, and the answer is forced (see § 2).
3. Does it decide *what to include* for one consumer? → **Layer 3**, one per boundary.
4. Is it a fact about the case? → `database.md`. Nothing here holds case data.

**Cross-cutting rules:**

- **One registry, many assemblers.** Layer 1 is universal or the closure test (§ 1) is impossible.
  Layer 3 is per-boundary or every consumer gets the wrong shape.
- **Resolve at launch, not at decision.** A queue is decided at one wake; slots free over minutes.
  Binding late is what lets a packet fold in a hypothesis committed after the wake ended.
- **Views may copy; messages and stored records may not.** The test is § 3.
- **Resolved payloads land at the tail, never in hot context.** § 4.

---

## 1 · Layer 1 — the resolver registry

🚩 **`R-53` — one `resolve(ref, for_entity) -> record` per `ref_type`, plus `resolve_many(refs)`.** Keyed by the
`ref_type` table in `database.md`. It must be universal, because it is the only thing that makes the
closure test possible — you cannot check that every id has a home against twenty scattered lookups.

**The closure test, and the three things it currently catches.** Run in CI, asserted against
`database.md` — never against whatever the code happens to do:

| # | Finding | Why it is a real defect |
| - | ------- | ----------------------- |
| 1 | **`gap` · `objective` · `task` resolve into `orch_state.json`, which is not registered in `database.md`** | Three ref_types in the canonical table whose housing artifact is not in the artifact index. This is the `q-NN` bug alive today — `orch-memory.md` `M-01` is its fix, and it is a dependency, not bookkeeping |
| 2 | **`cell` is quarantined** — Bucket 1, and the orch has no tool for it by construction | Resolution is **entity-scoped**, not global |
| 3 | **`date` · `tender` · `measure` are values, not records** | `2026-02-05`, `VISA`, `clearing.card.visa`. There is nothing to fetch |

✅ **Finding 1 — resolved.** `orch_state` / `orch_state_accrued` are registered in `database.md` B4
(`orch-memory.md` `M-01`). `gap`, `objective` and `task` resolve **through A2**, which is append-only,
not through A1, which is overwritten each round; `M-15`'s fold reconstructs the full record. They stay
records inside `orch_state` rather than becoming artifacts of their own — a gap is one thread's way of
carving up one query, and a later thread decomposes differently, so case-scoping them would be wrong.
The one place that reached across scopes is fixed separately: `questions.json.blocks[]` no longer
points at a `gap`.

✅ **Finding 2 — resolved: the signature is `resolve(ref, for_entity)`.** The quarantine is real —
`tools.md` states raw Bucket 1 access is *"unreachable by the orch — no tool, no exception"*, and that
is what stops the orch fabricating a number from raw data. A single global resolver with a `cell`
entry would breach it through the very mechanism meant to make references safe. Passing the caller
makes the quarantine a **property of the table** instead of a rule someone must remember not to break:
`cell` resolves for subA and refuses for the orch.

✅ **Finding 3 — resolved: the table splits into References and Tags.**

| Section | Semantics | Closure test |
| ------- | --------- | ------------ |
| **Reference** — `recon`, `question`, `transaction`, `working-note`, `task`, … | points at a **record** | must have a resolver |
| **Tag** — `date`, `tender`, `measure` | a **typed value**; resolves to itself | exempt |

Same `{ref_type, ref_id}` shape either way, so nothing downstream changes. What changes is that the
closure test becomes meaningful — forcing a resolver for `date` would be theatre that makes the test
pass vacuously.

---

## 2 · Layer 2 — binding mode

**The instinct is "an assembler per entity". That is wrong in both directions:** a single universal
`assemble()` blows every context budget, because a subA packet and a user reply need utterly different
shapes; one per entity gives no place to check anything. Split by what actually varies — Layer 1 is
mechanical and universal, Layer 3 is policy and per-boundary, and *who resolves* is neither. It is
forced:

| Mode | Who resolves | When | Correct when the consumer is |
| ---- | ------------ | ---- | ---------------------------- |
| **PULL** | the consumer, on demand, through read tools | as it decides it needs the record | an **LLM loop with a read budget** that can decide what it needs |
| **PUSH** | the sender's assembler, into a packet | at **launch** | a **pure function** that cannot fetch anything |

✅ **`R-54` — mode is a property of the consumer, not a choice.** A reasoning loop pulls; a pure
function is pushed to. There is no boundary where both would be correct, which is what makes this a
**rule** rather than a convention: you do not argue it per boundary, you read it off the consumer.

The test, in one line: **can the consumer fetch?** If yes it must, because only it knows what it
needs. If no, everything must arrive in the packet. Nothing else is consulted — not size, not
convenience, not who happens to have the data in hand.

Two consequences that make it worth stating as a rule:

- **It removes work rather than adding it.** Applied to the three boundaries, it shows `R-43` needs no
  assembler at all (agent-recon is a loop, so it pulls through tools it already has), and that the one
  real PUSH boundary already has its assembler (`assembler.py`). An earlier draft proposed building
  three; the rule says build zero.
- **It says where a new boundary goes without a discussion.** Anything added later is classified by
  what sits on the receiving end, which is a fact about the code, not a preference.

**Read against what exists, the finding is that the architecture is already right.** PULL at the orch
*is* `tools.md § 2` — the read tools are the resolver layer, and `orch_state.json → fetched[]` is its
ledger. PUSH at subA *is* `assembler.py::assemble_tie_packet`, which already argues for launch-time
binding in its own module docstring. Neither needs inventing. What is missing is the registry
underneath them and one correctly-classified boundary.

---

## 3 · What may hold a copy — the view test

Denormalisation is not always wrong. One question decides every case:

> **Is this thing recomputed from its source every time it is read?**
> **Yes** → it may hold a copy. It is a **view**, and it cannot drift.
> **No** → it is a **message** or a **stored record**. It holds a `Reference` and nothing else.

✅ **This is why `orch_findings_log` may carry a headline and `findings.jsonl` may not.** `orch-memory.md`
`M-22` establishes `orch_findings_log` as a query nobody writes to, so its `headline`
(`run`, `exit`, `batches`) is regenerated from `file_relationship.runs` on every read. The same
fields written into a stored `findings.jsonl` are a second home that can disagree with the first.

**Views, exempt by this test:** `orch_findings_log` entries · `case_overview()` counts ·
`orch_submitTo_user_assembler_details.data` · `chat_compaction` *(only because it is re-derived from
`turns.jsonl`; see the register for where that breaks down)*.

---

## 4 · Where a resolved payload may land ✅

**At the tail, as a tool result. Never in hot context.**

`tools.md` states the reason as *"schemas are hot, payloads are not"*: the `tools` array is the first
prompt-cache block, so anything resolved *into* the hot render sits above the cache breakpoint and
invalidates the whole prefix on every case edit. A tool result lands at the tail — one cache write, no
invalidation.

This is the constraint that makes PULL affordable at all, so it belongs with the resolution rule
rather than only in the tool catalogue.

---

## 5 · Boundary register

Every place a reference crosses a boundary, its mode, and whether it conforms.

| Boundary | Mode | Resolver | Status |
| -------- | ---- | -------- | ------ |
| user → orch | PULL | read tool on `turns.jsonl` | ✅ `R-36` — trigger carries `turn-042` |
| orch → database | PULL | `tools.md § 2` + `fetched[]` ledger | ✅ built |
| orch → agent-recon | PULL | agent-recon's own read tools | ✅ `tasks[].relationship_ids` |
| agent-recon → subA | PUSH | `assembler.py::assemble_tie_packet` | 🚩 partial — see `R-55` |
| orch → user | PUSH | `orch_submitTo_user.references[]` + `orch_submitTo_user_assembler_details` | ✅ designed (`database.md` B6) |

### 5.1 · Non-conformance — where the rule is currently broken

| # | Where | Copied | Its one home |
| - | ----- | ------ | ------------ |
| 1 | `subA_recon(answers: [{question_id, text}])` — `agent_recon.py:213` | the **human's answer text**, retyped by the LLM | `questions.json` `answer.text` |
| 2 | `amend_plan` op `resolve_exception`, `note` — `agent_recon.py:206` | *"the human's resolution text"* | `questions.json` `answer.text` |
| 3 | `orch_gate.manifest…require_user_action[].question` | full question text, beside `question_id` | `questions.json` |
| 4 | `orch_gate.manifest…remaining_require_user_action[].description` | the gap description | `orch_plan[].description` |
| 5 | `tasks[].dispatch` — `orch-memory.md` A1 | guidance prose, and **no `recon_id` field exists at all** | `recon_data` / `recon_plan` |
| 6 | `findings.jsonl` rows — `recon_runtime.py:661-666` | `verdict`, `match`, `residuals`, `explained` **stored** | `recon_data.results[]` (B2) |
| 7 | `chat_compaction.facts` — `database.md` B4 | `"VISA Feb total = 17703.1 (tg-001)"` — the number, in prose | `transaction_group` |
| 8 | `chat_compaction.decisions` — `database.md` B4 | `"user confirmed Feb 5 was a fire-drill day"` | `append_note_accrued` |

**#1 and #2 are a different severity from the rest.** Every other row is a staleness risk; these two
put an LLM in the path of *the human's own words*. The model reads the answer from context and retypes
it into a tool call, so a paraphrase becomes what a tie is then verified against — the same class as
the numeric hallucination the subA quarantine exists to prevent (`reAct.md` R-20), one field over.

✅ **#3 / #4 resolved** — the live `orch_gate` manifest now carries ids only, matching the archived
copy in `orch_state_accrued`, which already got it right. One structure, one shape.

✅ **#5 — `R-43` resolved.** `tasks[]` now carries `relationship_ids` as a Reference list (`orch-memory.md` A1).
Previously: Not "carries a copy" — the task has `gap_id` and `result_ref` but **no field
naming the relationship it is about**. The id is absent, not ignored.

🚩 **#6 is migration debt, not a design question.** It looks like a doc↔code disagreement — `M-08`
says `orch_findings_log` is *"a view, not a store"*, and the code keeps a denormalised `findings.jsonl` —
but the store it denormalises (`work/tie/*.json`) is itself superseded: `database.md` B2 states
`recon_data` *"Replaces `ties.jsonl` + `work/tie/*.json`"*. So there is nothing to decide. Once the
outcome's home is `recon_data.results[]`, `orch_findings_log` is a view over it by construction and the
second store has no reason to exist.

✅ **#7 / #8 — resolved. `chat_compaction` is re-derived from `turns.jsonl`, not from the fact's home.** So a
corrected `tg-001` leaves the compaction asserting the old number. It passes § 3's test only against
the wrong source. **Fix: regenerate by resolving `tg-001`, not by copying the number forward.** Do not
strip the value — compaction is a view, the inline number saves the orch a fetch during orientation,
and the ref is already sitting next to it.

### 5.2 · Why #1 and #2 are a type, not a gate

✅ **`R-55` — resolution is code's job, everywhere.** An LLM emits **new prose** (a hypothesis,
guidance, reply text) or **a reference it read from context**. Never a record's contents.

The obvious objection is *"the `suba-recon-gate` should catch a bad answer."* It cannot, and the
reason is structural: **every gate we have is an output oracle** (`reAct.md § 13`). Its re-execution
check re-runs the arithmetic and diffs it against the claimed numbers; a paraphrased answer changes
*what the worker was told to look for*, so the arithmetic it then does is internally consistent and
re-execution passes on numbers that answer the wrong question. Garbage-in is invisible to a check on
output self-consistency — and that stays true after `R-56` switches re-execution on.

The only programmatic check on a copied answer is an exact string match against `questions.json` —
which is **the same guarantee as passing `answer_id`, with more machinery and a failure mode of its
own.** So this is not gate-vs-no-gate: `answer_id` **is** the gate, expressed as a type instead of a
check. Prefer the type; it cannot be forgotten at one call site and there is nothing to keep in sync.

**The fix is not "stop pushing."** PUSH is correct at that boundary — subA is a pure function. The bug
is that agent-recon resolves `question_id → text` in its own head and pushes the result, when
`assemble_tie_packet` should take `answer_ids` and resolve them. Move the resolution from the model
into the assembler that already exists.

---

## 6 · What it costs

Every row above trades an inline payload for a lookup, so this is worth stating before committing.

- **Latency — near zero, and mostly already paid.** PULL resolutions at the orch are not *new* reads:
  the orch system prompt already requires *"you answer only from records you have fetched"*, and
  `fetched[]` ledgers them. The registry puts a table behind reads that already happen. PUSH
  resolutions are local reads at launch, and under `reAct.md` `R-50` they sit in ADMIT/EXECUTE, which
  is read-only and parallelisable. Against an LLM round-trip, a question lookup is free.
- **Cache — the one real risk, already dodged** by § 4.
- **What you give up: inline convenience on the write path.** A caller can no longer stuff a value
  into a message and move on — it must have a real id, which means the record must exist first. That
  is `reAct.md § 2.1`'s database-first rule showing up at the message layer: the constraint working,
  not a cost.
- **Where NOT to apply it.** Views (§ 3). Resolving them per-read is slower for no correctness gain.

---

## Flag index — open items only

| ID     | Where | Open question                                                                  |
| ------ | ----- | -------------------------------------------------------------------------------- |
| `R-53` | § 1   | Build the registry + both closure tests                                          |
