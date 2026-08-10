# p3-recon — Reconciliation (the agent session)

> See `[p3-recon-design.md](./p3-recon-design.md)` for how the parts gel — the
> process topology, the agent/harness mechanics, the memory subsystem, and the
> worked chua-a-2026-02 run. This spec defines the **contract**: inputs, the
> session artifact set, the component I/O boundaries, the shared schemas, and the
> platform-api surface. It is the distillation of `[notes/design.md](../../notes/design.md)`
> (authoritative as of 2026-07-18) into contract form, refined by the findings of
> the hand-run simulation (`[recon-SIM/](../../cases/chua-a-2026-02/recon-SIM/)`).

## Table of Contents

- [Purpose](#purpose)
- [Position in the pipeline](#position-in-the-pipeline)
- [§0 — Upstream contract (inputs into p3)](#0--upstream-contract-inputs-into-p3)
- [§1 — Component inventory (agents vs services)](#1--component-inventory-agents-vs-services)
- [§2 — The session artifact set (storage layout)](#2--the-session-artifact-set-storage-layout)
- [§3 — Output-file contract by component](#3--output-file-contract-by-component)
- [§4 — Shared schemas (contracts/)](#4--shared-schemas-contracts)
- [§5 — Process topology + end-to-end flow](#5--process-topology--end-to-end-flow)
- [§6 — platform-api & UI contract](#6--platform-api--ui-contract)
- [Interface / entrypoints](#interface--entrypoints)
- [Build sequence](#build-sequence)
- [Non-goals](#non-goals)
- [Open questions](#open-questions)

---

## Purpose

p3-recon is the **reconciliation session**: given a client's already-extracted,
already-case-prepped workbooks, an agent system ties each money column to its
expected counterpart, diagnoses every divergence down to the cell, and hands the
accountant a checklist where every entry is terminal
(`tied | waived | missing_document | open_exception`).

Scope is **reconciliation only**. p4 (categorization) appears in this design as a
named folder and nothing else; deriving journal entries from confirmed ties is
out of scope here. The pipeline vocabulary is **locked**:

```
p1 extraction · p2 case-prep · p3 reconciliation · p4 categorization  — always.
```

**Supersedes** the archived `p4-reconciliation` (`docs/archive/p4-reconciliation/`),
whose `ties.py`-based single-pass reconciler is the seed code p3 reuses (verifier
internals, the Sub-R harness pattern, the tolerance catalogue). p3 is the
redesign of that work as a **live, event-driven, human-in-the-loop session** rather
than a batch pass. It also supersedes the old *numbering*: the current repo's
`archive/backend/p3-categorization/` + `archive/backend/p4-reconciliation/` are the reverse of the
locked vocabulary; adopting p3-recon includes the one atomic flip (see
`[p3-recon-task.md](./p3-recon-task.md)` ⓪).

**The defining design principle:**

```
Chat is the steering wheel; the state files are the codebase.
The work runs while nobody is chatting. Parallel sub-agents grind; a small
event-driven decider (agent_recon) steers; deterministic services do every
number and every mutation. The UI and the audit trail render from structured
state, never from parsing prose.
```

Two hard invariants everything else leans on:

- **Single writer.** The orchestrator is the sole writer of all session state.
platform-api's only write is appending human events to an inbox file. No
backend-to-backend HTTP, ever — the two processes meet at files.
- **Deterministic trust boundary.** Every number and every state mutation is
produced by LLM-free code (cellstore, verifier, residuals, the stores). LLMs
*decide* and *diagnose*; they never compute a tie result or write a state file.
This is what makes the verifier auditable and the gate meaningful.

---

## Position in the pipeline

```
p1 (per file)         p2 (per case)            p3 (this spec, per case)          p4
.xlsx → values     →  case_all_transactions →  reconciliation session         → categorization
 + provenance         folded_shape             (profile · plan · tie loop ·      (JE build,
 + formulas           formula_edges             hypotheses · escalations)         posting)
                      case_shape                confirmed + findings + audit      DEFERRED
```

p3 is the first **session-shaped** phase: p1 and p2 are batch capabilities that
run to completion and stop; p3 is a long-lived process that wakes on events,
dispatches parallel workers, streams cards to a UI, and takes human steering
throughout. Its output substrate — `confirmed` ties + findings + the audit log —
is what p4 will consume; deriving categories from it is p4's job, not p3's.

---

## §0 — Upstream contract (inputs into p3)

p3 consumes **only** prep artifacts and the case selection — never a raw sheet by
any path an LLM controls (§1's hard boundary). Inputs, all pre-existing:


| Artifact                                                                     | From                                                                     | p3 uses it for                                                                                                                                                                       |
| ---------------------------------------------------------------------------- | ------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `case.json` manifest                                                         | assembled at **Run recon** from a selection                              | file set, period, outlet tags, client identity, jurisdiction pass-throughs                                                                                                           |
| raw workbooks                                                                | `clients/<client_id>/files/` (per-client repo; files↔cases many-to-many) | the **primary substrate** — CellStore reads xlsx directly because formulas, `number_format`, and raw text exist in no JSON artifact (p2's `5_formula_edges.json` is confirmed empty) |
| p1 outputs (`2_schema.json`, `4_clean.json`, …)                              | `clients/<id>/prep/p1/<sha256>/` (hash-keyed cache)                      | profiler semantic starting point; file-pane v1 rendering                                                                                                                             |
| p2a2 outputs (`2_records_dims.json`, `5_case_all_transactions.json`, shapes) | `cases/<id>/p2a2/`                                                       | anchor/dim resolution in the verifier; profiler structure shortcut                                                                                                                   |
| tolerance/tie-type catalogue                                                 | ported from old p4 `recon/catalogue.py`                                  | tolerance policies stay authoritative; tie *types* demote to prompt prior                                                                                                            |


**Prep ledger.** Upload is **filing only**: a file lands in
`clients/<client_id>/files/` and registers in `clients/<client_id>/files/manifest.json`,
keyed by **content hash**. P1 runs on upload as background prep, cached under the
hash-keyed dir — once per file *content*, ever. Re-selection next month or an
identical re-upload finds `p1.status: done` and skips the slow LLM step;
same-name-different-content gets a new hash without clobbering old output.

**Gel check.** Everything p3 needs is either in the case selection or reachable
from the client repo + prep cache. An unprepped file is **invisible**, not
degraded — `get_prepared_data` reports `status: missing`, never a raw dump.

> **Migration landmine (tracked in the task file).** The pN vocabulary is the
> *reverse* of the current repo (`archive/backend/p3-categorization/`,
> `archive/backend/p4-reconciliation/`, per-case `cases/<id>/p3|p4/`). The flip is one
> atomic move; the two numberings never coexist in live code paths. The session
> dir is named `recon/` (not `p3/`) deliberately, to stay unambiguous across the
> flip.

---

## §1 — Component inventory (agents vs services)

```
backend/
  agents/                                   # session-time actors
    orchestrator.py  harness.py  assembler.py   # RUNTIME — stage-agnostic, one copy
    p3-reconciliation/                          # DEFINITIONS only: prompts, tool lists,
      agent_recon.py  agent_chat.py             #   gate checks, packet recipes, wake table —
      agent_intent.py                           #   all as config/registration
      suba_tie.py     suba_crosstie.py
    p4-categorization/                          # deferred; a name only
  services/                                 # capabilities — invoked, do the job, return
    p1-extraction/                              # entire existing p1, moved as-is
    p2-case-prep/                               # entire p2a/p2a2, moved as-is
    p3-reconciliation/
      cellstore.py  verifier.py  residuals.py  profiler_scan.py
      session_store.py  findings_log.py  memory_store.py
    p4-categorization/                          # deferred
  contracts/                                # shared schemas + validation (one importable home)
  platform-api/                             # frontend's HTTP door + process lifecycle + inbox appends
cases/   clients/                           # shared state trees — the real backend↔backend glue
```

**Rules that define the tree** (these are contract, not preference):


| Rule                       | Statement                                                                                                                                                                                                                 |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Naming**                 | prefix-first: `agent_`* = session-time actor (wake/turn/dispatch lifecycle), `suba_`* = dispatched worker; then what it is.                                                                                               |
| **agents/ vs services/**   | actor vs capability, **not** LLM vs no-LLM. p1 calls an LLM per sheet yet is wholly a service (batch capability). p3's services are additionally all LLM-free by design — that is what makes the verifier trustworthy.    |
| **Runtime vs definitions** | orchestrator/harness/assembler sit at `agents/` root; `pN/` subfolders hold definitions only. **Mechanism as code, policy as data** — stage policy enters the runtime as registration, never as `if stage == …` branches. |
| **Tripwire**               | no backend-to-backend HTTP, ever. platform-api and the orchestrator meet at files (`inbox.jsonl` in, jsonl tails out). Load-bearing for single-writer, durability, crash replay.                                          |


The **seven LLM call sites** in the whole design — no more may be added without a
capture home (§3): p1 extraction · profiler annotation · coverage planning ·
agent_recon cycles · agent_intent stage-2 · agent_chat turns · subA harness turns.

---

## §2 — The session artifact set (storage layout)

**Layout v2.** Two rules organize everything, applied uniformly:

1. `**.jsonl` = append-only, chronological, one row per completed unit.** A row
  nests its children (a turn nests its intent + reply; a wave nests its
   attempts) — reading a file top-to-bottom *is* reading history in order.
2. **"Current state" = the last row** of its own jsonl (`session.jsonl`,
  `hypotheses.jsonl`, `notes.jsonl`). No separate snapshot tier: history and
   its tail live in one file.

The session splits into two trees: `**sessions/session-<n>/` — the conversation**
(always exists once a case is opened; chat is chat) and `**p3/session-<n>/` — the
analysis** (created lazily the first time intent routes an event to recon).

**Pairing rule: the p3 number is COPIED from the active conversation dir's
name, never allocated.** `sessions/session-10` pairs with `p3/session-10`,
period. No component may number a p3 dir by scanning `p3/` for last-N+1 —
stray or legacy dirs under `p3/` (a frozen v1 `session-0`, a dir left by a
crashed run) must never shift where the current session's output lands.
`clientapi/recon_session.py:p3_session_dir()` is the single implementation of
this rule; writers (the orchestrator) and readers both go through it.
Provenance is carried inside each file (§2.1), never in the path.

```
clients/<client_id>/
  files/<file>.xlsx                # the repo
  files/manifest.json              # prep ledger (hash-keyed)
  prep/p1/<sha256>/                # cached P1 output per content
  memory.json                      # cross-case client memory (later phase; human-confirmed only)

cases/<case_id>/
  case.json                        # the selection
  p1/  p2a2/                       # per-case prep artifacts (existing conventions)

  sessions/session-<n>/            # ── THE CONVERSATION ─ active session = highest n
    inbox.jsonl                    #   mailbox: raw human inputs, pre-validation. The ONLY file
                                   #     platform-api writes; everything below is orchestrator-owned
    turns.jsonl                    #   one row per handled turn, chrono: the user event + intent
                                   #     route + reply, llm captures inline. Narration rows: user=null.
                                   #     An inbox event with no turn row yet = still pending
    session.jsonl                  #   state revisions (schema §4.4); last row = current state.
                                   #     File mtime is the UI freshness token
    audit.jsonl                    #   THE decision log: every mutation, actor-ref'd, seq'd
                                   #     (replay source; rows ref event_ids / cycle seqs / tie_ids)
    timeline.md                    #   derived human-readable walkthrough (regenerable)

  p3/session-<n>/                  # ── THE ANALYSIS ─ lazily created on first route to recon
    plan.json                      #   {input, drafts[], approved, edits[]} — drafting evidence and
                                   #     THE approved plan (schema §4.5) in one file; reprompts are
                                   #     just later drafts[] elements; edits[] are audit-ref'd commits
    profiles/<file>.json           #   merged profile (deterministic fields + LLM semantics) with
                                   #     llm_calls[] capture inlined
    cycles.jsonl                   #   one row per agent_recon CYCLE, chrono: {seq, trigger, input,
                                   #     llm_in, llm_out, actions, commit}
    ties.jsonl                     #   one row per dispatch WAVE (the ties one cycle sent out in
                                   #     parallel): {wave, cycle, ts, attempts[]}; each attempt =
                                   #     {tie_id, attempt, dispatch, transcript, llm_in, llm_out,
                                   #     gate, outcome}. Re-dispatch = a later wave; a solo dispatch
                                   #     is a wave of one. tie_id = tie-001… (crosstie = xtie-001)
    findings.jsonl                 #   the blackboard (§4.3): digests only, cursor-read
    hypotheses.jsonl               #   every hypothesis lifecycle transition; last row = current set
    notes.jsonl                    #   narrative-memory revisions {ts, markdown}; last row = current
    value_index.json               #   cellstore lookup cache, content-hash-stamped (derived;
                                   #     rebuilt at session start)
```

The parent-child spine mirrors on both sides: **event → turn (intent, reply)**
in the conversation; **cycle → wave → attempts** in the analysis.

> **Layout history.** v1 (design.md §5) spread these across `log/` + `snapshot/`
>
> - `case-memory/` + `work/<unit>/` dirs of numbered files (`1_dispatch.json`,
> `2.5_gate.json`, …) under a single `recon/` (later `p3/session-<n>/`) tree; the
> simulation (`recon-SIM/`) predates even that. **The tree above is canonical.**
> On-disk `session-0` trees written before v2 keep the v1 shape as frozen
> history — new code writes v2 and does not migrate v1 content. Same-named
> fields carry the same schemas as v1; only file placement changed.

`ties.jsonl` is the live read path (dispatch/gate/outcome embedded per wave
attempt), but every dispatch also lands a full-detail copy under
`work/tie/<tie_id>.json` for drill-down (`findings.jsonl`'s `detail` pointers
resolve there) — one combined file per tie, not a directory. It's a
**round-major** JSON array: each entry's own header is `round` and
`dispatched_to`, with the three stage bodies (`1_dispatch`, `2.5_gate`,
`3_outcome`) nested underneath, e.g.:

```json
[
  {
    "round": 1,
    "dispatched_to": "suba_tie_ai",
    "1_dispatch": {"tie_id": "tie-004", ...},
    "2.5_gate": {
      "gate_function": "agents.harness.run_subA (design.md sec 7.4's mediated exit loop)",
      "exit": "accepted",
      "checks": [{"check": "schema", "verdict_checked": "MATCHED_WITH_EXPLANATIONS", "required_fields": ["match", "explained"], "result": "pass"}]
    },
    "3_outcome": {"verdict": "MATCHED_WITH_EXPLANATIONS", ...}
  }
]
```

`round` (1, 2, …) replaces the old `a1`/`a2` folder-per-attempt convention;
`dispatched_to` is the worker module id that actually produced that round
(`suba_tie` = deterministic heuristic, `suba_tie_ai` = the LLM worker — same
value as the round's own `3_outcome.produced_by`). A re-dispatch (e.g.
tie-007's answered-PARK round 2) appends a second round entry to the array
rather than opening a new file. Rounds built by a heuristic that never calls
`harness.run_subA` (tie-006, xtie-001) get an `"exit": "not_gated"` `2.5_gate`
instead of a missing key — there genuinely is no gate check to report for
those, and the entry says so rather than leaving the reader to guess whether
it just hadn't run yet. This supersedes the
`work/tie/<tie_id>/a<attempt>/{1_dispatch,2.5_gate,3_outcome}.json`
per-attempt-folder layout described above for v1 — that layout is kept only
as `session-0`'s frozen fixture (`orchestrator.py`, untouched).

**The accrual principle (event-sourcing).** Append-only logs are the source of
truth; every "current state" is a materialized view rebuildable by replaying its
history — it is simply the last row of the same file now. `session.jsonl`
advancing rev 1→38 must never destroy revs 1–37; they are the earlier rows.
Rows are written once, at unit commit, never edited (the v1 write-once evidence
rule, unchanged). Concretely: **durable = every `.jsonl` + `plan.json` +
`profiles/`; disposable = `timeline.md` + `value_index.json`**.

**Single-writer, preserved.** platform-api appends to `inbox.jsonl` and touches
nothing else; the orchestrator is the sole writer of every other file. The two
processes never share an append target — `inbox.jsonl` is deliberately NOT
merged into `turns.jsonl` for exactly this reason. "Stuck message" diagnosis is
one diff: inbox rows whose `event_id` has no `turns.jsonl` row yet.

Three human-event projections — same event, three files:


| File          | Answers                                 | Nature                                                                                          |
| ------------- | --------------------------------------- | ----------------------------------------------------------------------------------------------- |
| `inbox.jsonl` | what did the human send, in what order? | mailbox — raw, pre-validation; consumed by cursor, never edited; makes crash recovery a re-read |
| `audit.jsonl` | what actually happened, and why?        | the decision log — every mutation with `actor` refs back to event ids                           |
| `turns.jsonl` | what does the conversation look like?   | the handled turn with its intent + reply nested; renders the chat rail                          |


### 2.1 Provenance headers (who produced it, for whom)

Every JSON artifact carries a provenance header so a reviewer never infers origin
from the path. Three keys, applied uniformly:


| Key           | Meaning                                                                                                                                                                                                                                                          | On which files                              |
| ------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------- |
| `produced_by` | the actor that wrote this file — one of `orchestrator`, `assembler`, `coverage_planner`, `profiler_scan`, `profiler_annotation`, `agent_recon`, `agent_intent`, `agent_chat`, `suba_tie`, `suba_crosstie`, `cellstore`, `verifier`, `residuals`, `intent_parser` | **every** file                              |
| `actor`       | the actor this file is *directed to* — the dispatch assignee, or the recipient/consumer of an LLM turn                                                                                                                                                           | dispatch + every `llm_in`/`llm_out`         |
| `model`       | the model id that ran the call                                                                                                                                                                                                                                   | **every** `llm_in`/`llm_out` (kept on both) |


The "for/from" pairing: `llm_in` → `produced_by: assembler, actor: <the subA/agent it feeds>`; `llm_out` → `produced_by: <that same role>, actor: orchestrator`.
In v2 these are fields inside their unit's row (a turn, cycle, or attempt
object), each a wrapping object `{produced_by, actor, model, turns: [...]}`.
Deterministic outputs (`value_index.json`, `gate`, outcomes) carry
`produced_by` only.

### 2.2 Sign convention

Residual `diff` values use **positive = statement/counterpart excess over POS**
throughout, stamped per-file. Cross-family netting code must not mix conventions;
this sentence is the single source of truth for it (sim finding, below §4).

### 2.3 The combined audit stream — retired in v2

v1 needed a generated `audit_combined.json` because evidence was scattered
across `log/` + `work/<unit>/` dirs; merging into one chronological stream took
a build step. In v2 the layout *is* the chronological stream — `turns.jsonl`,
`cycles.jsonl`, and `ties.jsonl` are already ordered, with children nested in
their parent row — so the file is gone. Cross-stream review = interleave those
jsonls (plus `audit.jsonl` as the ordering spine) by `ts`/`seq`; the
human-readable projection of that interleave is `timeline.md`.

---

## §3 — Output-file contract by component

**The audit rule, generalized from the existing repo convention** (p1's
`5_llm_in/5_llm_out`, old p4's `2.1/2.2_llm_`*): **every LLM call site persists
its exact input and raw output — captured *before* any parsing.** `llm_in` = the
verbatim request (`{model, system, messages, tools}`); `llm_out` = the raw API
response(s), an array when a run spans multiple turns. Capture-before-parse means
a parsing bug can never destroy the evidence of what the model actually said.
Deterministic components have no llm files.


| Component                                  | Writes                                                                                                                                    | LLM captures                                                   |
| ------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------- |
| **platform-api**                           | appends to `sessions/<n>/inbox.jsonl` (its ONLY session write); `case.json` on `POST /cases`; `manifest.json` entries on upload           | —                                                              |
| **p1-extraction** (service)                | `clients/<id>/prep/p1/<sha256>/`: `1_fidelity.json`, `2_schema.json`, `3_result.json`, `4_clean.json`                                     | `5_llm_in.json`, `5_llm_out.json`                              |
| **p2-case-prep** (service)                 | `cases/<id>/p2a2/`* — existing artifacts unchanged                                                                                        | —                                                              |
| **cellstore**                              | `p3/<n>/value_index.json` (rebuilt at session start; content-hash-stamped)                                                                | —                                                              |
| **profiler_scan** (service)                | `p3/<n>/profiles/<file>.json` — deterministic fields; `warning` findings for `ambiguous` parse rules                                      | —                                                              |
| **profiler annotation** (agent-side)       | merges `semantics.`* into the same profile JSON (never overwrites a deterministic field)                                                  | `llm_calls[]` inlined in the same profile JSON                 |
| **coverage planner**                       | `p3/<n>/plan.json`: `input` + a `drafts[]` element per attempt; sets `approved` on approval; `edits[]` thereafter via audit-ref'd commits | inline in each `drafts[]` element (`llm_in`, `llm_out`)        |
| **agent_recon** (per cycle)                | one `cycles.jsonl` row: `{seq, trigger, input, actions, commit}`                                                                          | `llm_in`, `llm_out` fields in the same row                     |
| **agent_intent** (per routed event)        | the `intent` object inside that event's `turns.jsonl` row — route taken                                                                   | inline in the `intent` object                                  |
| **agent_chat** (per turn)                  | the `reply` object inside that event's `turns.jsonl` row                                                                                  | inline in the `reply` object                                   |
| **assembler**                              | the `dispatch` object inside an attempt (in a `ties.jsonl` wave row) — byte-for-byte what the subA received                               | —                                                              |
| **suba_tie / suba_crosstie** (via harness) | same attempt object: `transcript`, `gate`, `outcome`                                                                                      | `llm_in`, `llm_out` fields in the same attempt object (arrays) |
| **verifier / residuals** (services)        | no rows of their own — results embed in `outcome` and `gate`; `net_residuals` → `residual_correlation` in `findings.jsonl`                | —                                                              |
| **orchestrator**                           | appends to `session.jsonl` + `audit.jsonl` + `turns.jsonl` + every `p3/<n>/` jsonl; sole writer of everything except `inbox.jsonl`        | — (never calls an LLM)                                         |
| **timeline** (derived)                     | `timeline.md` — regenerated from the jsonl streams                                                                                        | —                                                              |
| **session close**                          | nothing to archive — sessions are numbered dirs; "new chat" mints `session-<n+1>`; `clients/<id>/memory.json` (later phase)               | —                                                              |


**Coverage guarantee:** the seven LLM call sites above each have an
`llm_in`/`llm_out` home. A new component that calls a model without one should
fail design review by construction.

**Retention.** Every `.jsonl` + `plan.json` + `profiles/` is durable,
per-session, kept whole under its numbered dir; nothing is pruned mid-session.
Rows and attempt objects are never rewritten — the sequence "attempt 1 parked on
q-07 → answered → attempt 2 succeeded in a later wave" is reconstructible
row-by-row.

---

## §4 — Shared schemas (contracts/)

`contracts/` holds the schemas every part imports, plus the validation the
orchestrator runs on all of them. The schemas below are grounded in the artifacts
the simulation actually produced. Field notes flag the refinements the simulation
surfaced (see the design doc's *Design findings & resolutions*).

### 4.1 Dispatch packet

The `dispatch` object of an attempt (`ties.jsonl`) — the Assembler's output;
byte-for-byte the subA's first prompt. Two halves:
`task` (authored by agent_recon = the `subA_tie` tool args) and `context`
(attached by the Assembler at launch time — because decision time ≠ launch time).

```json
{ "produced_by": "assembler", "actor": "suba_tie",
  "tie_id": "tie-004", "attempt": 1,
  "task": {
    "objective": "verify_and_diagnose | cross_tie_resolve | internal_consistency",
    "tie": { "relationship_type": "tender<->card-clearing",
      "lhs": { "anchor": {"file_sha256":"…","sheet_name":"…","header_lineage":["row 7","AL7='VISA'"],
                          "date_axis": {"column":"B","value_kind":"date"}},
               "selector": {"columns":["AL","Z"],"rows":{"date_range":["2026-02-01","2026-02-28"]}},
               "transform": {"agg":"none","combine":["AL","Z"]} },
      "rhs": { "anchor": {"…"}, "selector": {"…"}, "transform": {"agg":"none"} },
      "align_on": ["period"], "grain": "day",
      "tolerance_policy": "exact", "composite_day_match_min": 0.9 },
    "targets": [ "…" ],                         /* alternative to `tie` for non-tie dispatches — see note */
    "sheets": ["…!Sheet1","…!MBB MERCHANT STATEMENT"],
    "guidance": "Composite side (VISA+MASTER) — day-grain forced, 0.9 bar per V1.",
    "answers": [{"question_id":"q-07","text":"staff meal vouchers, not revenue"}] },
  "context": {
    "profile_slices": {"…"}, "case_map": {"files":["…"],"sibling_plan_entries":["…"]},
    "hypotheses": [{"id":"hyp-alipay-lag","statement":"…","support":"26/28"}],
    "hypothesis_test_results": ["…"], "hints_in_scope": ["…"],
    "prior_attempt": {"park_reason":"…","call_log_digest":"…"} },
  "budgets": {"turns":12, "tool_calls":10, "reverse_lookups":3} }
```


| Field                         | Contract note                                                                                                                                                                                                                                                                                                                                             |
| ----------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `tie.lhs/rhs`                 | the **side spec**: `anchor` (semantic label + `file_sha256` + content hashes, V4) + `selector` (columns/rows) + `transform` (agg/combine). Replaces old p4's measure-keyed `_resolve_side`.                                                                                                                                                               |
| `tie.composite_day_match_min` | `0.9` for composite sides (V1); absent → default `0.8`. A composite side (e.g. VISA+MASTER) must not pass on a monthly-only agreement.                                                                                                                                                                                                                    |
| `task.targets`                | **added by simulation finding 4.** Not every dispatch is a two-sided tie: an `internal_consistency` objective (e.g. decoding a SUMMARY tab's hardcoded cells against their formula-derivable sources) has no lhs/rhs. `targets` carries a list of `{cell, expected_source}` for these. Exactly one of `tie` / `targets` is present, keyed by `objective`. |
| `context` attached at launch  | folds in hypotheses committed *after* the wake that queued the dispatch — the reason the Assembler exists as a launch-time step, not a decision-time one.                                                                                                                                                                                                 |


### 4.2 Outcome

The `outcome` object of an attempt (`ties.jsonl`). **Verdicts** (the closed
set, in `contracts/`):

```
MATCHED · MATCHED_WITH_EXPLANATIONS · GENUINE_VARIANCE · TAXONOMY_GAP
LABEL_MISMATCH_RESOLVED · STRUCTURAL_MISPARSE_RESOLVED
BUDGET_EXHAUSTED · PARKED · INVALID_OUTCOME
```

Success verdicts carry `match`, `lhs_sum`/`rhs_sum`, `residuals[]`, `explained[]`,
`narrative`, `cell_refs` (`{lhs,rhs}` in `file!tab!range` form), and `day_grid[]`
(`{day, lhs, rhs}` per aligned day — the UI day-grid strip, costing **zero** new
computation: it is the verifier's `instances[]` + `cell_refs`). Verdict-conditional
required fields are enforced by the gate (§ design 7.4):


| Verdict                        | Required beyond the base                                                            | Meaning                                                                                                                        |
| ------------------------------ | ----------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| `MATCHED`                      | `match`, sums equal, `residuals: []`                                                | exact agreement every aligned unit                                                                                             |
| `MATCHED_WITH_EXPLANATIONS`    | `explained[]` (each `{day, diff, explained_by}`), `residuals[]` for the unexplained | agreement modulo attributed causes                                                                                             |
| `LABEL_MISMATCH_RESOLVED`      | `narrative` citing the corroborators (V2 ≥2)                                        | a label/date-label trap resolved (e.g. `A703` "1-Mar-26" holding February's total)                                             |
| `STRUCTURAL_MISPARSE_RESOLVED` | the corrected anchor in `narrative`                                                 | header/row misparse self-corrected mid-run                                                                                     |
| `GENUINE_VARIANCE`             | the raw amount, un-waved                                                            | above the rounding epsilon, no attributed cause (V6)                                                                           |
| `TAXONOMY_GAP`                 | `scoped_question`                                                                   | a **successful** terminal escalation: the residual is real and unexplained; a client question is attached. Distinct from PARK. |
| `BUDGET_EXHAUSTED`             | `partial_call_log`                                                                  | a forced non-success exit; agent_recon decides re-dispatch/split/escalate                                                      |
| `PARKED`                       | the question + state digest                                                         | run ended on `ask_recon_agent`; slot freed; **not** an error                                                                   |
| `INVALID_OUTCOME`              | the gate errors                                                                     | forced after a single failed repair bounce                                                                                     |


### 4.3 Findings-log entries

`p3/<n>/findings.jsonl` — the blackboard. Digests only, a few hundred bytes
each, `detail` pointing at a `ties.jsonl` wave/attempt. Types:
`finding` · `tie_outcome` · `hypothesis_proposed` · `residual_correlation` ·
`question_for_recon` · `user_answer`. Real examples:

```jsonl
{"seq":7,"type":"tie_outcome","proposal":"tie-004","attempt":"a2","verdict":"MATCHED_WITH_EXPLANATIONS",
 "match":"26/28","residuals":[{"day":"2026-02-05","diff":521.0},{"day":"2026-02-11","diff":947.0}],
 "explained":[{"day":"2026-02-06","diff":118.8,"explained_by":"hyp-card-swap-netting"}],
 "detail":"ties.jsonl#wave-4/tie-004/a2"}
{"seq":13,"type":"residual_correlation","emitted_by":"residuals.py:net_residuals",
 "days":["2026-02-05","2026-02-11"],"families":["card-credit","card-debit","wallet"],
 "totals":[1736.0,2051.0],"nets_to_zero":false,"note":"upgraded from seq9 — wallet now reported"}
{"seq":1,"type":"finding","source":"profiler_scan","file":"CIH","cell":"L40","defect_class":"broken_formula",
 "severity":"warning","status":"open","dedup_key":["CIH","L40","broken_formula"]}
```


| Field                              | Contract note                                                                                                                                                                                                                                       |
| ---------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `finding.severity`                 | `blocking · warning · cosmetic` (V5). `surface_policy` decides whether it streams as a card or batches to the report; cosmetic is held back.                                                                                                        |
| `finding.dedup_key`                | `[file, cell, defect_class]` — a later `emit_finding` on the same key updates the existing entry, never a new row.                                                                                                                                  |
| `finding.status`                   | **added by simulation finding 12.** `open → confirmed_defect                                                                                                                                                                                        |
| `residual_correlation` re-emission | **finding 6:** a second `net_residuals` pass on a day already carrying a correlation emits an **explicitly-linked upgrade** (`note` refs the prior seq), never an independent duplicate row. Emitted by *code*, never by an LLM noticing a pattern. |


### 4.4 Session shape

`sessions/<n>/session.jsonl` — one row per revision, appended by the
orchestrator; the last row is the current state. Fields: `revision`, `phase`,
`applied_event_ids`, `plan_status{}`, `pool[]`, `confirmed[]`, `rejected[]`,
`pending_questions[]`, `budgets{}`, `findings_summary{}`.


| Field                 | Contract note                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `plan_status[id]`     | per-entry terminal state incl. `tied · tied_with_open_exception · waived · missing_document · open_exception`, with `proposal`, `confirmed_at`, and an `exception{days, question_id, client_followup_pending}` block where relevant.                                                                                                                                                                                                                                            |
| `pending_questions[]` | `{question_id, text, status, answer_findings_seq, origin?}`; `origin` links a parked proposal + its findings seq.                                                                                                                                                                                                                                                                                                                                                               |
| **derived fields**    | **findings 9 & 11:** `findings_summary`, and the sim-added `wake_count` / `dispatch_count` are *derived* from the jsonl streams. The field list is **illustrative, not a closed schema.** Derived fields must be marked; the orchestrator recomputes-and-compares them on every append and refuses to persist a drifted row (≈10 lines, catches counter drift at write time). Prefer: the state row carries non-recomputable state; platform-api derives counters at read time. |


### 4.5 Coverage-plan entries

`p3/<n>/plan.json`'s `approved` object — `{revision, approved_at, approved_by, entries[]}`. Each entry:
`{id, family, source, counterpart, status, note?, rationale?, hint_id?}`. `status`
∈ the terminal set above (`missing_document` when no counterpart file was
selected; `waived` for internal/zero-activity families).

### 4.6 Hypothesis records + hints

`p3/<n>/hypotheses.jsonl` — one row per lifecycle transition; last row = the
current set.

```json
{ "hypotheses": [
    { "id":"hyp-card-swap-netting", "status":"active",
      "proposed_by":"tie-005/a1", "proposed_at":"…", "committed_at":"…",
      "statement":"…", "test_spec":"for day d in pool: card_credit_diff(d)+card_debit_diff(d)==0",
      "support_history":[{"at":"…","support":"3/3","days":["2026-02-06","2026-02-07","2026-02-16"]}],
      "applied_to":["tie-004/a2 (days 06,07,16)"], "contradictions":[],
      "scope":"client:chua-a, tie_families:[card-credit,card-debit]" } ],
  "hints": [
    { "id":"hint-001", "kind":"suppressive", "provenance":"human_direct", "author":"human",
      "scope":{"client":"chua-a","tie_family":"CV50"}, "text":"Ignore CV50 entirely — dead tender.",
      "shadow_mode":true, "reinforces_plan_entry":"plan-08",
      "revalidation_period":"every period (suppressive)",
      "consequence_played_back":true, "playback_confirmed_at":"…" } ] }
```


| Contract note |                                                                                                                                                                                                                                                                                                                                                                                                             |
| ------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `test_spec`   | must be **runnable by code** — the harness executes it at turn-0 prework and at turn boundaries. A hypothesis a human must re-read to enforce is malformed.                                                                                                                                                                                                                                                 |
| commit rule   | tools *propose*; code validates + commits. `pending → active` at support ≥2; demotion on contradiction re-queues prior auto-resolutions. The LLM never writes this file.                                                                                                                                                                                                                                    |
| `hints`       | **added by simulation finding 1.** Hints are core session state (suppressive/additive/parametric) but design.md §5 never named their home. They live in `hypotheses.json` under a top-level `hints[]` array — a **named decision**, because crash-recovery/re-upload must know to reload them. Suppressive hints get the V3 ceremony (`shadow_mode`, consequence played back) + re-validate on inheritance. |


### 4.7 Event envelope + audit ordering invariant

`sessions/<n>/inbox.jsonl`.

```jsonl
{"event_id":"ev-001","ts":"…","source":"chat","focused_entity":"plan-09","raw_text":"…"}
{"event_id":"ev-002","ts":"…","source":"button","action":"plan_accept","plan_revision":1}
{"event_id":"ev-003","ts":"…","source":"button","action":"confirm","proposal":"tie-001","expected_revision":1}
```

**Ordering invariant (added by simulation finding 10, load-bearing).** For
`audit_log.jsonl`: *seq order == append order == wall-clock order == causal order*.
A single writer gets this for free; crash-replay and every log-tail consumer
silently depend on it. State it in `contracts/` and enforce at append time
(`new.ts >= last.ts`, with a documented tiebreak for same-instant commits — the
simulation hit two). A timeline generated from an out-of-order log silently lies;
this invariant is what lets `timeline.md` be trustworthy.

---

## §5 — Process topology + end-to-end flow

Three processes, one shared disk, no message broker. **frontend** (Next.js) →
HTTP → **platform-api** (FastAPI) → reads jsonl tails / appends inbox events → **orchestrator**
(the runtime, `make recon case=<id>`), which is the single writer and hosts the
agents + `suba_`* worker threads (cap 4). Detail in the design doc.

Entrypoint is an explicit **Run recon**, never document arrival:

1. **Upload = filing only** — into the client repo + prep ledger; P1 caches per
  content hash.
2. **Run recon** — select client + files + period → `POST /cases` assembles
  `case.json`, runs P2a2 (case-scoped), spawns the orchestrator. One live
   session per case (409 if running); "new chat" mints `session-<n+1>/` — no
   archiving, numbered dirs are the history.
3. **Profiling** — `profiler_scan` (deterministic) + one LLM annotation call per
  file (semantic labels only; never overrides a deterministic field). Data is
   **never normalized upstream**; normalization is transient inside the verifier;
   `ambiguous` parse rules emit warnings and block date-keyed alignment until
   settled.
4. **Coverage plan** — agent_recon drafts tie families + `missing_document` flags;
  deterministic post-check enforces every money-column is claimed (or one
   re-prompt, then an `expected_counterpart: unknown` auto-entry). **Proposed as
   an interactive chat card** — Accept / Modify / Decline. **The only blocking
   gate in the session.**
5. **The tie loop** — agent_recon queues dispatches → suba_tie workers run in
  parallel → outcomes land as findings digests → code auto-nets residuals →
   agent_recon wakes per policy → cross-tie resolution → human hints stream in
   throughout.
6. **Mid-session documents** — a `missing_document` entry is satisfied by picking
  a filed repo doc or uploading a new one (`POST /cases/{id}/recon/files`);
   re-profiles, re-opens affected entries; no restart.
7. **Termination** — done = every plan entry terminal. Output: `confirmed` +
  findings + audit log.

---

## §6 — platform-api & UI contract

```
POST /clients/{id}/files          upload into the repo (filing only)
GET  /clients/{id}/files          repo listing + per-file prep status (from the ledger)
POST /cases                       THE entrypoint: {client_id, period, files[]} → assemble,
                                  prep-check (422 lists unprepped), spawn orchestrator (409 if live)
POST /cases/{id}/recon/files      add a repo file to a running case (missing_document flow)
GET  /cases/{id}/recon/session    current state (session.jsonl tail) + freshness token
POST /cases/{id}/recon/new-session  "new chat": mints sessions/session-<n+1>/ (blank; stays put if current is blank)
GET  /cases/{id}/recon/plan       coverage plan
GET  /cases/{id}/recon/ties/{p}   outcome (day grid + cell_refs + narrative)
GET  /cases/{id}/recon/followups  derived: escalations + variances + findings ≥ warning + missing docs
GET  /cases/{id}/recon/timeline   derived chronological walkthrough (§4 finding 14)
GET  /cases/{id}/recon/chat?since chat tail
POST /cases/{id}/recon/actions    append event (source: button) — 202 always; validation is the orchestrator's job
POST /cases/{id}/recon/chat       append event (source: chat; carries focused_entity, question_id?)
```

**Contract:** platform-api never writes session state; `POST /actions` and
`POST /chat` return **202 always** — validation (pending check, option validation,
idempotency, revision check) is the orchestrator's job. Frontend polls on freshness
tokens; SSE is a later upgrade.

**UI = client dashboard + three-pane recon page.** Dashboard: repo, prep states,
Run-recon selector, past runs. Recon page: **file pane** (read-only spreadsheets;
v1 from p1 `4_clean.json`, upgraded to a CellStore-backed grid the moment
address-faithful cross-highlighting matters); **workspace** (plan-status strip;
one card per tie job streaming top-to-bottom, advancing in place proposed →
verifying → outcome with day-grid strip, per-day drill, verdict-specific footer,
one-click confirm / scoped client question / grant-budget; a "needs me" filter);
**chat sheet** (collapsible; the plan card lives here; narration, Q&A, hints;
entity chips deep-link cards and cells).

---

## Interface / entrypoints

```python
# Runtime (agents/):
def run_orchestrator(case_id: str) -> None            # `make recon case=<id>` — the single-writer loop
def run_subA(packet: dict) -> Outcome                 # the 6-exit mediated harness (design: the workers)
def assemble_packet(tool_args, launch_state) -> dict  # the Assembler (design: the Assembler)

# Services (services/p3-reconciliation/) — all LLM-free:
class CellStore: ...        # per-case; values + formulas + number_format; ValueIndex reverse-lookup
def verify_tie(spec) -> VerifyResult                  # instance loop + tolerance + side resolver
def net_residuals(outcomes) -> list[Correlation]      # + correlation thresholds
def profiler_scan(file) -> Profile                    # deterministic profile builder
# session_store / findings_log / memory_store — append-only jsonl streams; state = last row
```

The frontend's door is platform-api (§6). `make recon case=<id>` runs the
orchestrator standalone; `run.py`/`run-config.txt`/Makefile still drive p1/p2.

## Build sequence

Five phases; full tracker with checkboxes in `[p3-recon-task.md](./p3-recon-task.md)`.
Summary: (1) contracts + cellstore + verifier side-resolver, CLI-verify hand
proposals; (2) profiler_scan + fixtures; (3) agents runtime + suba_tie + findings
log + wake policy (heuristic backend replays the chua acceptance fixture); (4)
platform-api + agent_intent/agent_chat + the recon page; (5) cross-tie +
hypothesis-store hardening + audit/timeline views + client-memory scaffold.

## Non-goals

- **p4 categorization** and JE building/posting beyond it.
- **Cross-case client memory** beyond the later-phase scaffold.
- **SSE / push** — polling on freshness tokens first.
- **Listing-shaped source files** (bank-statement exports, invoice registers) —
the fold assumes report-shaped files; a row-per-transaction record model is a
phase-level change, out of scope this iteration (see
`[general-ard.md](../general-ard.md)` §3).
- **Any LLM computing a number or writing a state file** — permanent, not deferred.

## Open questions

1. `**value_index.json` scope for multi-year recurring statements** (sim finding 3).
  `MBB`/`SINOPAY` merchant statements carry ~2 years of monthly history; a literal
   full build-time pass materializes ~1,000+ mostly-irrelevant rows per tab. The
   simulation scoped to the case period + each file's subtotal rows and recorded
   the choice in a `_scoping_decision` key. Needs a real policy — it recurs every
   period and worsens with statement history length.
2. **Anomaly-note schema for semantic mislabeling** (sim finding 2). The
  `stored_as`/`presents_as`/`parse_rule`/`parse_confidence` schema handles
   storage-vs-display traps but has no field for "the row's own label disagrees
   with its content" (`A703`, `A17`). The simulation used the annotation's
   free-form `semantics` block; that class is invisible to code reading only
   `anomaly_notes`. Needs a structured home.
3. **Card-swap diagnosis has no record of its own** (sim finding 7). The two-family
  swap phenomenon is cross-referenced from two separate outcome files via the
   shared `hyp-card-swap-netting` id; a day-grid UI rendering "explained by a
   hypothesis defined elsewhere" across two cards is unaddressed by §6.
4. **Coverage-plan post-check conflates "structurally zero" with "genuinely
  unknown"** (sim finding 8). Both `CV50` and the 17 dead tender columns get the
   same `expected_counterpart: unknown`, forcing a human re-word every period. A
   three-way classification (claimed / zero-activity / genuinely-unclaimed) at the
   post-check would remove the recurring edit.
5. **Pattern-grain / cross-case carry-forward** — `clients/<id>/memory.json` is a
  later-phase scaffold; the match key across renamed files (`Feb'26`→`Mar'26`) is
   unspecified.


---

## Runtime status (2026-07-20) — live chat→recon pipeline

The event-driven runtime now exists (`backend/harness/agents/session_loop.py` +
`recon_runtime.py` + `agent_intent.py` + `agent_chat.py` +
`llm_client.py`), consuming the v2 layout above. Deliberate deltas from
this spec, all narrowings rather than redesigns:

1. **Drain is synchronous, not a 2s loop.** `POST /recon/chat` and
   `POST /recon/actions` drain the inbox before returning (202 contract
   unchanged); `GET /recon/chat` also drains as self-healing retry. A
   detached polling loop becomes necessary only when work outlives one
   request (real LLM workers, wall-clock timeouts).
2. **Intent is 3-way, not 5-way**: `chat` | `recon` | `answer`
   (`question_id` events and bare accept/decline while a card is open
   fast-path to `answer` with no LLM). `state_question`/`file_question`
   collapse into `chat` — agent_chat answers from a session digest;
   drill-down read tools are follow-up work.
3. **The plan card IS a question card**: the drafted plan is announced as
   pending question `q-plan-1`, so the existing frontend QuestionCard
   renders Accept/Decline/free-text with zero new UI ("ask_user_choice
   generalizes the plan card"). `plan.json.approved` is set on accept.
4. **LLM client is OpenAI-backed** (`llm_client.py`, env:
   `OPENAI_API_KEY`/`OPENAI_BASE_URL`/`OPENAI_MODEL`).
5. **Every LLM call logs to its session**: `llm_client.complete()` /
   `complete_with_tools()` require `case_id` + `actor` and append
   `{ts, actor, request, response|error}` to that session's own
   `sessions/session-<n>/llm_calls.jsonl` — one file per session, shared by
   every agent that calls through it.
6. **The workers are real LLM tool-loops now, not just intent/chat**
   (2026-07-21) — `suba_tie_ai.py` implements design.md §7.4's actual
   decision loop: given a dispatch packet, the model calls
   `resolve_side`/`verify_tie`/`reverse_lookup`/`read_cell`/`resolve_formula`
   as tools, then `submit_outcome` (or `ask_recon_agent` to PARK) — every
   NUMBER still comes from `verifier.py`/`cellstore`, only the *decision*
   is the model's. `agent_recon.wake()` is a real LLM call too: given a
   dispatch batch + findings tail + active hypotheses, it authors per-tie
   guidance (design.md's "input = findings-log tail + session digest;
   output = actions"). Covers `verify_and_diagnose` (simple + composite
   ties) and `internal_consistency` (SUMMARY!E22-style checks, including a
   real PARK/re-dispatch-with-answer cycle). `cross_tie_resolve` (residual
   correlation across families, tie-002's 8-tender rollup, and tie-006's
   lag-hypothesis stats) stay on the deterministic path — those are
   pattern-mining across the pool, not a single dispatch's verdict; a
   real LLM tool surface for them is follow-up work, not silently dropped.
   **Consequence: outcomes are no longer perfectly reproducible run to
   run** — the model can reach MATCHED vs MATCHED_WITH_EXPLANATIONS vs
   GENUINE_VARIANCE differently across identical inputs, and whether
   tie-007 needs to ask a question (PARK) or resolves on its own varies
   too. `recon_runtime.py` was hardened to handle every shape this can
   produce (a cross-family check that finds nothing to escalate, a
   verdict that isn't gate-clean requiring a repair bounce, malformed
   tool-schema residual items) rather than assuming the one fixed
   narrative the old hardcoded battery always produced.
7. **Two concurrency bugs found and fixed while building this**, both
   worth knowing about for anyone else touching this runtime:
   - `uvicorn --reload`'s default watch scope is only the directory it's
     run from (`backend/services/client-api/`) — edits to `backend/harness/agents/` or
     `backend/services/p3-reconciliation/` are silently invisible to a
     running dev server until it's restarted. Fixed by starting it with
     explicit `--reload-dir` flags for all three.
   - `session_loop.py`'s drain lock was a `threading.Lock` — safe within
     one process, but does nothing against a *second* process (a second
     server, a standalone script) draining the same session concurrently.
     Invisible while the battery was heuristic (sub-second, no real race
     window); once dispatch started making real multi-second LLM calls,
     a live server's 5s poll reliably landed mid-battery and re-ran the
     same event, duplicating confirmed ties and corrupting
     `pending_questions`. Fixed with a cross-process `fcntl.flock` on a
     `.drain.lock` file per session, alongside the thread lock.

### Frontend contract (verified against components/p3recon/*)

- Chat rail: `chat-panel.tsx` polls `GET /recon/chat` every 5s; turn rows
  project to `{speaker, text, ts, event_id}`; unhandled inbox events render
  as `queued`. Recon narration arrives with `speaker: "agent_recon"`.
- Send: `mention-composer.tsx` POSTs
  `{event_id: "ev-ui-<ms>", ts, raw_text}` — server adds `source: chat`.
- Question cards: agent rows matching `[q-…]` with an open entry in
  `session.pending_questions` render `question-card.tsx`, which POSTs
  `{event_id, ts, question_id, raw_text}` to the same chat route. This is
  the whole approval + Q&A surface: `q-plan-1` (plan), `q-01` (E22 park),
  `q-02` (cross-family variance).
- Workspace reads `GET /recon/session` (phase, plan_status, confirmed,
  pending_questions, findings_summary), `GET /recon/ties/{id}` (ties.jsonl
  wave attempts), `GET /recon/followups`.

---

## Planned redesign (2026-07-22) — agent_recon tool-calling loop; `phase` retired

**Not implemented yet** — full rationale, tool schemas, and the discussion
that led here live in
[design.md's "Design addendum (2026-07-22)"](./p3-recon-design.md#design-addendum-2026-07-22--agent_recon-decision-output-mode--tie_data-planned-not-yet-implemented).
This section only records the resulting deltas to this spec's own
contracts, so §4/§5/§6 above aren't silently stale once the "Runtime
status" section above them is updated to match a future implementation.

- **§4.4 (Session shape) — `phase` is dropped.** `session.jsonl` no longer
  carries a `phase` field; `contracts/session.py`'s `SessionSnapshot.phase`
  goes away rather than being demoted to a computed property. What replaces
  it is a read-time aggregate (not persisted, not in any row): **open** if
  any `plan_status[id]` is `proposed`/`confirmed`/`tied_with_open_exception`/
  `open_exception`, or any `pending_questions[]` entry is `status: open`;
  **caught up** otherwise. Nothing routes on it — it exists for the UI
  badge only.
- **§4.5 (Coverage-plan entries) — `plan.json` loses the document-level
  approval split.** The old `{input, drafts[], approved, edits[]}` shape
  (one whole-document `approved` object, written once) becomes just
  `{entries: [...]}` — one `CoveragePlan` per case, mutated in place for
  its whole lifetime, never re-drafted or forked. `PLAN_STATUSES` gains one
  new value, inserted between `proposed` and the existing terminal set:
  **`proposed → confirmed → {tied | tied_with_open_exception | waived |
  missing_document | open_exception}`.** `confirmed` is what a dispatch
  precondition (below) actually checks.
- **§1 (Component inventory) — agent_recon's tool list finalizes to:**
  `tie_data`, `get_plan_status`, `get_findings_digest`, `get_open_questions`,
  `amend_plan`, `subA_tie`, `ask_user`, `reply` — exclusive to agent_recon,
  none given to `agent_intent` or `agent_chat`. `ask_user_choice` is
  retired; `ask_user(text, options?)` covers both, and — new contract
  detail — the free-text box is **always** rendered regardless of whether
  `options` is given, never a pure closed-choice card. `reply(text)`
  answers a genuinely explanatory question, mutating nothing.

  **Two communication channels, not one.** Ordinary model text streamed
  throughout the loop (interleaved with any tool call, Claude-Code-style)
  is **subtext** — always visible, never gated behind a tool. `reply` and
  `ask_user` are **core text** — the turn's official statement of record,
  the string that actually lands in `turns.jsonl`'s `reply.text`; `ask_user`
  additionally registers a real `question_id` a later reply can fast-path
  against, which subtext structurally cannot do. `amend_plan`/`subA_tie`
  are mid-loop **actions**, callable any number of times, not terminal
  tools. The loop's real exit condition: it must close with **at least
  one** `reply`/`ask_user` call (more than one is legal — e.g. two
  unrelated new asks opening two separate cards) — not "exactly one of
  four equal exits," and never zero; a turn that only calls
  `amend_plan`/`subA_tie` and stops is invalid. This is the general fix
  for "does `amend_plan` tell the user" — it isn't `amend_plan`'s job to
  notify, no turn is allowed to end without a core-text call. Same budget
  discipline as `suba_tie_ai` (`_MAX_TURNS`/`_MAX_TOOL_CALLS`) needs to
  apply here too, now that the loop isn't bounded by exiting on its first
  terminal call. On the seven-LLM-call-sites list:
  count is unchanged. The deterministic tender-claiming post-check inside
  initial coverage-plan drafting stays exactly as deterministic as it is
  today (unaffected — it's a completeness guarantee, not a judgment call);
  what were separately "coverage planning" and "agent_recon cycles" calls
  now both live inside one continuous agent_recon tool-calling loop, same
  as `suba_tie_ai`'s.
- **§5 (End-to-end flow), step 4 — "the only blocking gate in the
  session" is retired.** There is no single whole-plan accept/decline
  gate anymore. `subA_tie` refuses to dispatch a *new* tie unless its
  `PlanEntry.status == "confirmed"` — enforced per entry, at any point in
  the session, as many times as new asks arrive — not once, up front, for
  the whole plan. Re-dispatching an already-approved (existing) tie has no
  such precondition. Step 7's "done = every plan entry terminal" stays
  true as a snapshot, but stops being a session terminus: it's now the
  **caught-up** read above, always re-evaluated, never a dead end a new
  ask can't get past.
- **§6 (platform-api & UI) / Frontend contract — the three fixed question
  ids retire.** `q-plan-1`/`q-01`/`q-02` were hardcoded special cases of
  the old one-shot design; under the new model `ask_user` opens however
  many question cards are actually needed — one per plan entry awaiting
  confirmation, or per agent-initiated dispute — each with its own
  generated `question_id`. The QuestionCard mechanism itself
  (`question-card.tsx`'s Accept/Decline-plus-always-present-textbox) is
  unchanged and is exactly what made this generalization free — it already
  matches the `ask_user` contract above verbatim.

**Deliberately still open, not resolved by this pass** (see design.md's
own closing notes): the execution model for `subA_tie` being
"fire-and-forget" — is dispatch still synchronous-inside-one-request, or
does it need real async/in-flight tracking now that a plan entry can be
confirmed and dispatched at any arbitrary point rather than once, in a
single big battery run? And the compute-and-answer worker gap — no
worker objective today can answer an open-ended derived-number question,
regardless of how well routing/planning improves.
