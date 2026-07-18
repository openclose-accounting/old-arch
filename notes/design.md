# Recon (p3) — Consolidated Technical Design

Status: authoritative as of 2026-07-18. This consolidates [notes-design.md](notes-design.md) (architecture v1) and [design3.md](design3.md) (component decisions, which amended it) into one current design. Where those two disagree with this doc, **this doc wins**. [notes2.md](notes2.md) remains the rationale companion — vulnerabilities V1–V8, the chua-a simulation (§7), tolerance/scoping knob choices — and is cited here rather than restated.

Scope: **p3 = reconciliation only.** p4 (categorization) appears only as a named folder; its design is deferred (notes2 §6). Pipeline vocabulary is locked: **p1 extraction · p2 case-prep · p3 reconciliation · p4 categorization — always.**

---

## 1. App structure

```
frontend/                                   # Next.js + shadcn (existing app, grows the recon page)
backend/
  agents/                                   # session-time actors
    orchestrator.py  harness.py  assembler.py   # RUNTIME — stage-agnostic, one copy; hosts p3
                                                #   (and later p4) agents on the same loop
    p3-reconciliation/                          # DEFINITIONS only: prompts, tool lists, gate
      agent_recon.py   agent_chat.py            #   check-lists, packet recipes, wake-trigger
      agent_intent.py                           #   table — all as config/registration
      suba_tie.py      suba_crosstie.py         #   (or one def with two objectives)
    p4-categorization/                          # deferred; a name only
  services/                                 # capabilities — invoked, do the job, return
    p1-extraction/                              # entire existing p1 process, moved as-is
    p2-case-prep/                               # entire p2a/p2a2, moved as-is; prep ledger here
    p3-reconciliation/
      cellstore.py  verifier.py  residuals.py  profiler_scan.py
      session_store.py  findings_log.py  memory_store.py
    p4-categorization/                          # deferred
  contracts/                                # shared schemas + validation (one importable home)
  platform-api/                             # frontend's HTTP door + process lifecycle + inbox
                                            #   appends + read routes. Grows from client-api.
cases/   clients/                           # shared state trees — the real backend↔backend glue
```

**Rules that define the tree:**

- **Naming**: prefix-first — `agent_*` = session-time actor (wake/turn model, conversation, or dispatch lifecycle), `suba_*` = dispatched worker; then what it is.
- **agents/ vs services/ = actor vs capability**, not LLM vs no-LLM: p1 calls an LLM per sheet and is still wholly a service (batch capability, not session actor). p3's services are additionally all LLM-free by design — that's what makes the verifier trustworthy.
- **Runtime vs definitions**: orchestrator/harness/assembler sit at `agents/` root; pN subfolders hold definitions only. **Mechanism as code, policy as data** — stage policy (wake triggers, gate checks, packet recipes) enters the runtime as registration from definitions, never as `if stage == …` branches.
- **Tripwire — no backend-to-backend HTTP, ever.** platform-api and the orchestrator never call each other; they meet at files (`events_inbox.jsonl` in, snapshots out). Load-bearing for single-writer, durability, crash replay (notes2 §9 V8).
- **Migration landmine**: the pN vocabulary is the *reverse* of the current repo (`backend/p3-categorization/`, `backend/p4-reconciliation/`, per-case `cases/<id>/p3|p4/`). The flip is one atomic move; the two numberings never coexist in live code paths. The recon session dir is named `recon/` (not `p3/`) partly to stay unambiguous across the flip. Old `p4-reconciliation/recon/` lifts: `ties.py`→`services/p3-reconciliation/verifier.py`, `models.py`→`contracts/`, `harness.py`/`agent.py` patterns→`agents/`; old `p3-categorization` archives; `client-api` grows into `platform-api`.

---

## 2. What exists and is reused

| Existing | Fate / role in p3 |
|---|---|
| `case.json` manifest | unchanged shape; now *generated from a selection* at Run recon (§4 step 2) |
| raw workbooks (`input/` today) | move to `clients/<client_id>/files/` (per-client repo, files:cases is many-to-many) — the **primary substrate**: CellStore reads xlsx directly because formulas/number-formats/raw text exist in no JSON artifact (p2's `5_formula_edges.json` is confirmed empty; notes2 §2) |
| p1 outputs (`2_schema.json`, `4_clean.json`, …) | profiler semantic starting point; file-pane v1 rendering; cached per content-hash in the prep ledger |
| p2a2 outputs (`2_records_dims.json`, `5_case_all_transactions.json`, shapes) | anchor/dim resolution in the verifier; profiler structure shortcut |
| old p4 `recon/ties.py` | seed code: `_execute` instance loop, `_apply_tolerance`, `_best_offset_key`, `TieInstanceResult` reused; `_resolve_side` (measure-keyed, ties.py:146) replaced by the anchor/selector side spec |
| old p4 `recon/harness.py` + `agent.py` | the subA harness pattern (mediated tool loop, output validation, turn caps, 5-file run persistence; `ai|openai|heuristic` backends — heuristic keeps the test suite LLM-free) |
| old p4 `recon/catalogue.py` | tolerance policies stay authoritative; tie types demote to prompt prior |
| `client-api` (FastAPI, freshness_token memoization) | becomes platform-api |
| `run.py`/`run-config.txt`/Makefile | still drives p1/p2; `make recon case=<id>` runs the orchestrator standalone |

---

## 3. Process topology

Three processes, one shared disk state, no message broker:

```
┌───────────────────────────┐   HTTP    ┌──────────────────┐   reads   ┌───────────────────────────┐
│  frontend (Next.js)        │ ────────► │  platform-api    │ ────────► │  cases/<id>/recon/*       │
│ ┌──────┬──────┬───────┐  │           │  (FastAPI)       │           │  clients/<id>/*           │
│ │ file │ tie  │ chat  │  │           │                  │  appends  ├───────────────────────────┤
│ │ pane │ cards│ sheet │  │           │  POST actions/ ──┼─────────► │  events_inbox.jsonl       │
│ └──────┴──────┴───────┘  │           │  POST chat ──────┘           │  (all human events,       │
└───────────────────────────┘           └──────────────────┘           │   buttons AND chat turns) │
                                                                        └────────────▲──────────────┘
                                                                                     │ single writer
                                                                        ┌────────────┴──────────────┐
                                                                        │  orchestrator (runtime)   │
                                                                        │  `make recon case=<id>`   │
                                                                        │  ├─ agent_intent routing  │
                                                                        │  ├─ agent_recon wakes     │
                                                                        │  ├─ agent_chat replies    │
                                                                        │  └─ suba_* workers        │
                                                                        │     (threads, cap 4)      │
                                                                        └───────────────────────────┘
```

- **platform-api never writes session state.** Its one write path is appending events to the inbox (plus process lifecycle: spawning the orchestrator, enqueueing prep). Everything else is reads of orchestrator-written snapshots.
- **The orchestrator is the single writer** of all session files and consumes the inbox at defined loop points. Sub-agents are worker threads inside it (I/O-bound on LLM calls; `max_concurrent = 4`).
- **Why not a pure chat agent** (state in the transcript, tools inline): the work runs while nobody's chatting (post-approval, ten tie jobs stream for minutes); parallelism doesn't fit one context; transcript-resident tool results get re-sent every turn then summarized away — losing the cell-level detail audits need; and the UI/audit trail render from structured state, never from parsing prose. Chat is the steering wheel; the state files are the codebase (the Cursor analogy, literally).
- Frontend polls on freshness tokens; SSE is a later upgrade prioritized by the chat rail's latency needs.

---

## 4. End-to-end flow

Entrypoint is an explicit **Run recon**, never document arrival.

1. **Upload = filing only.** Files land in `clients/<client_id>/files/` and register in the **prep ledger** `clients/<client_id>/files/manifest.json`, keyed by **content hash**. P1 runs on upload as background prep, output cached under `clients/<id>/prep/p1/<sha256>/` — once per file *content*, ever: re-selection next month or identical re-upload finds `p1.status: done` and skips the slow LLM step; same-name-different-content gets a new hash without clobbering old output (same content-hash idea as notes2 §9 V4 anchors).
2. **Run recon.** User selects client + files + period → `POST /cases` assembles `case.json` from the selection, runs P2a2 (case-scoped — joins across the selected set, so always runs here; caching it would buy little), spawns the orchestrator. One live session per case (409 if running); re-running archives `recon/` → `recon-<ts>/`.
3. **Profiling.** `profiler_scan` (deterministic: header rows, date axes, `stored_as` vs `presents_as`, parse rules with day>12 disambiguation, `parse_confidence`, junk/total rows) + one LLM annotation call per file (semantic labels only; never overrides a deterministic field). Anomaly-note schema per notes2 §4.2 — **data is never normalized upstream**; normalization is transient inside the verifier (notes2 §9 V6), `ambiguous` parse rules emit warnings and block date-keyed alignment until settled.
4. **Coverage plan** (notes2 §4.2b). agent_recon drafts tie families + `missing_document` flags from profiles (deterministic post-check: every profile money-column claimed by ≥1 entry, or one re-prompt, then an `expected_counterpart: unknown` auto-entry). **Proposed as an interactive chat card** — Accept / Modify / Decline; Accept compiles to `approve_plan`. The only blocking gate in the session; after it, deviations proceed without re-gating.
5. **The tie loop** (§6–§8): agent_recon queues dispatches → suba_tie workers run in parallel → outcomes land as findings-log digests → code auto-nets residuals → agent_recon wakes per policy → cross-tie resolution → human confirms/hints stream in throughout.
6. **Mid-session documents**: a `missing_document` entry is satisfied by picking an already-filed repo document into the case or uploading a new one (`POST /cases/{id}/recon/files`) — re-profiles, re-opens affected entries; no restart.
7. **Termination**: done = every coverage-plan entry terminal (`tied | waived | missing_document | open_exception`) — the accountant's checklist. Output substrate: `confirmed` + findings + audit log. (Categorization-derivation from confirmed ties: p4, out of scope.)

---

## 5. Storage layout

The `recon/` session is organized into **four tiers by lifecycle**, plus one derived view. The tier a file lives in — not just its name — declares how it is treated: what is ground truth, what is disposable, what carries to the next run. **Folders encode lifecycle and work-unit identity; provenance is carried inside each file (§5.2), never in the path** — which is why no directory is named after an actor.

```
clients/<client_id>/
  files/<file>.xlsx                     # the repo
  files/manifest.json                   # prep ledger (hash-keyed)
  prep/p1/<sha256>/                     # cached P1 output per content
  memory.json                           # cross-case client memory (later phase; human-confirmed only)

cases/<case_id>/
  case.json                             # the selection
  p1/  p2a2/                            # per-case prep artifacts (existing conventions)
  recon/                                # the session (named recon/, not p3/ — see §1 landmine)

    # ── LOG ─ append-only ground truth. Never overwritten. The accrued audit + harness-debug
    #         corpus: every improvement of the harness is mined from here, so nothing is pruned.
    log/
      audit_log.jsonl                   #   THE decision log: every mutation, actor-ref'd, seq'd (replay source)
      events_inbox.jsonl                #   mailbox: raw human inputs, pre-validation (per session)
      chat.jsonl                        #   presentation stream: user turns, agent replies, narration
      findings_log.jsonl                #   the blackboard (§8): digests only, cursor-read
      session_history.jsonl             #   every session revision (snapshot/session.json is just its tail)
      notes_history.jsonl               #   every notes append/consolidation, full-text
      hypotheses_history.jsonl          #   every hypothesis lifecycle transition (pending→active→demoted)

    # ── SNAPSHOT ─ disposable materialized "latest" views. Rebuildable by replaying log/.
    #              The ONLY prunable tier (safe to .gitignore / regenerate).
    snapshot/
      session.json                      #   current state: revision, phase, pool, confirmed, rejected,
                                        #     findings, plan_status, pending_questions, budgets, applied ids
      notes.md                          #   agent_recon's current narrative memory (latest consolidation)
      hypotheses.json                   #   current executable memory (test_specs, support counters)

    # ── CASE-MEMORY ─ carries forward: the next run loads these as input; destined for the
    #                  p1/p2-style persistent store (profiles → p1, plan/index → case record).
    case-memory/
      coverage_plan.json                #   the approved plan (promoted from work/plan/ on approval)
      value_index.json                  #   cellstore lookup, content-hash-stamped against selected files
      profiles/<file>.json              #   merged profile (deterministic fields + LLM semantics)
      profiles/_llm/<file>.1_in.json    #   annotation call capture (exact request)
      profiles/_llm/<file>.2_out.json   #   annotation call capture (raw response)

    # ── WORK ─ immutable evidence bundles, one dir per unit, named by WHAT the unit is (not who
    #          ran it — that's in the file header). Written once at commit, never edited.
    work/
      plan/                             #   coverage-plan drafting cycle: 1_input.json, 1.1_llm_in.json,
                                        #     1.2_llm_out.json (reprompt → *_r2), 2_draft.json
      recon/<seq>/                      #   one dir per agent_recon CYCLE (formerly "wakes/" — renamed
                                        #     because a wake can target any actor; "wake" is now only a
                                        #     trigger field in 1_input.json): 1_input.json (log tail +
                                        #     session digest + notes rev), 1.1_llm_in.json, 1.2_llm_out.json,
                                        #     2_actions.json, 3_commit_report.json
      tie/<tie_id>/a<attempt>/          #   one dir per subA dispatch ATTEMPT. tie_id = tie-001, tie-002…
                                        #     (crosstie = xtie-001). a1, a2 on re-dispatch/requeue —
                                        #     never overwritten: 1_dispatch.json, 2_transcript.json,
                                        #     2.1_llm_in.json, 2.2_llm_out.json, 2.5_gate.json, 3_outcome.json
      chat/<event_id>/                  #   one dir per agent_chat turn: 1_input.json, 1.1_llm_in.json,
                                        #     1.2_llm_out.json, 2_reply.json (reply + compiled action proposals)
      intent/<event_id>.json            #   per routed event: fast_path | classified, llm_in/out inline

    # ── DERIVED ─ regenerable convenience view (fits the snapshot tier's disposability).
    audit_combined.json                 #   log/ + work/ merged into ONE chronological stream, each entry
                                        #     annotated {what, produced_by, actor, model} then the source
                                        #     JSON appended verbatim under `content` (§5.3)
```

**The accrual principle (event-sourcing).** Append-only logs are the source of truth; every "current state" file is a materialized view that can be rebuilt by replaying its history. Anything mutable therefore has *two* homes: its `*_history.jsonl` in `log/` (durable — this is the corpus the harness is improved from) and its snapshot in `snapshot/` (disposable — just the tail). This is the load-bearing rule for the debug corpus: `session.json` advancing rev 1→38 must never destroy revs 1–37; they live in `session_history.jsonl`. Concretely — durable = `log/` + `work/` + `case-memory/`; disposable = `snapshot/` + `audit_combined.json`.

Division of the three human-event streams (all under `log/`) — same event, three projections:

| File | Answers | Nature |
|---|---|---|
| `log/events_inbox.jsonl` | what did the human send, in what order? | mailbox — raw, pre-validation; consumed by cursor, never edited; makes crash recovery a re-read |
| `log/audit_log.jsonl` | what actually happened, and why? | the decision log — every mutation with `actor` refs back to event ids |
| `log/chat.jsonl` | what does the conversation look like? | rendering for the chat rail |

### 5.1 Output files by component (incl. LLM audit captures)

**The audit rule, generalized from the existing repo convention** (p1's `5_llm_in/5_llm_out`, old p4's `2.1/2.2_llm_*`): **every LLM call site persists its exact input and raw output — captured *before* any parsing.** `llm_in` = the verbatim request (`{model, system, messages, tools}`); `llm_out` = the raw API response(s), an array when a run spans multiple turns. Capture-before-parse means a parsing bug can never destroy the evidence of what the model actually said. Deterministic components have no llm files — their audit trail is the seq-ref'd `audit_log` plus their own outputs, which are recomputable.

| Component | Writes | LLM captures |
|---|---|---|
| **platform-api** | appends to `events_inbox.jsonl`; `case.json` on `POST /cases`; `clients/<id>/files/manifest.json` entries on upload | — |
| **p1-extraction** (service) | `clients/<id>/prep/p1/<sha256>/`: `1_fidelity.json`, `2_schema.json`, `3_result.json`, `4_clean.json` (existing five-file shape, relocated to the hash-keyed cache) | `5_llm_in.json`, `5_llm_out.json` (existing convention, kept) |
| **p2-case-prep** (service) | `cases/<id>/p2a2/*` — existing artifacts unchanged (`1_records` … `5_case_all_transactions`, shapes, formula edges) | — |
| **cellstore** | `case-memory/value_index.json` (rebuilt at session start; content-hash-stamped against the selected files) | — |
| **profiler_scan** (service) | `case-memory/profiles/<file>.json` — deterministic fields (structure, date axes, anomaly notes, parse rules/confidence); `warning` findings for `ambiguous` parse rules | — |
| **profiler annotation** (agent-side pass) | merges `semantics.*` fields into the same profile JSON (never overwrites a deterministic field) | `case-memory/profiles/_llm/<file>.1_in.json`, `.2_out.json` — one pair per file |
| **coverage planner** | `work/plan/1_input.json` (profiles digest + case + catalogue prior + client hints), `2_draft.json`; promoted to `case-memory/coverage_plan.json` on approval; plan edits thereafter mutate `coverage_plan.json` via audit-ref'd commits | `work/plan/1.1_llm_in.json`, `1.2_llm_out.json`; reprompt (orphan money-columns check) adds `_r2` suffixed pair |
| **agent_recon** (per cycle) | `work/recon/<seq>/`: `1_input.json` (the assembled cycle context: log tail slice, session digest, notes revision ref — the wake trigger is a field here), `2_actions.json` (the validated action list it returned), `3_commit_report.json` (what the orchestrator actually applied — accepted/rejected per action, with reasons) | `work/recon/<seq>/1.1_llm_in.json`, `1.2_llm_out.json` |
| **agent_intent** (per routed event) | `work/intent/<event_id>.json` — route taken (`fast_path` \| intent label), and for stage-2: the llm_in/llm_out inline (single small call; a dir per event would be noise) | inline in the same file |
| **agent_chat** (per turn) | `work/chat/<event_id>/`: `1_input.json` (chat window + state digest + focused_entity resolution), `2_reply.json` (reply text + compiled action proposals + their validation results); the reply row itself lands in `log/chat.jsonl` | `1.1_llm_in.json`, `1.2_llm_out.json` |
| **assembler** | `work/tie/<tie_id>/a<attempt>/1_dispatch.json` — the complete packet, byte-for-byte what the subA received; header `actor` = the subA it is assigned to (§5.2) | — |
| **suba_tie / suba_crosstie** (via harness) | same tie dir: `2_transcript.json` (every turn: tool calls, mediated results, injected hypothesis refreshes), `2.5_gate.json` (the mechanical review: schema/evidence results + the re-execution diff — reported vs re-run numbers), `3_outcome.json` (the accepted or forced outcome) | `2.1_llm_in.json`, `2.2_llm_out.json` (arrays — one element per turn) |
| **verifier / residuals** (services) | no files of their own — verify results embed in outcomes and `2.5_gate.json`; `net_residuals` results become `residual_correlation` entries in `log/findings_log.jsonl` | — |
| **orchestrator** | `snapshot/session.json` (atomic) + `log/session_history.jsonl`, `log/audit_log.jsonl`, `log/findings_log.jsonl`, `log/chat.jsonl` narration rows, `snapshot/hypotheses.json` + `log/hypotheses_history.jsonl`, notes commits (`snapshot/notes.md` + `log/notes_history.jsonl`) — sole writer of all of them | — (it never calls an LLM itself) |
| **audit_combiner** (derived, §5.3) | `audit_combined.json` — regenerated from `log/` + `work/`; carries no new information | — |
| **session close** | archive `recon/` → `recon-<ts>/` on re-run; `clients/<id>/memory.json` updates (later phase, human-confirmed entries only) | — |

Retention: the durable tiers (`log/`, `work/`, `case-memory/`) are per-session and archived whole with `recon-<ts>/` — nothing is pruned mid-session; `snapshot/` and `audit_combined.json` are derived and regenerable. Attempt dirs (`a1`, `a2`, …) are never overwritten: a re-dispatch after PARK or requeue is a new attempt with its own full capture set, so the sequence "attempt 1 parked on q-07 → answered → attempt 2 succeeded" is reconstructible file-by-file.

Coverage guarantee worth stating explicitly: **the LLM call sites in this design are exactly seven** — p1 extraction, profiler annotation, coverage planning, agent_recon cycles, agent_intent stage-2, agent_chat turns, subA harness turns — and each row above assigns its capture files. A new component that calls a model without an llm_in/llm_out home should fail design review by construction.

### 5.2 Provenance headers (who produced it, for whom)

Every JSON artifact carries a provenance header so a reviewer never has to infer origin from the path — the folder says *what* and *which unit*, the header says *who*. Three keys, applied uniformly:

| Key | Meaning | On which files |
|---|---|---|
| `produced_by` | the actor that wrote this file — one of `orchestrator`, `assembler`, `coverage_planner`, `profiler_scan`, `profiler_annotation`, `agent_recon`, `agent_intent`, `agent_chat`, `suba_tie`, `suba_crosstie`, `cellstore`, `verifier`, `residuals`, `intent_parser` | **every** file |
| `actor` | the actor this file is *directed to* — the dispatch assignee, or the recipient/consumer of an LLM turn | dispatch + every `llm_in`/`llm_out` (the "for"/"from" pairing: `llm_in` → `produced_by: assembler, actor: <the subA/agent it feeds>`; `llm_out` → `produced_by: <that same role>, actor: orchestrator`) |
| `model` | the model id that ran the call | **every** `llm_in`/`llm_out` (kept on both) |

`llm_in`/`llm_out` files that are currently bare arrays (`work/tie/*/2.1_llm_in.json`, `2.2_llm_out.json` — one element per turn) gain a wrapping object: `{produced_by, actor, model, turns: [...]}`, so the header rule holds without losing the per-turn array. Deterministic outputs (`value_index.json`, `2.5_gate.json`, outcomes) carry `produced_by` only.

### 5.3 The combined audit stream (`audit_combined.json`)

For audit review and harness-debugging replay, `log/` and `work/` are merged into a single chronological array. Each entry is annotated then has its source file appended verbatim:

```json
{ "seq": 48, "ts": "…T09:08:20+08:00",
  "what": "gate", "produced_by": "verifier", "actor": "orchestrator",
  "source": "work/tie/tie-001/a1/2.5_gate.json",
  "content": { …the entire original file, byte-for-byte… } }
```

`what` is the artifact kind (`event`, `dispatch`, `llm_in`, `llm_out`, `transcript`, `gate`, `outcome`, `wake_input`, `actions`, `commit_report`, `plan_*`, `intent`, `chat_*`). Ordering: each `work/` unit anchors to its dispatch/cycle timestamp in `audit_log.jsonl`, and intra-unit order comes from the numeric filename prefix (`1_` → `2.1_` → `2.2_` → `2.5_` → `3_`). The stream is derived and disposable — regenerated from ground truth, never hand-edited — so it reads top-to-bottom as the whole session timeline without any file having to carry its own `ts`.

---

## 6. Memory subsystem

| Layer | File | Format | Writer | Notes |
|---|---|---|---|---|
| Executable memory — hypotheses (`test_spec`), hints (suppressive/additive/parametric), tie anchors | `snapshot/hypotheses.json` (+ `log/hypotheses_history.jsonl`) | JSON | orchestrator only; tools *propose*, code validates+commits; LLM never writes | must be runnable/enforceable by code: harness executes test_specs (turn-0 prework), suppressions get V3 ceremony + shadow mode, anchors re-verify by content hash (V4) |
| Narrative memory — agent_recon's running understanding, open-residuals table, per-family status, pending questions | `snapshot/notes.md` | markdown | agent_recon (via its cycle output, committed by orchestrator) | append during session; **consolidate** (clean rewrite) at session end / size threshold; the continuity mechanism across cycles |
| Memory history | `log/notes_history.jsonl` | JSONL | orchestrator | every append/consolidation as a full-text revision; kept in production — answers "what did the agent believe when it confirmed this?" |
| Session state | `snapshot/session.json` (view) + `log/session_history.jsonl` (accrual) | JSON snapshot + revision | orchestrator, atomic replace | snapshot is the tail; the history log is the durable record (§5 accrual principle) |
| Audit | `log/audit_log.jsonl` | JSONL, monotonic seq | orchestrator, append+fsync | replay source |
| Sub-agent memory | — | **none across dispatches** | — | within-run = its transcript (persisted for audit, never re-fed); continuity on re-dispatch rides in the packet; discoveries persist as *shared, code-validated* outputs — a private notes file would have hidden the Alipay-lag find from other ties |
| Client memory (cross-case) | `clients/<id>/memory.json` | JSON | orchestrator at session close | later phase; hints with provenance + confirmed-tie semantic anchors, keyed by structural fingerprint; human-confirmed entries only; inherited hints re-validate (V3) |

The rule that decides format: **if a human forgetting to re-read a sentence would break something, it must be JSON and run by code; if it's context for the model's own reasoning, markdown.**

---

## 7. The agents

### 7.1 agent_recon — event-driven decider

Does not exist between wakes. A **wake** = one bounded LLM run assembled by the orchestrator: input = findings-log tail since cursor + session digest + `notes.md`; output = actions (dispatch queue, hypothesis commits, answers to parked questions, `ask_user*` calls, plan edits, notes update). Its job is *deciding*, never grinding — deep analysis lives in sub-agents; the wake stays small regardless of pool size because the log carries digests.

**Wake policy** (option 4, modified — no debounced middle class):

| Trigger | Behavior |
|---|---|
| `question_for_recon` (parked subA) | wake now |
| `hypothesis_proposed` | wake now |
| `residual_correlation` (auto-emitted by code, §8) | wake now |
| human action (answer, hint, plan edit, confirm/reject) | wake now |
| `BUDGET_EXHAUSTED` / `INVALID_OUTCOME` / forced timeout outcome | wake now |
| **batch done** — every dispatched proposal in the current batch terminal | wake |
| pool empty (endgame: cross-tie assembly, escalations, notes consolidation) | wake |
| `tie_outcome`, findings, progress lines | never wake on their own — read at the next wake |

Edge rules: (1) **slot refill needs no wake** — the batch is the ready queue decided at the last wake; the orchestrator auto-fills freed slots deterministically; (2) **PARKED counts as terminal** for batch-done (its immediate wake already fired; batch-done means "nothing running", not "everything solved"); (3) **stuck dispatches** get a deterministic wall-clock timeout (~10 min: kill → requeue once → forced timeout outcome, immediate-class) instead of heartbeat wakes. Guardrails: never two agent_recon runs concurrently (triggers coalesce into one follow-up wake — decisions get a total order); immediate ≠ one-run-per-event. Accepted consequence: no mid-batch adaptive scheduling — anything that would justify re-planning mid-batch is already immediate-class.

**Tools** (closed list):

| Tool | Notes |
|---|---|
| `get_prepared_data(files)` | Sheet Profile preferred (folds p1 schema + p2 shape/dims + anomaly notes); raw p1/p2 JSON if profile unbuilt; `status: missing` per file otherwise. Fetch-or-report-missing in one call |
| `request_prep(files)` | harness enqueues the pipeline run; completion arrives as an event. Never raw HTTP from the model |
| `ask_user(text)` | open-ended; **non-blocking**: registers in `session.pending_questions` with a `question_id`; agent moves on |
| `ask_user_choice(text, options, allow_other)` | closed/choice questions; generalizes the plan card (Accept/Modify/Decline = a choice question) |
| `subA_tie(tie_spec, sheets, guidance, answers?)` | fire-and-forget dispatch; wake output is a queue |

**Hard boundary (mandatory): agent_recon has no raw-file or CellStore access, ever.** `get_prepared_data` is its only window onto case materials. Rationale: context economy (it juggles nine ties; it must never carry a raw sheet dump), injection hardening (everything it sees passed P1→P2→Profile reshaping; notes2 §4.3's "sheet content is data" is easiest to guarantee when the model literally cannot open a sheet), and prep as single source of truth (an unprepped file is *invisible*, not visible-but-degraded). Sub-agents and the profiler keep raw access — the boundary is this agent's tool surface, not a system-wide ban.

### 7.2 agent_intent — routing (owned by the orchestrator)

The orchestrator classifies every inbound event; agent_recon never routes. Stage 1 deterministic fast paths, no LLM: plan-card buttons; `focused_entity`-scoped one-word verbs; **any event with a `question_id` matching `session.pending_questions`** — i.e. every `ask_user*` answer including free-text "other" — goes straight to agent_recon as an immediate wake. The orchestrator still does its deterministic work on the fast path (pending check — stale answers delivered with a `stale` marker, never dropped; option validation; idempotency; audit; the wake). Stage 2, one cheap LLM classification for unprompted chat: `recon_action` (only this reaches recon machinery) · `state_question` · `file_question` · `plan_response` · `out_of_scope`. Intent stamped on the chat row.

Invariants: **classification failure degrades toward answering, never acting**; and **routing determines who interprets — commit validation determines what may change state.** The mixed-content answer proves the fast path safe: "it's debit — oh and ignore CV50 entirely" skips the classifier, but the suppressive hint agent_recon reads out of it still gets the full V3 ceremony on the commit path. That separation is what makes any fast path safe by construction.

### 7.3 agent_chat — the conversational face

Invoked per chat-classified turn from the drain step. Cannot mutate state: outputs are replies into `chat.jsonl` and structured action proposals through the same validation as buttons (a stale revision comes back as a chat reply — "that tie changed since you saw it"). Context: recent chat window + state digest + read tools for drill-downs ("why didn't Feb 5 match?" answered by reading `work/tie/tie-004/a1/3_outcome.json`, replying with deep-link chips). Hint capture: classifies natural-language instructions into V3's taxonomy; suppressive ones get the consequence played back for confirmation as one chat exchange. Routine narration ("wave started: 5 ties dispatched") is deterministic templates from audit events — no LLM; the model writes only replies and milestone summaries.

### 7.4 suba_tie / suba_crosstie — the workers

**Harness genus**: p4's Sub-R pattern — one LLM role inside a bounded, mediated code loop. Not plan-execute, not generator-critic (the critic is mechanical, runs once at exit), not ReAct-with-reflection.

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
                                             #   verify_tie; numbers must reproduce exactly;
                                             #   explanations must match logged test results)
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

Only Exit 1 is success. Deliberate properties: the model can't end the run on its own terms except by parking (its "final answer" is a request the gate may refuse); the gate is not an iterative refinement partner (an outcome failing re-execution twice means arithmetic confusion — more self-revision yields plausible wrongness; fail fast, every non-success exit is immediate-class, agent_recon decides: re-dispatch with guidance, split the tie, escalate). No LLM reviewer in the base loop because verdicts are re-executable and narratives never gate state; an adversarial verifier stays a possible add-on. State protection is layered: the gate protects *quality*; the commit path protects *state* (outcomes only become log digests — pool→confirmed still requires the human path).

**Tools** (closed list): `get_profile` · `read_cells` (≤500 cells/call — the raw access agent_recon is denied) · `resolve_formula` (depth ≤5) · `reverse_lookup` (≤3/dispatch, ±35d window, scoped per V2) · `verify_tie` (day grain forced when both sides carry day axes, V1) · `test_hypothesis` · `propose_hypothesis` (pending until orchestrator commits) · `emit_finding` (dedup-keyed) · `ask_recon_agent` (ends the run → PARKED) · `budget_status`. NOT available: `ask_user` (agent_recon owns the human channel), `subA_tie` (no recursion), `net_residuals` (cross-tie by definition — only suba_crosstie gets it, with every family's residuals + full case map in its packet), any write. Raw access is CellStore-scoped to the case's files: global reach *within* the case (how TIE-6 found the Alipay column outside its own tie), nothing beyond.

**Memory**: within-run = transcript (persisted, never re-fed); across runs = none, by design (killable, single-writer, discoveries must be shared).

**Why per-tie workers at all** (challenged on the Feb 5/11 cross-sheet evidence; upheld): ~90% of the simulation's work was genuinely local (TIE-4 22/28 days seeing two sheets; TIE-6 26/28); the cross-tie pattern lived in the *residuals*, which are tiny and cheap to join after the parallel stage; and scoping is prompt-side, not reach-side — reverse_lookup spans the whole case. Guards: case map in every packet; a structured residual escape hatch (a subA never solves a neighbor's tie); the cross-tie stage is mandatory, where Feb 5/11-class discoveries happen *by design*.

### 7.5 The Assembler — packet construction (runtime, deterministic)

From agent_recon's view, `subA_tie` is a normal tool call; the Assembler is the ~200 lines that turn its args into the sub-agent's first prompt — the prompt-composition step every sub-agent system has invisibly, named here because it carries rules. Packet split:

```json
{ "produced_by": "assembler", "actor": "suba_tie",   /* §5.2 provenance header */
  "tie_id": "tie-006", "attempt": 2,
  "task": {      /* authored by agent_recon = the subA_tie args */
    "objective": "verify_and_diagnose | cross_tie_resolve",
    "tie": {"relationship_type":"…","lhs":"<side-spec>","rhs":"<side-spec>",
             "align_on":["period"],"grain":"day","tolerance_policy":"exact"},
    "sheets": ["…"], "guidance": "watch for tender swaps with MYDEBIT",
    "answers": [{"question_id":"q-07","text":"staff meal vouchers, not revenue"}] },
  "context": {   /* attached by the Assembler at LAUNCH time */
    "profile_slices":"…", "case_map":"…",
    "hypotheses":[{"id":"hyp-alipay-lag","statement":"…","support":"26/28"}],
    "hypothesis_test_results":["…"], "hints_in_scope":["…"],
    "prior_attempt":{"park_reason":"…","call_log_digest":"…"} },
  "budgets": {"turns":12, "tool_calls":10, "reverse_lookups":3} }
```

Why not "straight assign" (agent_recon authoring full context): it *can't* (raw-file ban; hypothesis test results don't exist until turn 0); LLMs are bad copy machines; rules like "every packet carries the case map" survive only in code; and **decision time ≠ launch time** — the queue is decided at one wake, slots free over minutes, packets must fold in hypotheses committed after the wake ended. Assembly targets: subA packets (slicing = the token-discipline chokepoint), agent_recon wake context (digests + resolved `focused_entity`), coverage-planner input (the only whole-profile consumer). Every packet persists as `work/tie/<tie_id>/a<attempt>/1_dispatch.json` → byte-for-byte replayable.

### 7.6 Orchestrator loop (runtime)

```
start → profile → plan → [gate: plan approval] → loop:
  1. drain events_inbox since cursor
       fast-path events (question_id / buttons) → validate (pending, options, idempotency,
         revision) → apply or stale-mark → audit
       chat turns → agent_intent classify → agent_chat reply and/or compiled actions →
         same validation path
  2. cancellations: a hint/redirect touching an in-flight dispatch sets its cancel flag;
       proposal re-queued with updated context
  3. commit finished workers: outcome digest → findings_log; hypothesis proposals →
       validate test_spec runs → commit (pending→active at support ≥2; demotion re-queues
       prior auto-resolutions); findings → session; auto-run net_residuals on any
       residual-bearing outcome → emit residual_correlation when a day carries unexplained
       amounts in ≥2 families
  4. evaluate wake triggers (§7.1 table) → at most one agent_recon run; apply its actions
       through the same validated commit path
  5. schedule: fill free slots (≤4) from the standing queue; enforce per-dispatch
       wall-clock timeouts
  6. atomic snapshot write (tmp+rename), audit append+fsync
  7. all plan entries terminal and inbox empty → phase closed; else sleep(2s) → loop
```

Crash recovery: replay snapshot + inbox (idempotent event ids); in-flight dispatches simply re-run (workers stateless; `work/tie/` dirs get attempt suffixes). LLM failures inside a worker: 3 retries w/ backoff → soft-fail → requeue once → open_exception.

---

## 8. The findings log (blackboard)

Sub-agents never report into anyone's context and never write shared files. A worker *returns* its outcome; the **orchestrator commits a digest** (single writer preserved) to `log/findings_log.jsonl`; agent_recon cursor-reads the tail at each cycle. Digest discipline is make-or-break: a few hundred bytes per entry, `detail` pointers into `work/tie/`.

```jsonl
{"seq":41,"type":"tie_outcome","tie":"tie-004","verdict":"MATCHED_WITH_EXPLANATIONS",
 "match":"25/28","residuals":[{"day":"2026-02-05","diff":521.00},{"day":"2026-02-11","diff":947.00}],
 "detail":"work/tie/tie-004/a1/3_outcome.json"}
{"seq":42,"type":"hypothesis_proposed","id":"hyp-alipay-lag","support":"26/28"}
{"seq":43,"type":"question_for_recon","from":"tie-006","q":"is CV50 a tender or a discount voucher?"}
{"seq":57,"type":"residual_correlation","days":["2026-02-05","2026-02-11"],
 "families":["card-credit","card-debit","wallet"],"totals":[1736.00,2051.00]}
{"seq":61,"type":"user_answer","question_id":"q-07","answer":{"choice":"other","text":"…"}}
```

`residual_correlation` is emitted by *code* (auto `net_residuals` on every residual-bearing commit — equal-and-opposite swap days net out automatically): relying on the LLM to notice a pattern spread across wakes works in a demo and silently fails in production; here agent_recon is woken *with the discovery already made*. Hypothesis flow needs no barriers: proposals commit immediately; in-flight workers pick them up at turn boundaries; "waves" are emergent, not scheduled phases.

**Q&A lifecycle** (ask → answer, fully recorded): on ask — `session.pending_questions[]` entry (with `origin` linking a parked proposal + its findings seq), chat card, `question_asked` audit event. On answer — inbox raw event; `question_answered` audit (stale-marked if the question closed meanwhile); pending entry updated inline; user turn in chat; **`user_answer` findings entry** (keeps the log the single read stream) → immediate wake. Downstream: re-dispatch carries the answer *inside the packet* (replayable); durable knowledge distills into notes.md; standing rules become hint proposals via the commit path. Every hop refs the previous (question_id ↔ seqs ↔ event_id) — any answer-driven decision walks back to the human's own words.

---

## 9. Services (p3)

- **cellstore.py** — one instance per case; each selected workbook opened twice (`data_only=True` values; formulas) + `number_format` per cell (the `A703` "1-Mar-26" display trap); range reads capped at 500 cells; plus the **ValueIndex**: one build-time pass, `round(value,2)` → `[(file,tab,addr,row_date)]`, persisted — makes `reverse_lookup` O(1).
- **verifier.py** — kept from old ties.py: the per-key instance loop + one-sided accounting, `_apply_tolerance` (extended to typed verdicts: `explained_rounding` requires attribution to a named cell, `fee_explained` against per-instrument rates harvested from the client's own fee formulas, `lag_explained`, `genuine_variance` — notes2 §9 V6), `_best_offset_key`, `_MIN_CHECKED/_CONFIRM_SCORE` (0.9 for composite sides, V1). New: the anchor/selector/transform **side spec** resolver (semantic anchors + `file_sha256` + content hashes, V4; transient normalization per profile parse rules, refusing `ambiguous`; every resolved address recorded into `cell_refs` — what the tie card's drill and file-pane highlighting render). Also hosts the gate's re-execution check.
- **residuals.py** — `net_residuals` + correlation thresholds (§8).
- **profiler_scan.py** — deterministic profile builder (§4 step 3); the LLM annotation half lives in agents.
- **session_store.py / findings_log.py / memory_store.py** — the single-writer file stores: atomic snapshot, append-only logs, notes + history, hypotheses lifecycle (pending → active at support ≥2 → demoted on contradiction, demotion re-queues prior auto-resolutions).
- **p1-extraction / p2-case-prep** — moved as-is; wrapped by a thin invocation layer + the hash-keyed prep ledger.

`contracts/` holds the schemas all parts import: dispatch packet, outcome (verdicts: `MATCHED, MATCHED_WITH_EXPLANATIONS, GENUINE_VARIANCE, TAXONOMY_GAP, LABEL_MISMATCH_RESOLVED, STRUCTURAL_MISPARSE_RESOLVED, BUDGET_EXHAUSTED, PARKED, INVALID_OUTCOME`), findings-log entries, session shape, event envelope, plan entries, hypothesis records — plus the validation the orchestrator runs on all of them.

---

## 10. platform-api & UI

```
POST /clients/{id}/files          upload into the repo (filing only)
GET  /clients/{id}/files          repo listing + per-file prep status (from the ledger)
POST /cases                       THE entrypoint: {client_id, period, files[]} → assemble,
                                  prep-check (422 lists unprepped), spawn orchestrator (409 if live)
POST /cases/{id}/recon/files      add a repo file to a running case (missing_document flow)
GET  /cases/{id}/recon/session    snapshot + freshness token
GET  /cases/{id}/recon/plan       coverage plan
GET  /cases/{id}/recon/ties/{p}   outcome (day grid + cell_refs + narrative)
GET  /cases/{id}/recon/followups  derived: escalations + variances + findings ≥ warning + missing docs
GET  /cases/{id}/recon/chat?since chat tail
POST /cases/{id}/recon/actions    append event (source: button) — 202 always; validation is
                                  the orchestrator's job
POST /cases/{id}/recon/chat       append event (source: chat; carries focused_entity, question_id?)
```

**UI = client dashboard + three-pane recon page.** Dashboard: repo, prep states, Run recon selector, past runs. Recon page: **file pane** (extracted files rendered as read-only spreadsheets; v1 from p1 `4_clean.json`, upgraded to a CellStore-backed grid the moment address-faithful cross-highlighting matters — clicking any cell ref in a tie card or chat chip lights up the actual cells); **workspace** (plan-status strip of per-entry chips, then one card per tie job, streaming top-to-bottom, advancing in place: proposed → verifying → outcome with day-grid strip, per-day drill, verdict-specific footer — one-click confirm / scoped client question with draft text / grant-budget prompts; finding cards interleave; a "needs me" filter collapses to cards awaiting the human); **chat sheet** (collapsible; the plan card lives here; narration, Q&A, hints; entity chips deep-link cards and cells). The day grid costs zero new computation — it is the verifier's `instances[]` plus `cell_refs`.

---

## 11. Build order

1. **contracts/ + services/p3: cellstore (+ValueIndex) + verifier with the new side resolver** — CLI-verify hand-written proposals for chua TIE-1/2/3. Reuses ties.py internals.
2. **profiler_scan + profile fixtures** for the four chua files (incl. anomaly notes).
3. **agents runtime (orchestrator/harness/assembler) + suba_tie + findings log + wake policy** — heuristic backend replays notes2 §7 as the acceptance fixture: plan of 4 families + 1 `missing_document` (ONLINETRANSFER); TIE-1/2/3 MATCHED exact; card family MATCHED_WITH_EXPLANATIONS (3 swap days) + Feb 5/11 escalations via residual_correlation; TNG 26/28 under hyp-alipay-lag; findings B19/A17/L40/E22. Coverage plan auto-approved at this stage.
4. **platform-api routes + inbox + agent_intent/agent_chat + the recon page** (file pane v1, tie cards, chat sheet with plan card).
5. **Cross-tie (suba_crosstie) + hypothesis-store hardening + audit view + client memory scaffold.**

Out of scope here: p4 categorization (and JE building/posting beyond it), cross-case memory beyond the scaffold, SSE (polling first).
