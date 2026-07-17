# Recon Session — Technical Architecture

Status: draft v1, 2026-07-17.
Companion to [notes2.md](notes2.md): that doc is the *why* (design rationale, vulnerabilities V1–V8, simulation evidence §7); this doc is the *how* — processes, storage, loops, tools, memory, parallelism, and how it lands in this repo. Where a knob's rationale lives in notes2 §9, this doc just states the chosen value and points there.

---

## 1. What we already have, and where each piece is used

Inventory of existing artifacts/services and their role in the recon architecture. Paths are per-case under `cases/<case_id>/` unless noted.

| Artifact / service | What it is | Useful? | Used at which part |
|---|---|---|---|
| `case.json` | Manifest: case_id, client_id, period, `files[]` with outlet tags, client/user notes | **Yes** | Session bootstrap (§5 step 1); the `files[]` list seeds profiling; `period` bounds every date window |
| `input/<file>.xlsx` → becomes `clients/<client_id>/files/` | The raw client workbooks themselves (today a flat `input/` dir; §3 moves them into a per-client file repo) | **Yes — primary substrate** | CellStore (§6.1) reads these directly. This is a shift: today's P4 never touches the xlsx, only JSON; the new verifier/tools read raw cells because P1 doesn't emit formulas |
| p1 `r_<file>/1_fidelity.json` | Per-sheet extraction fidelity check | Marginal | Profiler sanity signal only |
| p1 `r_<file>/2_schema.json` | LLM-inferred per-sheet schema (header shape, column meanings) | **Yes** | Profiler (§6.2) uses it as the *semantic* starting point — it already answers "which columns are tenders" |
| p1 `r_<file>/4_clean.json` | Extracted values keyed sheet → date → column | **Yes** | Cross-check for the profiler's deterministic scan; NOT the verify substrate (it has no cell addresses, no formulas, no raw text forms) |
| p2a2 `1_records.json` / `2_records_dims.json` / `3_records_values.json` | Flat records with dims and source coordinates | **Yes** | Anchor resolution (§6.7): maps a (file, tab, cell) to its dims (period, outlet) without re-deriving |
| p2a2 `5_case_all_transactions.json` | The flat transaction table (P3-free version of the fact table) | **Yes** | Seed for `verify_tie`'s side resolver where selectors are row-range shaped |
| p2a2 `5_case_shape.json` / `4_folded_shape.json` | Human-recognizable sheet shape | **Yes** | Profiler input (structure detection shortcut) |
| p2a2 `5_formula_edges.json` | Intra-sheet formula parent/child links | **Not yet** — confirmed empty (`edges: []`, notes2 §2) | Once P1 emits formula text this replaces half of `resolve_formula`'s live openpyxl walks. Until then: unused |
| p3 outputs (`4_pattern_decisions.json`, registry) | Pre-assigned measures | **No** (removed from critical path, notes2 §2) | Only the registry vocabulary survives, later, as categorization-derivation input |
| p4 `recon/ties.py` | Deterministic tie executor | **Yes — seed code** | `_execute`, `_apply_tolerance`, `_best_offset_key`, `TieInstanceResult` accounting reused verbatim in the new verifier (§6.7); `_resolve_side` (ties.py:142) replaced |
| p4 `recon/catalogue.py` | Closed tie-type library + named tolerance policies (`input/tie_catalogue/`) | **Yes, demoted** | Tolerance policies stay authoritative; tie types become prompt prior for the planner/proposer, not a constraint |
| p4 `recon/harness.py` | Sub-agent harness: tool mediation (`call_tool`), output validation, turn caps, `persist_run` | **Yes — pattern to port** | The tie sub-agent harness (§6.5) is this file re-keyed from exception_ids to tie proposals |
| p4 `recon/agent.py` | LLM turn loop, 3 backends (`ai` = Anthropic, `openai`, `heuristic`), tool-schema declarations | **Yes — pattern to port** | Same backend switch, same `_SYSTEM`+tools shape, for both the matching agent and tie sub-agents |
| p4 `recon/tools.py` | Read-only tool registry (`find_amount`, `compare`, `drill`, …) with `ToolContext` scoping | **Yes — extended** | `find_amount` is the embryo of `reverse_lookup`; `compare` is the embryo of ad-hoc `verify_tie`. New registry in §6.6 |
| `backend/client-api` (FastAPI) | Read layer over case dirs, memoized on `freshness_token` | **Yes — extended** | Gets the recon-session routes (§6.10); keeps its "thin routes over joins" style |
| `frontend/` (Next.js + shadcn) | Dashboard app | **Yes** | Client dashboard + three-pane recon page (§4) |
| `run.py` + `run-config.txt` + Makefile | Pipeline driver | **Yes** | P1/P2a2 stay driven this way; new `make recon case=<id>` target starts the orchestrator |
| `.env` via `recon/env.py` | API keys loader | **Yes** | Unchanged |

**Net:** P1/P2a2 remain the ingestion pipeline exactly as-is. The one genuinely new data dependency is *direct workbook access* (CellStore), because formulas, number formats, and raw text forms exist nowhere in the JSON artifacts today.

---

## 2. Process topology

**Interaction model (decided 2026-07-17): the Cursor shape.** The dashboard is the controlled environment the agent works *in* — plan, ties, day grids, findings all mutate live in front of the user — and a **chat rail on the right** is how the user steers it. Like Cursor editing files in the IDE while you talk to it: the agent never asks you to read JSON, it edits the workspace; you never fill forms to instruct it, you tell it. Buttons survive only for the highest-frequency verb (one-click confirm); everything nuanced — hints, redirects, "why didn't Feb 5 match?", plan edits — is chat.

**Why not a pure chat agent (state in the transcript, tools called inline)?** The UX is exactly that — but the state must live outside the conversation, for the same reason Cursor keeps your code in files, not in the chat. (1) The work runs while nobody's chatting: after plan approval, ten tie jobs stream results for minutes — a request-response chat loop only executes while composing a reply; the orchestrator is the long-running process the chat merely steers. (2) Parallelism: wave 1 is five concurrent diagnoses whose ~8 tool calls each would serialize in one context — sub-agents give each job a disposable context, returning only structured outcomes. (3) Cost: transcript-resident tool results get re-sent every turn and eventually summarized away — losing exactly the cell-level detail audits need; external state keeps chat as digests with detail re-fetched on demand. (4) Structure: tie cards, day grids, and the audit trail render from `session.json`/`runs/`, not from parsing prose — and per notes2 §3, "confirmed" means code-verified arithmetic in a file, never "the agent said so in chat."

Three processes, one shared disk state, no message broker:

```
┌───────────────────────────┐   HTTP    ┌──────────────────┐   reads   ┌───────────────────────────┐
│  frontend (Next.js)        │ ────────► │  client-api      │ ────────► │  cases/<id>/recon/*       │
│ ┌──────┬──────┬───────┐  │           │  (FastAPI)       │           │  session.json, chat.jsonl │
│ │ file │ tie  │ chat  │  │           │                  │  appends  ├───────────────────────────┤
│ │ pane │ cards│ sheet │  │           │  POST actions/ ──┼─────────► │  events_inbox.jsonl      │
│ └──────┴──────┴───────┘  │           │  POST chat ──────┘           │  (chat turns are events   │
└───────────────────────────┘           └──────────────────┘           │   in the same inbox)      │
                                                                        └────────────▲──────────────┘
                                                                                     │ single writer
                                                                        ┌────────────┴──────────────┐
                                                                        │  recon orchestrator       │
                                                                        │  (long-running python,    │
                                                                        │   `make recon case=<id>`) │
                                                                        │  ├─ chat controller (§6.9)│
                                                                        │  └─ tie sub-agents        │
                                                                        │     (threads, cap 4)      │
                                                                        └───────────────────────────┘
```

- **client-api** never writes session state. It has exactly one write path: appending events (structured actions *and* chat turns — same file, same envelope) to `events_inbox.jsonl`. Everything else is reads of orchestrator-written snapshots. This *is* the single-writer rule from notes2 §9 V8 — no locks needed beyond it.
- **orchestrator** is the only process that mutates `session.json` and `chat.jsonl`, and it consumes the inbox at defined points in its loop (§5.1). The **chat controller** (§6.9) lives *inside* the orchestrator for exactly this reason: chat must compile down to the same validated action verbs, not become a second mutation path. Sub-agents run as worker threads inside the orchestrator process (they're I/O-bound on LLM calls; `max_concurrent_subagents = 4`), so there is exactly one OS process touching session state.
- Frontend polls `GET /cases/{id}/recon/session` and `GET .../chat` on the existing `freshness_token` pattern (mtime-based, already memoized in client-api). Live streaming (SSE) is a later upgrade; notes2 §5 step 4 already says polling first — with the chat rail, SSE moves up the priority list since sub-2s reply latency matters more in a conversation than in a dashboard.

### On-disk layout (new, per case)

```
cases/<case_id>/recon/
  session.json            # snapshot: revision, phase, plan, pool, confirmed, rejected, findings — §8.1
  audit_log.jsonl         # append-only, monotonic seq — §8.2
  chat.jsonl              # the conversation: user turns, agent replies, narration lines — §8.6
  events_inbox.jsonl     # append-only, written by client-api (button actions AND chat turns),
                          # consumed (never truncated) by orchestrator
  profiles/<file>.json    # one Sheet Profile per workbook — §6.2
  coverage_plan.json      # §8.3
  hypotheses.json         # working-hypothesis store — §6.8
  value_index.json        # inverted amount → cells index — §6.1
  runs/<proposal_id>/     # per-sub-agent transcript, dispatch, outcome — same convention as p4's 6_runs/R-n
    1_dispatch.json
    2_transcript.json
    2.1_llm_in.json  2.2_llm_out.json
    3_outcome.json
```

---

## 3. Entrypoint & end-to-end flow

Two separate concepts, two separate actions:

- **The client file repo** — every client has a persistent folder of uploaded documents, accumulating across months. Uploading is filing, nothing more; it never starts work.
- **A reconciliation run** — the user *selects files from the repo* (typically one period's set), clicks **Run recon**, and that selection becomes the case. The case is assembled at run time, not uploaded into.

Rationale: the user decides which document set to reconcile and when; the coverage plan (step 4) then tells them what's missing *from that selection*. It also matches reality — a client's Credit Card Reconciliation workbook spans years and will be selected into many monthly runs; files:cases is many-to-many, so files must live above cases.

1. **Upload (filing only).** The client dashboard (§4.1) POSTs xlsx files to a client → stored under `clients/<client_id>/files/`, and registered in the client's **prep ledger** — `clients/<client_id>/files/manifest.json`, one entry per file keyed by **content hash**:

   ```json
   {"chua-a-Sales-Summary-Feb'26.xlsx": {
      "sha256": "…", "uploaded_at": "…",
      "p1": {"status": "done", "output": "prep/p1/<sha256>/", "backend": "openai", "extracted_at": "…"}}}
   ```

   P1 extraction runs on upload as background prep and its output is stored under the *hash*, not the filename — so prep is done **once per file content, ever**: every later run that selects the file, and every re-upload of the identical file, finds `p1.status: done` and skips the slow LLM extraction. A re-upload with the *same name but different content* gets a new hash → prep runs again, and the old hash's output stays (an old case's P1 artifacts are never clobbered — this is the same content-hash idea as notes2 §9 V4's tie anchors, applied to prep). The dashboard's per-file "extracted ✓" state reads straight from this ledger.
2. **Run recon (the entrypoint).** User selects client + files + period → `POST /cases` assembles the case: writes `case.json` (the `files[]` list = the selection, exactly today's manifest shape), consults the prep ledger — P1 runs only for files whose hash has no `done` entry (normally zero, since upload prepped them) — then runs P2a2 case-prep over the selection (P2a2 is case-scoped: it joins across the selected files, so it always runs at assembly; caching it would key on the *set* of file hashes and buy little), then spawns the orchestrator (`make recon case=<id>` as a subprocess; same command standalone for dev/CLI). One live session per case; re-running a closed case archives the old `recon/` dir to `recon-<ts>/` and starts fresh. Files lacking P1 output get it run here (or the response lists them, v1). On start the orchestrator builds: CellStore (opens each selected workbook twice via openpyxl — `data_only=True` for values, default for formulas), `value_index.json`, and one Sheet Profile per file (§6.2). Profile build is deterministic-first, one LLM annotation call per file (not per cell). Mid-session, a `missing_document` plan entry is satisfied by uploading to the repo and *adding the file to the running case* — profiling runs for it and the affected plan entries re-open; no session restart.
3. **Coverage plan.** The matching agent drafts `coverage_plan.json` from the profiles (notes2 §4.2b): tie families + `missing_document` flags. Session enters phase `awaiting_plan_approval` and **blocks**. This is the only blocking gate.
4. **Human approves** via the plan card posted in chat (§4.2 — Accept/Modify/Decline): Accept compiles to `POST /actions {verb: "approve_plan", expected_revision}` → inbox → orchestrator resumes. Plan edits (waive/add entries) ride the same action event, pre- or post-approval.
5. **Tie loop** (§6.4–6.5): orchestrator schedules plan families into waves, dispatches tie sub-agents (parallel, cap 4), each running the inner diagnostic loop (notes2 §4.5) with the tools in §6.6 under the budgets in notes2 §9 V7. Verified/diagnosed outcomes stream into `session.json` as they land; the dashboard polls and renders.
6. **Cross-tie wave**: after wave 1 settles, deterministic `net_residuals` runs over all families' residual days; correlated residuals (equal-and-opposite swaps, wallet-lag shapes) go to a single cross-tie sub-agent (§7).
7. **Human loop**: confirms / rejects / redirects / hints arrive via inbox anytime; orchestrator re-dispatches affected slices. No fixed pass count.
8. **Termination** (notes2 §4.7): every plan entry reaches a terminal status. Session phase → `closed`; `confirmed` + `findings` + `audit_log` are the output substrate.

---

## 4. UI: client dashboard + the three-pane recon page

Two pages, not four surfaces.

### 4.1 Client dashboard (per client)

The file repo lives here: drop xlsx files (filing only, §3 step 1), per-file prep state (extracted ✓ — read from the prep ledger `clients/<id>/files/manifest.json`, §3), the **Run recon** selector (pick files + period → §3 step 2), and the list of past runs. Backed by `clients/<id>/files/` + `case.json`s; P1 outputs cached under `clients/<id>/prep/p1/<sha256>/`.

### 4.2 Recon page — three panes

```
┌──────────────────────┬───────────────────────────────┬───────────────────┐
│  file pane            │  recon workspace              │  chat sheet       │
│  (the extracted file  │  (one sub-component per tie   │  (openable/       │
│   rendered as a       │   job, stacked top-to-bottom, │   closable drawer;│
│   spreadsheet; tab    │   streaming in as dispatched) │   workspace takes │
│   per sheet, file     │                               │   its width when  │
│   switcher)           │                               │   closed)         │
└──────────────────────┴───────────────────────────────┴───────────────────┘
```

**File pane (left).** The case's files rendered read-only as spreadsheets — file switcher, tab per sheet. v1 renders from p1 `4_clean.json` (already exists, fast); the upgrade is a CellStore-backed grid endpoint, needed the moment we want *address-faithful* highlighting, because `4_clean` is keyed date→column and has no cell addresses. **Cross-highlighting is the point of this pane**: clicking a cell reference anywhere — a tie card's day drill, a chat chip — switches the file pane to that file/tab and highlights the actual cells (`Sales Summary!T10` and `CASH COLLECTION!E9` light up together when you drill Feb 2 of the cash tie). The agent's work becomes literally visible on the client's own document.

**Recon workspace (middle; becomes rightmost when the chat sheet is closed).** A slim **plan-status strip** across the top (one chip per coverage-plan entry: `planned / tied / waived / missing_document / open_exception` — the accountant's checklist; a `missing_document` chip offers "pick from repo / request from client"). Below it, the dynamic stack: **one card per tie job**, appended top-to-bottom as the orchestrator dispatches (§7 waves), each card advancing through states in place:

| Card state | Renders | Backed by |
|---|---|---|
| `proposed` | tie family, both sides' anchors, rationale, confidence | `session.pool` entry |
| `verifying / diagnosing` | live status line ("testing hypothesis alipay-lag…") | narration events |
| outcome: `MATCHED` | **day-grid strip** (28 cells for chua, colored match/explained/variance/gap) + one-click confirm | `TieResult.instances[]` from `runs/<id>/3_outcome.json` |
| outcome: `MATCHED_WITH_EXPLANATIONS` | day grid + per-day explanation rows (swap-netting, lag) + confirm | same + `per_day_explanations` |
| outcome: `GENUINE_VARIANCE` | day grid + the attributed variance (amount, cause cell) + lightweight confirm | same |
| outcome: `TAXONOMY_GAP` | day grid + the scoped client question with **draft text ready to send** | `escalation` |
| outcome: `BUDGET_EXHAUSTED` | partial trail + "grant more budget / give a hint" prompts | partial `call_log` |

Clicking any day cell opens its drill: both sides' resolved values and addresses (from `cell_refs`), the plain-English diagnostic narrative, and the file-pane highlight. Case-level **finding cards** (a `#REF!`, the Feb-25 label typo) interleave into the same stack at `warning`+ severity — same shape, no separate screen. A "needs me" filter collapses the stack to only cards awaiting a human action (confirms, questions, budget grants) — this replaces the old dedicated Follow-ups surface.

**Chat sheet (right, collapsible).** The full conversation (§6.9, §8.6). **The coverage plan is proposed here, not in the workspace**: the agent posts the drafted plan as an interactive chat card with **Accept / Modify / Decline** — Accept compiles to `approve_plan`; Modify edits entries inline on the card or continues conversationally (each edit a `plan_edit` action); Decline returns it with a reason. After approval the plan lives on as the workspace's status strip. All other narration, Q&A, hints, and redirects flow here, with entity chips deep-linking into workspace cards and file-pane cells.

The day-grid visual is deliberately cheap to build: it needs zero new computation — it is exactly the `instances[]` array that `_execute()` already emits today, plus resolved cell addresses which the new resolver records as it reads (§6.7).

---

## 5. Loop mechanics — precisely

Two nested loops plus one gate. All state transitions happen in the orchestrator's single thread ("the commit thread"); sub-agent threads only compute and return.

### 5.1 Orchestrator outer loop

```
start → profile → plan → [BLOCK: plan approval] → schedule
loop:
  1. drain events_inbox.jsonl (new events since last seq)
       - structured action (source: button): validate expected_revision == pool[target].proposal_revision
         else reject → re-present; apply: confirm/reject/redirect/hint/plan-edit → mutate session,
         bump revisions, append audit events
       - chat turn (source: chat): hand to chat controller (§6.9) → it replies into chat.jsonl and/or
         emits structured actions, which are then validated and applied EXACTLY like button actions
         (same verbs, same revision checks — chat is a compiler frontend, not a second write path)
  2. if any hint/redirect touched an in-flight sub-agent's scope → cancel that dispatch (thread checks a
     cancel flag between tool calls), re-queue its proposal with updated context
  3. commit pending sub-agent results (completed threads): outcomes → pool/confirmed, hypothesis
     proposals → hypotheses.json (orchestrator is the only writer), findings → session.findings
  4. schedule: fill free worker slots (≤4) from the ready queue (§7 wave rules)
  5. write session.json atomically (tmp file + os.replace), append audit events, fsync audit log
  6. if all plan entries terminal and inbox empty → phase closed; else sleep(poll_interval=2s) → loop
```

Inbox consumption is **at-least-once with idempotent apply**: each action event carries a client-generated `action_id`; the orchestrator records applied ids in session.json, so a crash between apply and snapshot write replays harmlessly.

### 5.2 Tie sub-agent inner loop (one per proposal)

Ported from `recon/harness.py` + `recon/agent.py` (same mediated turn loop, same backend switch), re-keyed to a tie proposal:

```
dispatch packet (§8.4) → system prompt + tools (§6.6)
turn loop (max_turns = 12):
  - MANDATORY first move, enforced by harness not prompt: harness itself runs
    test_hypothesis(h) for every active hypothesis whose scope overlaps this proposal,
    and injects results into turn 1 context   [notes2 §9 V7 hypothesis_first]
  - agent calls tools; harness.call_tool validates args, enforces budgets
    (max_diagnostic_calls_per_candidate = 10, max_reverse_lookups = 3), logs to call_log
  - agent returns final structured outcome (§8.5) → validated against schema
    (evidence must cite tools actually called — same rule as harness.validate_output today)
budget exhausted before outcome → forced outcome status BUDGET_EXHAUSTED with partial call_log attached
```

Sub-agents are **stateless between dispatches** (§6.8): kill one, re-dispatch, nothing is lost but its unspent budget.

### 5.3 The one gate

Plan approval is a phase, not an event wait: orchestrator sits in the inbox-drain loop with zero scheduled work until an `approve_plan` action arrives. Everything after is non-blocking (notes2 §4.2b: deviations proceed).

---

## 6. Components

### 6.1 CellStore + ValueIndex (workbook access layer)

`reconsession/cellstore.py`. One instance per case, built at session start, shared read-only by all threads (openpyxl workbooks are not thread-safe for writes; we never write — a single `threading.Lock` around lazy sheet loads is sufficient).

- Opens each of the case's selected workbooks (`clients/<client_id>/files/<file>.xlsx`, per §3) **twice**: `load_workbook(data_only=True)` for cached values, `load_workbook()` for formula text; also reads `number_format` per cell (the `A703` displays-as-"1-Mar-26" trap lives in number formats).
- API: `cell(file, tab, addr) → {value, formula, number_format, stored_type}`; `range(file, tab, a1_range)` bounded to **500 cells per call** (this is the tool-level bound that makes call-count budgets meaningful — notes2 §9 V7).
- `ValueIndex`: one pass at build time over every numeric cell (and text-numbers parsed per profile rules) → `round(value, 2) → [(file, tab, addr, row_date|null)]`, persisted to `value_index.json`. Makes `reverse_lookup` O(1) per probe — this is the "range-index the whole case up front" fast-follow from notes2 §9 V7, promoted to day one because it's ~50 lines.

### 6.2 Sheet Profiler

`reconsession/profiler.py`. Deterministic-first, LLM-second:

1. **Deterministic scan** (code, no LLM): find header rows (first row where ≥N cells are non-numeric text above a numeric block), date axis detection incl. text-date sniffing, per-column `stored_as` vs `presents_as`, parse-rule inference with the day>12 disambiguation, `parse_confidence` grading, magnitude stats, junk-row detection (the SPA rows 1–5 banner), total-row detection. Emits the anomaly notes exactly per notes2 §4.2's schema.
2. **LLM annotation** (one call per file, input = the deterministic profile + p1's `2_schema.json` + 20 sample rows): semantic labels only — "this is a POS bill summary; columns P–AN are tender columns; R=AMEX…". The LLM never overrides a deterministic field; it fills `semantics.*` fields only.

Output `profiles/<file>.json`; ambiguous parse rules emit `warning` findings at this stage (before any matching).

### 6.3 Coverage planner

`reconsession/coverage.py` (named to dodge `recon/planner.py`, per notes2 §4.2b). One LLM call: all profiles + `case.json` + tie-catalogue prompt text (`Catalogue.as_prompt_text()`) + client memory hints (§6.8e) → `coverage_plan.json` (§8.3). Deterministic post-check: every profile money-column must be claimed by ≥1 plan entry or the planner is re-prompted once with the orphans listed; still orphaned → auto-entry with `expected_counterpart: unknown` so nothing silently escapes coverage.

### 6.4 Orchestrator

`reconsession/orchestrator.py`. Owns: session state, inbox, scheduling (§7), hypothesis commits, budgets ledger, audit log. Described operationally in §5.1. ~Everything it writes goes through `session.py`'s `commit(mutations) → new_revision` which is the only function in the codebase that writes `session.json`.

### 6.5 Tie sub-agent + the Assembler

`reconsession/subagent.py` + `reconsession/agent_llm.py` (the `ai|openai|heuristic` backend switch ported from `recon/agent.py`; `heuristic` backend = replay-from-fixture, kept because the whole test suite runs LLM-free, same as p3/p4 today). Dispatch packet and outcome schemas in §8.4/§8.5. Persists its run under `runs/<proposal_id>/` in the same 5-file convention as p4's Sub-R.

**The Assembler** (`reconsession/assembler.py`) is the one component that builds LLM-facing context — nothing else concatenates prompt inputs. Deterministic code, no LLM. Three assembly targets, one implementation:

| Target | Assembles | Notes |
|---|---|---|
| Tie sub-agent dispatch packet (§8.4) | proposal + *sliced* profiles (only the sheets/columns the tie touches) + active-hypothesis digest + hints in scope + harness-run hypothesis test results + rejected-tie summaries touching the same patterns + budget grant | slicing is the token-discipline enforcement point — a sub-agent never sees whole profiles or raw dumps |
| Chat controller turn context | recent chat window + session-state digest (plan status, pool summary, open escalations) + the turn's `focused_entity` resolved to its actual object | digest, not raw `runs/`; the controller pulls detail through read tools on demand |
| Coverage planner input | all profiles (full, this once) + `case.json` + catalogue prompt text + client-memory hints | the only whole-profile consumer |

Centralizing this matters for three reasons: scope control (what an agent *can't* see is a property you can only enforce at a single choke point), reproducibility (the packet is persisted as `1_dispatch.json`, so a dispatch is replayable byte-for-byte), and cost (slicing rules live in one file, tuned once).

### 6.6 Tool registry (the complete list)

`reconsession/tools.py`, mediated by `harness.call_tool` exactly like today (validate → execute → log). All read-only against case data; the only "writes" are proposals into the sub-agent's own outcome.

| Tool | Signature (elided) | Bounds / notes |
|---|---|---|
| `get_profile` | `(file, tab?)` → profile JSON | free (counts ½ call) |
| `read_cells` | `(file, tab, a1_range, include=[values,formulas,formats])` → cell dicts | ≤500 cells/call |
| `resolve_formula` | `(file, tab, addr, max_depth=5)` → chain of `{addr, formula, value}` across tabs | follows `='OTHER TAB'!C703` style refs |
| `reverse_lookup` | `(value, anchor_date, window_days≤35, scope={files?, money_columns_only=true}, tol=0.01)` → hits + per-hit corroboration hints | via ValueIndex; enforces notes2 §9 V2 scoping; ≤3 per dispatch |
| `verify_tie` | `(side_a, side_b, align_on, tolerance_policy, grain)` → TieResult incl. per-day instances + resolved `cell_refs` | the §6.7 verifier; day grain forced when both sides have day axes (V1) |
| `test_hypothesis` | `(hypothesis_id, target_proposal | days)` → per-day explained/unexplained | runs the hypothesis's stored `test_spec` deterministically |
| `net_residuals` | `(proposal_ids, align_on=["period"])` → cross-tie residual matrix + equal-and-opposite pairs | deterministic; the TIE-4/5 swap-netting move as a tool |
| `propose_hypothesis` | `(statement, test_spec, initial_evidence)` → pending id | schema-validated; **committed only by orchestrator** (§6.8c) |
| `emit_finding` | `(severity, target={file,tab,addr}, description, dedup_key)` → finding id | severity rules deterministic where classifiable (V5) |
| `budget_status` | `()` → calls spent/remaining this dispatch | free |

Not tools (harness-injected context instead): active hints, hypothesis test results (§5.2's mandatory first move), the proposal itself, relevant profile slices.

### 6.7 Verifier internals

`reconsession/verifier.py`. Composition:

- **Kept from `recon/ties.py`** (imported or lifted verbatim): `_execute`'s per-key instance loop + one-sided accounting, `TieInstanceResult`/`TieResult` dataclasses from `recon/models.py`, `_apply_tolerance` (extended with the typed verdicts from notes2 §9 V6), `_best_offset_key`, `_MIN_CHECKED`/`_CONFIRM_SCORE` (composites use 0.9 per V1).
- **New: side resolver** replacing `_resolve_side` (ties.py:142). Input = the §4.4 (notes2) anchor/selector/transform side spec; resolution order: (1) resolve anchor → concrete tab + header row via profile; (2) select cells via CellStore; (3) transient normalization per profile `parse_rule` (refuse on `parse_confidence: ambiguous`); (4) group by `align_on` using dims from p2a2 `2_records_dims.json` where the selector is record-shaped, or from the profile's date axis for raw ranges; (5) record every resolved cell address into `cell_refs` (this is what the tie card's day drill and the file-pane highlighting render).
- **New: evidence-quality output**: day-grain match fraction, non-zero matched count, `bundles_tried` echo (V1), normalized-cell count (V6 signal).

### 6.8 Memory subsystem — every layer, format, writer, lifecycle

The explicit answer to "what memory exists and what is it":

| Layer | File | Format | Writer | Lifetime | Read by |
|---|---|---|---|---|---|
| (a) Session state | `recon/session.json` | JSON snapshot, `revision` int | orchestrator only, atomic replace | one session | client-api, orchestrator on restart |
| (b) Audit log | `recon/audit_log.jsonl` | JSONL, monotonic `seq`, append+fsync | orchestrator only | permanent | audit view; replay/recovery |
| (c) Working hypotheses | `recon/hypotheses.json` | **structured JSON, not markdown** — see below | orchestrator only (sub-agents *propose* via tool; commit happens at §5.1 step 3) | one session; promotable | harness (mandatory first-move tests), sub-agents (digest in packet) |
| (d) Sub-agent memory | — | **none persistent** | — | one dispatch | — |
| (e) Client memory (cross-case, later phase) | `clients/<client_id>/memory.json` | JSON: hints with provenance + confirmed-tie semantic anchors + structural fingerprint | orchestrator at session close, human-confirmed entries only | across periods | coverage planner, proposer |

**Why JSON and not markdown (design commitment):** every memory entry here must be *executable or validatable by code* — a hypothesis is run (`test_spec`), a hint is enforced (`kind: suppressive` triggers audit events + shadow mode, notes2 §9 V3), an anchor is re-verified (content hash, V4). Markdown memory is for prose recall; this memory is program input. Prose lives only in `rationale`/`statement` string fields inside the JSON. A second reason: the LLM never writes memory files — tools propose, deterministic code validates and commits — which a schema can enforce and a freeform .md cannot.

**Hypothesis record shape** (the load-bearing one):

```json
{
  "hypothesis_id": "hyp-alipay-lag",
  "statement": "POS TNG sales settling via Alipay-family wallets appear in SINOPAY ALIPAY column at d+1",
  "test_spec": {                     // machine-runnable, no LLM
    "kind": "column_identity",
    "lhs": {"side": "<side spec: SS col AH by day>"},
    "rhs": {"sum": [{"side": "<SINO col F, day d>"}, {"side": "<SINO col C, day d+1>"}, {"side": "<SINO col O, day d>"}]},
    "tolerance_policy": "exact"
  },
  "scope": {"files": ["chua-a-Sales-Summary-Feb'26.xlsx", "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx"], "tie_families": ["wallet"]},
  "support": {"explained": 26, "tested": 28},   // n_of_m, updated on every test
  "status": "active",                            // pending → active → demoted
  "provenance": {"proposed_by": "run:prop-006", "seq": 214}
}
```

Lifecycle: sub-agent `propose_hypothesis` → `pending` → orchestrator validates test_spec runs at all → runs it once broadly → `active` if support ≥ threshold (2 independent instances) → any new contradiction decrements support; support < threshold → `demoted`, and every auto-resolution that cited it is re-queued (notes2 §9 V7). At session close, `active` hypotheses with human-confirmed ties citing them are offered for promotion to client memory as `parametric`/`additive` hints — human confirm required (V3: no auto-promotion).

**Why sub-agents get no persistent memory:** (1) single-writer — two memories diverge and V8's whole concurrency story collapses; (2) sub-agents must be killable/re-dispatchable (redirects, budget kills) with no state loss; (3) everything durable they learn is *supposed* to be shared (a hypothesis discovered on TIE-6 resolved days on TIE-4 — private memory would have hidden it). Their transcript persists under `runs/` for audit, but is never re-fed as context.

**Context assembly per dispatch** is owned by the Assembler (§6.5) — see its table for exactly what each agent sees. The memory-relevant rule: agents receive the hypothesis *digest* (statement + support only, never test_specs — those are executed by the harness, not read by the model), and no raw cell dumps; cells come through tools on demand.

### 6.9 Chat controller (the conversational face)

`reconsession/chat.py`. An LLM turn handler living inside the orchestrator (same backend switch as everything else), invoked from the drain step per incoming chat turn. Its contract:

- **Intent router first — the recon agent is not the default handler.** Every chat turn passes through a router before anything expensive or state-touching runs. Stage 1 is deterministic: plan-card button responses and `focused_entity`-scoped one-word verbs ("confirm", "reject") compile directly with zero LLM. Stage 2 is a single cheap LLM classification into: `recon_action` (instruction that should become verbs/dispatches — only this intent reaches the recon machinery), `state_question` ("why didn't Feb 5 match?" — answered by the controller from read tools + outcome files, touches nothing), `file_question` ("what's in the SINOPAY tab?" — answered from profiles/CellStore reads, touches nothing), `plan_response` (Accept/Modify/Decline in prose), `out_of_scope` (declined with a one-line scope statement, no state effect, no recon-agent invocation). The routed intent is stamped on the chat row (§8.6 `intent` field) so misroutes are auditable. Rationale: without the router, every "thanks" and every curiosity question would spin the full compile-and-validate path — and worse, an ambiguous message could compile into an unintended action; classification failure should degrade to *answering*, never to *acting*.
- **It cannot mutate state.** Its only outputs are (a) reply messages appended to `chat.jsonl` and (b) structured action proposals — the same five verbs, schema-validated and revision-checked by the same code path as button clicks. If its compiled action fails validation (stale revision), the *user gets that as a chat reply* ("that tie changed since you saw it — here's the current version"), which is a better UX for V8 conflicts than any dialog.
- **Context per turn**: recent chat window + a session-state digest (plan status, pool summary, open escalations — not raw runs) + read tools (`get_profile`, `read_cells` bounded, the outcome files) so it can answer "why didn't Feb 5 match?" by actually reading `runs/prop-004/3_outcome.json` and narrating the diagnostic trail, with deep-link chips.
- **Hint capture is its killer feature**: hints were always going to arrive as natural language (notes2 §4.1). The controller classifies a chat instruction into the V3 hint taxonomy (`additive`/`parametric`/`suppressive`) and — for suppressive ones — plays back the consequence before emitting ("that skips the SPA cross-check for all future runs of this client; confirm?"). The confirmation ceremony V3 requires becomes one natural chat exchange.
- **The plan card**: the coverage plan is proposed as an interactive chat message (§4.2) — a structured card row in `chat.jsonl` (`entities: [{kind: "plan"}]`) whose Accept/Modify/Decline buttons compile to `approve_plan`/`plan_edit` actions like any other input. The gate lives in the conversation, not on a separate screen.
- **Narration**: routine progress lines ("wave 1 started: 5 ties dispatched") are deterministic templates the orchestrator writes directly from audit events — no LLM, no cost, no drift. The controller's LLM writes only replies and milestone summaries (plan drafted, wave settled, escalation raised).
- **Latency note**: the controller runs on the commit thread, so a chat reply costs one LLM call inside the drain step (~seconds). Acceptable at cap-4 scale; if it ever isn't, replies can move to a worker thread that proposes actions back through the inbox — the single-writer invariant survives either way.
- **Trust boundary unchanged**: chat is the *human's* channel and outranks sheet content (which stays data, never instructions — notes2 §4.3), but its compiled actions still pass every validation. The controller being conversational does not make it authoritative.

### 6.10 Human action API (client-api additions)

Extends `clientapi/` with `recon_session.py` routes (read side follows the joins.py memoization pattern; write side is inbox-append only):

```
POST /clients/{client_id}/files         → upload xlsx into the client file repo (filing only)
GET  /clients/{client_id}/files         → repo listing with per-file prep status
POST /cases                             → the entrypoint (§3 step 2): {client_id, period, files[]} —
       assembles case.json from the selection, runs P2a2, spawns the orchestrator;
       409 if that case already has a live session; 422 listing files whose P1 prep is missing
POST /cases/{id}/recon/files            → add a repo file to a running case (satisfies a
       missing_document plan entry; re-profiles, re-opens affected plan entries)
GET  /cases/{id}/recon/session          → session.json (+ freshness token)
GET  /cases/{id}/recon/plan             → coverage_plan.json
GET  /cases/{id}/recon/ties/{prop_id}   → runs/<prop_id>/3_outcome.json (day grid + cell_refs + narrative)
GET  /cases/{id}/recon/followups        → derived: escalations + variances + findings ≥ warning + missing_document entries
POST /cases/{id}/recon/actions          → append to events_inbox.jsonl (source: button)
       body: {action_id, verb: approve_plan|confirm|reject|redirect|hint|plan_edit,
              target_id?, expected_revision, payload}
       responds 202 always (validation is the orchestrator's job; a stale revision comes back
       through the session snapshot as a re-presented candidate, not as a 409 — keeps the
       write path dumb and the single writer authoritative)
POST /cases/{id}/recon/chat             → append a chat turn to the same inbox (source: chat)
       body: {action_id, text, focused_entity?}   # focused_entity = what the user is looking
       at in the workspace when they sent it (proposal_id / plan entry / day cell) — cheap,
       high-value disambiguation context for the chat controller ("reject this one")
GET  /cases/{id}/recon/chat?since=seq   → chat.jsonl tail (user turns, agent replies, narration)
```

---

## 7. Parallelism: per-tie sub-agents, wave-scheduled

**Yes to sub-agents per tie proposal** — verify+diagnose per family is embarrassingly parallel *except* for hypothesis sharing and cross-tie effects, which is exactly what the wave structure handles:

- **Wave 1 — independent families, parallel (cap 4).** One sub-agent per approved plan family: cash↔CIH, SS↔SPA, AMEX↔MBB, card-family↔MBB, TNG↔SINOPAY. In the chua simulation these have zero cross-dependencies at proposal time. Hypotheses committed as each finishes (orchestrator commit thread), so a slow family still benefits from a fast family's discovery on its *next* tool call is not guaranteed — but wave 2 catches what wave 1's ordering missed. (Trade-off accepted: strict hypothesis broadcast mid-flight would mean cross-thread context injection; not worth it at cap 4.)
- **Wave 2 — cross-tie resolution, mostly deterministic.** Orchestrator runs `net_residuals` over all wave-1 residual days (code, free): finds equal-and-opposite pairs (the Feb 6/7/16 MYDEBIT↔credit swaps) and applies committed hypotheses across families. Only *correlated residuals that survive* (Feb 5, Feb 11) go to a single cross-tie sub-agent whose packet contains all families' residuals — the one place a joint view is needed.
- **Wave 3+ — human-triggered re-dispatches** as actions arrive; scheduled into free slots immediately, no wave barrier.

Why not one sub-agent per *day* or per *instance*: dispatch overhead ≈ full prompt + hypothesis tests per dispatch; days within a family share all context; and V7's per-candidate budgets are calibrated per-proposal. Family = the natural dispatch grain; the simulation's hardest diagnosis (TIE-6) needed all 28 days in one context to generalize the lag pattern.

Failure/restart: orchestrator crash → restart replays `session.json` + inbox (idempotent action_ids); in-flight dispatches are simply re-run (sub-agents stateless, runs/ dir overwritten under a bumped attempt suffix). LLM call failures inside a sub-agent: 3 retries w/ backoff (pattern already in `recon/agent.py`), then the dispatch fails soft → proposal re-queued once → then surfaced as `open_exception` with reason.

---

## 8. Schemas (the wire/disk contracts)

### 8.1 `session.json` (snapshot)

```json
{
  "case_id": "chua-a-2026-02", "revision": 143, "phase": "matching",
  "applied_action_ids": ["a-01", "..."],
  "pool":      [{"proposal_id": "prop-004", "proposal_revision": 3, "family": "card", "state": "diagnosing", "..." : "…"}],
  "confirmed": [{"proposal_id": "prop-001", "confirmed_by": "a-07", "tie_result_ref": "runs/prop-001/3_outcome.json"}],
  "rejected":  [{"proposal_id": "...", "reason": "..."}],
  "findings":  [{"finding_id": "f-3", "severity": "warning", "target": {"file": "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx", "tab": "CASH COLLECTION", "addr": "L40"}, "description": "=#REF! broken formula", "dedup_key": "…", "recurrence_count": 1}],
  "budgets":   {"session_calls_spent": 122, "session_cap": 300},
  "plan_status": {"pe-cash": "tied", "pe-onlinetransfer": "missing_document", "...": "planned"}
}
```

### 8.1b `events_inbox.jsonl` — the mailbox (not the decision log)

One raw human input per line, exactly as it arrived, **pre-validation**:

```jsonl
{"event_id":"e-002","ts":"…","source":"button","payload":{"verb":"confirm","target_id":"prop-001","expected_revision":2}}
{"event_id":"e-005","ts":"…","source":"chat","payload":{"text":"ignore the online transfer column, client reconciles that themselves"}}
```

No outcomes live here — a stale confirm sits in the inbox unchanged while its *rejection* is recorded in the audit log (`{"actor":"human:e-006","event":"action_rejected_stale",…}`). Never edited or truncated during a session; the orchestrator advances a cursor (`session.applied_action_ids`), which is what makes crash recovery a re-read. Lifetime is per session (archived with `recon-<ts>/` on re-run); expected size ~50–200 lines. Division of labor across the three streams:

| File | Answers | Nature |
|---|---|---|
| `events_inbox.jsonl` | what did the human send, in what order? | mailbox — raw requests, pre-validation |
| `audit_log.jsonl` | what actually happened, and why? | the decision log — every mutation, human- or agent-caused, with `actor` refs back to event_ids |
| `chat.jsonl` | what does the conversation look like? | presentation — turns, replies, narration for the rail |

### 8.2 `audit_log.jsonl` — one event per line

`{seq, ts, actor: orchestrator|subagent:<prop_id>|human:<action_id>, event, refs{}, detail{}}` — every pool/confirmed/rejected/hints/findings/hypotheses mutation references the seq that caused it. Suppressive-hint applications and shadow-mode results are events here (V3).

### 8.3 `coverage_plan.json`

```json
{"approved": true, "approved_by_action": "a-01",
 "entries": [
   {"entry_id": "pe-cash", "source": {"file": "…Sales-Summary…", "columns": ["T"], "label": "CASH"},
    "expected_counterpart": {"kind": "cash_book", "file": "…CASH-IN-HAND…"}, "status": "tied"},
   {"entry_id": "pe-onlinetransfer", "source": {"file": "…Sales-Summary…", "columns": ["AC"], "label": "ONLINETRANSFER"},
    "expected_counterpart": {"kind": "bank_statement", "file": null}, "status": "missing_document"}
 ]}
```

### 8.4 Dispatch packet (`runs/<id>/1_dispatch.json`)

`{proposal_id, proposal (tie spec w/ §4.4 sides), plan_entry, profile_slices, active_hypotheses_digest, hints_in_scope, hypothesis_test_results (harness-run), rejected_context, budgets {calls: 10, reverse_lookups: 3, turns: 12}}`

### 8.5 Sub-agent outcome (`runs/<id>/3_outcome.json`)

```json
{"proposal_id": "prop-005",
 "verdict": "MATCHED | MATCHED_WITH_EXPLANATIONS | GENUINE_VARIANCE | TAXONOMY_GAP | LABEL_MISMATCH_RESOLVED | STRUCTURAL_MISPARSE_RESOLVED | BUDGET_EXHAUSTED",
 "tie_result": {"...": "TieResult incl. instances[] and cell_refs"},
 "per_day_explanations": [{"period": "2026-02-06", "explained_by": "hyp-card-swap", "amount": 118.80}],
 "escalation": {"scoped_question": "...", "amounts": {"...": 0}} ,
 "hypothesis_proposals": ["..."], "finding_emissions": ["f-3"],
 "narrative": "plain-English diagnostic trail for the tie card's day drill",
 "call_log": [{"tool": "reverse_lookup", "args": {"...": 0}, "ok": true}]}
```

Validation mirrors `harness.validate_output` today: verdict-conditional required fields (a `TAXONOMY_GAP` must carry `escalation.scoped_question`; evidence/narrative must cite tools present in `call_log`).

### 8.6 `chat.jsonl` — one message per line

```json
{"seq": 88, "ts": "…", "role": "user | agent | narration",
 "intent": "state_question",       // user turns: the router's classification (§6.9); auditable
 "text": "why didn't Feb 5 match?",
 "entities": [{"kind": "proposal", "id": "prop-004"}, {"kind": "day", "proposal_id": "prop-004", "period": "2026-02-05"}],
 "compiled_actions": ["a-19"],        // agent turns only: actions this reply emitted (join to audit_log)
 "in_reply_to": 87}
```

`entities[]` is what the frontend renders as deep-link chips (scroll the workspace to that tie's card / open its day drill / highlight cells in the file pane). `narration` rows are the deterministic template lines the orchestrator writes from audit events (no LLM); `agent` rows are chat-controller replies. A user turn's `focused_entity` (from the POST) is stored on the row too, so the transcript preserves what the user was pointing at when they said "reject this one".

---

## 9. Build sequence (maps notes2 §5 onto modules)

| Step | Deliverable | New code | Reuses |
|---|---|---|---|
| 1 | CellStore + ValueIndex + verifier w/ new side resolver; CLI: `verify_tie` against hand-written proposal JSON for chua TIE-1/2/3 | `cellstore.py` (incl. ValueIndex), `verifier.py` | ties.py `_execute`/`_apply_tolerance`/models |
| 2 | Profiler (deterministic + LLM annotate) + profile fixtures for the 4 chua files | `profiler.py` | p1 `2_schema.json`, p2a2 shapes |
| 3 | Sub-agent harness + tools + Assembler + orchestrator single-wave; heuristic backend replays §7 (notes2) as the acceptance fixture; coverage planner auto-approved | `tools.py`, `subagent.py`, `agent_llm.py`, `assembler.py`, `coverage.py`, `orchestrator.py`, `session.py` | harness.py/agent.py patterns, catalogue tolerance policies |
| 4 | Inbox + action API + chat controller (incl. the plan card gate) + recon page: file pane, tie-card workspace, chat sheet | `clientapi/recon_session.py`, `chat.py`, frontend | client-api freshness/joins pattern; narration templates from audit events land here too; file pane v1 renders p1 `4_clean.json` |
| 5 | Audit view; wave-2 cross-tie resolver; hypothesis store hardening | `hypotheses` commit path, `net_residuals` | — |

Acceptance fixture for step 3 = notes2 §7 outcomes: plan with 4 families + 1 `missing_document`; TIE-1/2/3 MATCHED exact; card family MATCHED_WITH_EXPLANATIONS (3 swap days) + 2 escalation days; TNG 26/28 under hyp-alipay-lag; findings B19/A17/L40/E22.

## 10. Open implementation questions

- Orchestrator lifetime: daemon-per-case (current design) vs one daemon multiplexing cases — revisit when >3 concurrent cases is real.
- `openpyxl` memory footprint on multi-MB statement workbooks (MBB tab is ~1,000 rows × 2 loads) — fine for chua; measure before assuming for bigger clients; `read_only=True` mode complicates random access, so deferred.
- Whether tie-card confirms should batch ("confirm all exact ties") — product call, trivially additive to the action API.
- SSE vs polling for workspace/chat updates — polling ships first (freshness_token already exists); SSE when latency complaints are real.
- File-pane grid endpoint: how long p1 `4_clean.json` rendering survives before address-faithful highlighting forces the CellStore-backed grid — likely immediately, since cross-highlighting is the pane's main value.
