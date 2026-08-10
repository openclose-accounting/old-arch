# p3 (reconciliation) architecture — diagrams

Source docs: [`docs/p3-recon/p3-recon-spec.md`](../p3-recon/p3-recon-spec.md), [`docs/p3-recon/p3-recon-design.md`](../p3-recon/p3-recon-design.md), [`docs/frontend/specs.md`](../frontend/specs.md), [`docs/archive/client/`](../archive/client/).

**Naming trap this whole doc has to route around:** "p3" has meant two different stages at two different times, and "p4" flipped the same way.

| Era | p3 | p4 |
|---|---|---|
| Old (pre-flip, still on disk under `archive/`) | categorization | reconciliation (batch `ties.py`) |
| **Current / locked** | **reconciliation** (this doc) | categorization (deferred, name-only folder) |

Every diagram below is about **current p3 = reconciliation**. Old-era boxes are explicitly marked *(archived)*.

---

## 1. Pipeline overview — where p3 sits

```mermaid
flowchart LR
    xlsx[("raw .xlsx<br/>input/")]

    subgraph P1["p1 · extraction"]
        p1[sheet_extractor<br/>backend/services/p1-sheet-extractor<br/>1 LLM call per sheet]
    end

    subgraph P2["p2a2 · case-prep"]
        p2[case_prep<br/>backend/services/p2a2-case-prep<br/>records · dims · values · fold · formulas]
    end

    subgraph P3["p3 · reconciliation  (THIS — current/locked)"]
        p3[session-driven agents + services<br/>backend/harness/agents + backend/services/p3-reconciliation]
    end

    subgraph P4["p4 · categorization  (deferred — name-only folder)"]
        p4[backend/harness/agents/p4-categorization<br/>not built]
    end

    xlsx --> p1 --> |"cases/&lt;id&gt;/p1/r_&lt;file&gt;/"| p2
    p2 --> |"cases/&lt;id&gt;/p2a2/*<br/>(folded_shape, formula_edges, case_shape)"| p3
    p3 --> |"confirmed ties (deferred input)"| p4

    p3 -.->|"cellstore reads raw .xlsx directly, bypassing p1/p2a2 output"| xlsx

    style P4 stroke-dasharray: 5 5
```

**Flow:**
1. Raw `.xlsx` files land in `input/`.
2. **p1 extraction** (`backend/services/p1-sheet-extractor`) makes one LLM call per sheet and writes `cases/<id>/p1/r_<file>/`.
3. **p2a2 case-prep** (`backend/services/p2a2-case-prep`) folds every file's p1 output plus `case.json` into case-scoped facts — records, dims, values, `folded_shape`, `formula_edges`, `case_shape` — under `cases/<id>/p2a2/`.
4. **p3 reconciliation** (current/locked — `backend/harness/agents` + `backend/services/p3-reconciliation`) consumes those p2a2 facts, and separately reads the raw `.xlsx` again directly via `cellstore.py` (it doesn't trust p1/p2a2 for cell-level values).
5. p3 produces confirmed ties, which would feed **p4 categorization** — but that stage is deferred and the folder is name-only, so this last step doesn't run yet.

**Old, still-runnable-but-legacy path**, kept only because `run.py --process p4` still points at it:

```mermaid
flowchart LR
    old_p3[("cases/&lt;id&gt;/p3/6_case_all_transactions.json<br/>OLD categorization output (archived code)")]
    old_p4[OLD p4-reconciliation<br/>archive/backend/p4-reconciliation/recon/ties.py<br/>batch, no sessions]
    old_p3 --> old_p4 --> out[("cases/&lt;id&gt;/p4/*<br/>legacy recon output<br/>wiped by `make clean`")]
```

**Flow:**
1. `run.py --process p4` reads `cases/<id>/p3/6_case_all_transactions.json` — the *old* categorization output (that code is now archived, but its historical output file is still read).
2. The old batch reconciler (`ties.py`) processes it with no session, no agents, no live state.
3. Output lands in `cases/<id>/p4/*`. This directory is wiped every time `make clean` runs — it's legacy scratch output, not the current p3/p4 pipeline.

---

## 2. p3-recon process topology — who talks to whom, and exactly what decides what

Three processes, shared disk, **no HTTP between the two backends** — the orchestrator never receives a request directly, and platform-api never touches session state directly. This section goes one level deeper than §1/§3's boxes: the actual `if`-conditions inside `agent_intent.classify_intent()` and `recon_runtime.handle()` (both read directly from `backend/harness/agents/agent_intent.py` and `backend/harness/agents/recon_runtime.py`), because "classify it" / "route it" is where most of the real behavior lives.

### 2.1 Process topology

```mermaid
flowchart TB
    FE["frontend (Next.js)<br/>components/p3recon/*"]

    subgraph API["platform-api (FastAPI) — backend/services/client-api"]
        routes["/cases/{id}/recon/*<br/>recon_session.py"]
    end

    inbox[("inbox.jsonl<br/>cases/&lt;id&gt;/sessions/session-&lt;n&gt;/")]

    subgraph RT["orchestrator runtime — backend/harness/agents (single writer)"]
        loop["session_loop.py<br/>drains inbox"]
        intent["agent_intent.py<br/>classify_intent() → recon | answer | chat"]
        chat["agent_chat.py<br/>LLM reply, no state writes"]
        runtime["recon_runtime.py<br/>handle() → start_recon / accept_plan / decline_plan / answer_question"]
        recon["agent_recon.py<br/>draft_coverage_plan() + wake()"]
        subas["suba_tie.py / suba_tie_ai.py / suba_crosstie.py<br/>≤4 concurrent, 6-exit harness loop"]
    end

    subgraph SVC["services — backend/services/p3-reconciliation (LLM-free, deterministic)"]
        cellstore[cellstore.py]
        verifier[verifier.py]
        residuals[residuals.py]
    end

    files[("sessions/session-&lt;n&gt;/ (conversation)<br/>p3/session-&lt;n&gt;/ (analysis)")]

    FE -- "HTTP GET/POST" --> API
    API -- "appends only" --> inbox
    API -.->|"GET reads tails of"| files
    loop -- "reads tail" --> inbox
    loop --> intent
    intent --> chat
    intent --> runtime
    runtime --> recon
    recon -- "dispatch packet (assembler.py)" --> subas
    subas --> verifier
    subas --> cellstore
    recon --> residuals
    runtime -- "writes (single writer)" --> files
    subas -- "results" --> runtime

    style API fill:#1a2a3a,color:#fff
    style RT fill:#2a1a3a,color:#fff
    style SVC fill:#1a3a2a,color:#fff
```

**Hard invariants** (from `p3-recon-design.md`):
- **Single writer** — only the orchestrator runtime writes `sessions/` and `p3/session-<n>/`. platform-api's only write anywhere is appending to `inbox.jsonl`.
- **Deterministic trust boundary** — no LLM ever computes a number or writes state. Only `cellstore.py` / `verifier.py` / `residuals.py` produce numbers.

**Flow:**
1. The **frontend** sends a request over plain HTTP — nothing more privileged than any other API client.
2. **platform-api** receives it and does exactly one thing with it: appends an event to `inbox.jsonl`. It never writes session state, and it never talks to the orchestrator process directly.
3. **`session_loop.py`** (inside the orchestrator runtime, a separate long-lived process) drains the tail of `inbox.jsonl` under a two-layer lock — an in-process thread lock (uvicorn's threadpool can put a poll and a POST on two threads of the same process) plus a cross-process `flock` on `.drain.lock` (guards a second server instance or standalone script draining the same session). This exists because once `suba_tie_ai` started making real multi-second LLM calls, a live 5s poll could land mid-battery and re-drain the same unhandled event, running it twice and corrupting `confirmed`/`pending_questions`.
4. **`agent_intent.classify_intent()`** classifies the event — see §2.2 for the exact conditions.
5. `chat`-routed events go straight to **`agent_chat.py`**, which replies via LLM and writes nothing — the turn ends there.
6. `recon`/`answer`-routed events go to **`recon_runtime.handle()`** — see §2.3 for the exact routing ladder into `start_recon` / `accept_plan` / `decline_plan` / `answer_question`.
7. Inside the plan-drafting and battery-running paths, `recon_runtime` calls **`agent_recon.py`** (`draft_coverage_plan()` once, `wake()` per dispatch batch) to decide *what* to verify and *what guidance* to hand each worker.
8. `recon_runtime` then dispatches tie-verification work to **`suba_tie.py` / `suba_tie_ai.py` / `suba_crosstie.py`** (up to 4 concurrent per the recorded `budgets.max_concurrent_dispatches`), each running the 6-exit harness loop — see §2.5.
9. Those workers call the **deterministic services** — `verifier.py` and `cellstore.py` — since only those services are allowed to produce or check numbers; `agent_recon` separately calls `residuals.py` after a wave to look for cross-family correlations.
10. Results flow back up through `recon_runtime.py`, which is the **only** writer to `sessions/session-<n>/` and `p3/session-<n>/` on disk (`session.jsonl`, `turns.jsonl`, `audit.jsonl`, plus `plan.json`, `cycles.jsonl`, `ties.jsonl`, `findings.jsonl`, `hypotheses.jsonl`, `notes.jsonl`, `work/tie/<id>.json` under the p3 tree).
11. platform-api later **reads** (never writes) the tail of those same files to answer the frontend's polling `GET` requests.

### 2.2 Routing decision #1 — `agent_intent.classify_intent()`

The checks run in this exact order and stop at the first match — later checks never run once an earlier one fires:

```mermaid
flowchart TD
    ev([inbound inbox event]) --> c1{"event has\nquestion_id?"}
    c1 -- yes --> rAnswer(["route = answer<br/>(the QuestionCard's reply — always wins, no matter what else is true)"])
    c1 -- no --> c2{"event.source\n== 'button'?"}
    c2 -- yes --> rRecon1(["route = recon<br/>(any button press is deterministic, never needs the LLM)"])
    c2 -- no --> c3{"event.action in\n{plan_accept, plan_reject,\nconfirm, reject}?"}
    c3 -- yes --> rRecon2(["route = recon"])
    c3 -- no --> c4{"raw_text\nempty/blank?"}
    c4 -- yes --> rChat1(["route = chat"])
    c4 -- no --> c5{"session has an open question\nAND raw_text (lowercased, trailing\n'.'/'!' stripped) is one of accept/\napprove/yes/ok/okay/lgtm/decline/\nreject/no?"}
    c5 -- yes --> rAnswer2(["route = answer<br/>(bare 'yes' while a card is open is answering it, not chatting)"])
    c5 -- no --> c6["1 LLM call:<br/>'recon (do work) or chat (anything else)?'<br/>max_tokens=8"]
    c6 --> c7{"call raised RuntimeError,\nOR reply doesn't start with 'recon'?"}
    c7 -- yes --> rChat2(["route = chat<br/>(uncertain/failed classification defaults to answering, never acting)"])
    c7 -- no --> rRecon3(["route = recon"])
```

**Flow:**
1. If the event already carries a `question_id` (the frontend's QuestionCard attaches this to its reply), route is **`answer`** — unconditionally, this check runs first.
2. Else if the event's `source` is `"button"` (any UI button, not free-typed text), route is **`recon`** — deterministic, no LLM call needed.
3. Else if the event's `action` is one of `plan_accept` / `plan_reject` / `confirm` / `reject`, route is **`recon`** — same fast path, covers non-button ways of sending those same actions.
4. Else if the typed `raw_text` is empty after stripping, route is **`chat`** (nothing to classify).
5. Else if the session digest shows an open question **and** the stripped, lowercased text is a bare word like `yes`/`ok`/`accept`/`decline`/`no` etc., route is **`answer`** — this is the "one-word-verb fast path" so a bare "yes" while a card is open is treated as answering that card, not as small talk.
6. Otherwise, exactly **one LLM call** classifies the free text as `recon` or `chat` (max 8 tokens — just the one word). If that call raises (no API key, network failure, etc.) **or** the reply doesn't literally start with `recon`, the route defaults to **`chat`** — the module's stated invariant is "classification failure degrades toward answering, never acting."

Note: the design spec originally called for a 5-way split (`recon_action` / `state_question` / `file_question` / `plan_response` / `out_of_scope`); the shipped code narrows this to the binary `recon | chat` (plus the deterministic `answer` fast-path above) — a documented narrowing, not a bug.

### 2.3 Routing decision #2 — `recon_runtime.handle()`

Once `agent_intent` says `recon` or `answer`, `session_loop` calls `recon_runtime.handle(case_id, event, route)`. This is a second condition ladder, on top of the session's own `phase`:

```mermaid
flowchart TD
    h([handle event, route]) --> d1{"route == 'answer'\nOR event has question_id?"}
    d1 -- yes --> fAnswer["answer_question()"]
    d1 -- no --> d2{"button + action\n== 'plan_accept'?"}
    d2 -- yes --> fAccept["accept_plan()"]
    d2 -- no --> d3{"button + action\n== 'plan_reject'?"}
    d3 -- yes --> fDecline["decline_plan()"]
    d3 -- no --> d4{"recon never started\nOR phase == 'profiling'?"}
    d4 -- yes --> fStart["start_recon()"]
    d4 -- no --> d5{"phase == 'planning'?"}
    d5 -- no --> fStatus1["recon_status()<br/>(phase is running/closed — just report state)"]
    d5 -- yes --> d6{"plan card still open\nAND text is accept/decline word?"}
    d6 -- yes --> fAnswer2["answer_question()<br/>(applies to q-plan-1)"]
    d6 -- no --> d7{"plan card\nstill open?"}
    d7 -- yes --> fStatus2["recon_status()<br/>(nudge — plan still needs an answer)"]
    d7 -- no --> fStart2["start_recon()<br/>(plan was declined earlier — reopen the card)"]
```

**Flow:**
1. If the event is itself an answer (route `answer`, or it carries a `question_id`) → **`answer_question()`** — this check wins over everything else, including button actions.
2. Else if it's a button press with `action == "plan_accept"` → **`accept_plan()`** directly (bypasses `answer_question`'s question-matching logic entirely).
3. Else if it's a button press with `action == "plan_reject"` → **`decline_plan()`** directly.
4. Else if reconciliation hasn't started yet for this session, or the phase is still `"profiling"` → **`start_recon()`** (first touch, or a retry before profiling finished).
5. Else if phase is `"planning"`:
   - and the plan card (`q-plan-1`) is still open **and** the typed text is a recognized accept/decline word → **`answer_question()`**, which will itself dispatch to `accept_plan`/`decline_plan` (see §2.4).
   - and the plan card is still open but the text isn't a recognized word → **`recon_status()`** (a nudge — nothing changes, it just restates that the plan card needs an answer).
   - and the plan card is **not** open (it was declined earlier, so the question got closed with no plan approved) → **`start_recon()`** again, which re-opens the same drafted plan as a fresh question rather than re-drafting from scratch.
6. Otherwise (phase `"running"` or `"closed"`) → **`recon_status()`**, a pure read of the current session digest.

### 2.4 The four lifecycle functions

| Function | Fires when | What it does | What happens next |
|---|---|---|---|
| **`start_recon()`** | First recon-routed event for a session, or phase stuck at `profiling`, or a fresh recon request after the plan was declined | If `plan.json` already exists and is approved → just reports status (idempotent). If drafted-but-not-approved → re-opens the existing `q-plan-1` card. Otherwise (true first run): calls `build_profiles.build_and_persist()`, copies profile JSON into `p3/session-<n>/profiles/`, computes tender totals from `CellStore`, calls `agent_recon.draft_coverage_plan()` to build a `CoveragePlan` (every tender with real activity claimed by exactly one plan entry; zero-activity tenders folded into one waived entry; anything unclaimed becomes a loud "needs human review" entry rather than a silent drop), writes `plan.json` with `approved: null`, and opens pending question **`q-plan-1`** listing every plan entry with an Accept/Modify/Decline prompt. | Waits — the reply comes back through `handle()` either as a button (`plan_accept`/`plan_reject` → `accept_plan`/`decline_plan` directly) or as text through `answer_question()`. |
| **`accept_plan()`** | Button `plan_accept`, or `answer_question()` resolving `q-plan-1` to an accept word | Guards against double-accept (already-approved → just status). Marks the plan draft approved, marks `q-plan-1` answered, commits `phase: running`, then constructs a `_Battery` and calls `battery.run()` — the entire tie-dispatch sequence (§2.5/§3). After the battery returns, commits `plan_status`, `confirmed`, the battery's new `pending_questions` (typically `q-01`, `q-02`), a deduped `findings_summary`, and the dispatch budgets (`max_concurrent_dispatches: 4`, `per_dispatch_reverse_lookup_cap: 3`) onto the session state, then calls `_maybe_close()`. | Battery output ties/findings/hypotheses land in `p3/session-<n>/*.jsonl`; if the battery raised no open questions, `_maybe_close()` closes the session immediately — otherwise it waits on `q-01`/`q-02`. |
| **`decline_plan()`** | Button `plan_reject`, or `answer_question()` resolving `q-plan-1` to a decline word | Marks `q-plan-1` answered, commits phase back to `planning` (not `running` — nothing was dispatched), replies that plan edits aren't wired into chat yet. | Session sits in `planning` with no open plan card; the next non-bare-word message routes through `handle()`'s planning branch back into `start_recon()`, which reopens the same drafted plan. |
| **`answer_question()`** | route `answer`, or a bare accept/decline word while `q-plan-1` is open | Resolves *which* question the reply is for: explicit `question_id` on the event, else `q-plan-1` if that's the only thing open, else the sole open question if there's exactly one — if none of that resolves to something actually open, replies "already answered" + current status rather than guessing. If the resolved question **is** `q-plan-1` → delegates straight to `accept_plan()`/`decline_plan()` based on the text (or asks for a clearer accept/decline if the text is ambiguous). If it's **`q-01`** (the SUMMARY!E22 park) → builds a fresh `attempt=2` dispatch packet with the human's answer embedded in `packet.answers`, re-runs it through the *same* `run_subA`/`suba_tie_ai` path as the original attempt, records the new outcome, flips `plan-04b-summary` to `tied`. If it's **`q-02`** (the cross-family escalation follow-up) → no re-dispatch at all — the free-text answer is recorded directly against whichever plan entries (`plan-04`/`plan-05`/`plan-06`) carry that exception, flipping them from `tied_with_open_exception` to `tied`. | Calls `_maybe_close()` after applying the answer — session moves to `closed` only once every pending question is answered **and** phase was `running`. |

### 2.5 The 6-exit harness loop (`harness.run_subA`)

Every dispatched tie — from the heuristic `suba_tie.py` and the real LLM-backed `suba_tie_ai.py` alike — runs through the *same* mediated loop. Only Exit 1 is success; the worker cannot end a run on its own terms except by parking (calling `ask_recon_agent`), and even a well-formed "final answer" can be forced back to `INVALID_OUTCOME` by the gate.

```mermaid
flowchart TD
    disp([worker_fn(packet, cellstore, active_hypotheses)]) --> raised{"worker raised?"}
    raised -- "ParkRequested<br/>(called ask_recon_agent)" --> exit3["EXIT 3 — parked<br/>Outcome verdict=PARKED, question=&lt;text&gt;<br/>→ becomes q-01/q-02 for the human"]
    raised -- "BudgetExhausted<br/>(&gt;18 tool calls in a dispatch,<br/>OR 10 turns used with no submit_outcome)" --> exit4["EXIT 4/5 — budget exhausted<br/>Outcome verdict=BUDGET_EXHAUSTED"]
    raised -- "no (worker called submit_outcome)" --> gate{"gate_schema_check(outcome):<br/>required fields for THIS verdict present?<br/>(contracts/outcome.py VERDICT_REQUIRED_FIELDS)"}
    gate -- fail, 1st time --> repair["one repair bounce:<br/>tool result tells the model exactly\nwhich fields are wrong, resubmit"]
    repair --> gate
    gate -- "fail, repair already used" --> exit2["EXIT 2 — forced_invalid_outcome<br/>Outcome verdict=INVALID_OUTCOME, gate_errors=[...]"]
    gate -- pass --> exit1["EXIT 1 — accepted<br/>the ONLY success exit<br/>(re-execution check exists in harness.py but\nrecon_runtime always passes reexecute_fn=None,\nso it never actually runs today)"]
```

**Flow:**
1. `run_subA` calls `worker_fn(packet, cellstore, active_hypotheses)` — for real ties this is `suba_tie_ai.diagnose_tie_llm`, which itself runs an inner tool-calling loop (resolve_side / verify_tie / reverse_lookup / read_cell / resolve_formula / ask_recon_agent / submit_outcome) capped at **10 turns** and **18 tool calls** total.
2. If the worker calls `ask_recon_agent`, it raises `ParkRequested` → **Exit 3 (`parked`)**: the outcome's verdict is `PARKED` and its `question` field is exactly what becomes pending question `q-01` or `q-02` back in `recon_runtime`.
3. If the worker exceeds 18 tool calls in one dispatch, **or** exhausts all 10 turns without ever calling `submit_outcome`, it raises `BudgetExhausted` → **Exit 4/5 (`forced_budget_exhausted` / `turn_cap_budget_exhausted`)** — same exception in code, the exit-name table just distinguishes the two causes.
4. Otherwise the worker called `submit_outcome` with a verdict. The gate runs `gate_schema_check()` against that verdict's required fields (from `contracts/outcome.py`'s `VERDICT_REQUIRED_FIELDS`).
5. If the schema check fails and this is the **first** failure for this dispatch, `suba_tie_ai` gets exactly **one repair bounce**: the tool result tells it precisely which fields are missing/wrong, and it gets one more `submit_outcome` attempt.
6. If the schema check fails **again** (or the repair budget is already used), the outcome is discarded and replaced with a synthetic `INVALID_OUTCOME` carrying `gate_errors` → **Exit 2 (`forced_invalid_outcome`)**.
7. If the schema check passes, the outcome is accepted as-is → **Exit 1 (`accepted`)** — the only exit that counts as a confirmed tie. (Exit 1's design also allows a re-execution check on numeric verdicts, via a `reexecute_fn`; in the current build `recon_runtime` always passes `reexecute_fn=None`, so that particular check is defined but never actually exercised.)
8. A defined-but-unused **Exit 6 (`wall_clock_timeout`)** exists in the exit-name table but nothing in `harness.run_subA` or `suba_tie_ai` enforces an actual wall-clock limit today — it's a named slot for later, not a live code path.

---

## 3. Two concrete turns, end to end (sequence)

Rather than one generic "a turn happens" diagram, here are the two turns that actually do the interesting work, both traced from `recon_runtime.py`'s real functions.

### 3.1 Turn A — the user accepts the plan (`accept_plan` → `_Battery.run()`)

```mermaid
sequenceDiagram
    actor U as User (frontend)
    participant API as platform-api
    participant Inbox as inbox.jsonl
    participant Loop as session_loop.py
    participant Intent as agent_intent.py
    participant Runtime as recon_runtime.handle()
    participant Battery as _Battery.run()
    participant Recon as agent_recon.wake()
    participant Suba as suba_tie_ai.diagnose_tie_llm()
    participant Harness as harness.run_subA (§2.5)
    participant Verifier as verifier.py / cellstore.py
    participant Files as p3/session-&lt;n&gt;/*.jsonl

    U->>API: click Accept on the q-plan-1 card<br/>(button, action=plan_accept)
    API->>Inbox: append event {source: button, action: plan_accept}
    Loop->>Inbox: drain tail
    Loop->>Intent: classify_intent(event)
    Intent-->>Loop: route = recon (fast path: source == button, §2.2 step 2)
    Loop->>Runtime: handle(case_id, event, "recon")
    Runtime->>Runtime: matches handle()'s 2nd check (button+plan_accept) → accept_plan()
    Runtime->>Runtime: mark plan approved, q-plan-1 answered, phase → running
    Runtime->>Battery: new _Battery(case_id).run()
    loop per plan family (cash, SS<->SPA, AMEX, card-credit, card-debit, TNG, SUMMARY...)
        Battery->>Recon: wake(batch, findings_tail, active_hypotheses)
        Recon-->>Battery: per-tie guidance string (1 LLM call, JSON map; falls back to generic text on failure)
        Battery->>Suba: dispatch packet (assembler.assemble_tie_packet)
        Suba->>Verifier: resolve_side (lhs, rhs) then verify_tie
        Verifier-->>Suba: day-grid, checked/matched, lhs_sum/rhs_sum
        Suba->>Harness: submit_outcome(verdict, ...)
        Harness-->>Battery: HarnessResult (Exit 1 accepted, or Exit 2/3/4 — §2.5)
        Battery->>Files: append ties.jsonl wave, findings.jsonl tie_outcome, work/tie/&lt;id&gt;.json
    end
    Battery->>Battery: residuals.net_residuals() across card-credit/card-debit/wallet
    alt ≥3-family correlation found
        Battery->>Files: append findings.jsonl residual_correlation + open question q-02
    end
    Battery->>Battery: tie-007 (SUMMARY!E22 internal consistency) via same harness path
    alt worker parks or returns non-clean verdict
        Battery->>Files: open question q-01
    end
    Battery-->>Runtime: narration text + plan_status + confirmed + pending_questions
    Runtime->>Files: commit session.jsonl (phase=running, plan_status, confirmed, findings_summary)
    Runtime->>Runtime: _maybe_close() — stays open (q-01/q-02 pending)
    Runtime-->>Loop: reply text
    Loop->>Files: append turns.jsonl
    U->>API: GET /cases/{id}/recon/session (poll — no SSE)
    API->>Files: read tail
    API-->>U: phase, plan_status, confirmed ties, open questions q-01/q-02
```

**Flow:**
1. The user clicks **Accept** on the plan card — this is a button event (`source: button, action: plan_accept`), so `agent_intent` routes it to `recon` via its fast path (no LLM call, §2.2 step 2) and `handle()` sends it straight to `accept_plan()` (§2.3 step 2, bypassing `answer_question`'s question-matching entirely).
2. `accept_plan()` marks the plan approved, closes `q-plan-1`, commits `phase: running`, then builds a `_Battery` and calls `run()` — this single call is what does *all* of the actual reconciliation work synchronously, inside the same request.
3. For each plan family in turn, the battery calls `agent_recon.wake()` — one real LLM call per dispatch batch that writes a short guidance sentence per tie (e.g. "check hyp-card-swap-netting before concluding a genuine variance"), falling back to generic guidance if the call or its JSON parse fails.
4. Each tie's dispatch packet goes to `suba_tie_ai.diagnose_tie_llm()`, which calls `verifier.resolve_side`/`verify_tie` (via tool calls) to get real numbers, then must call `submit_outcome` — all mediated by `harness.run_subA`'s 6-exit gate (§2.5).
5. After the card family, the battery computes cross-family residual correlations (`residuals.net_residuals`); if a ≥3-family correlation is found, it dispatches `suba_crosstie.run` and — only if that returns a `scoped_question` — opens **`q-02`**.
6. The battery's last dispatch is always `tie-007` (SUMMARY!E22 internal consistency) through the same harness path; if the worker parks or returns anything other than a clean MATCHED-family verdict, it opens **`q-01`**.
7. The battery returns a narration string plus `plan_status`/`confirmed`/`pending_questions`, which `accept_plan()` commits onto `session.jsonl` in one `_commit_session` call, then checks `_maybe_close()` — the session stays open here because `q-01`/`q-02` are pending.
8. The frontend's ongoing poll (`GET /cases/{id}/recon/session`) picks up the new phase, confirmed ties, and open questions on its next tick — there's no push notification.

### 3.2 Turn B — the user answers q-01 (`answer_question` → re-dispatch, attempt 2)

```mermaid
sequenceDiagram
    actor U as User (frontend)
    participant API as platform-api
    participant Inbox as inbox.jsonl
    participant Loop as session_loop.py
    participant Intent as agent_intent.py
    participant Runtime as recon_runtime.answer_question()
    participant Suba as suba_tie_ai.diagnose_tie_llm()
    participant Harness as harness.run_subA
    participant Files as p3/session-&lt;n&gt;/*.jsonl

    U->>API: types an answer into the q-01 QuestionCard
    API->>Inbox: append event {question_id: "q-01", raw_text: "..."}
    Loop->>Inbox: drain tail
    Loop->>Intent: classify_intent(event)
    Intent-->>Loop: route = answer (event.question_id is set — §2.2 step 1, wins over everything)
    Loop->>Runtime: handle() → matches 1st check → answer_question()
    Runtime->>Runtime: resolve qid = "q-01" (explicit on event), confirm it's still open
    Runtime->>Files: append findings.jsonl user_answer, mark q-01 answered
    Runtime->>Runtime: build attempt=2 packet via assemble_internal_consistency_packet(answers=[{question_id:"q-01", text}])
    Runtime->>Suba: run_subA(packet, worker_fn=diagnose_tie_llm, cellstore, active_hypotheses=[])
    Suba->>Suba: reads packet.answers, calls read_cell/resolve_formula, submit_outcome
    Suba->>Harness: submit_outcome(verdict, narrative, ...)
    Harness-->>Runtime: HarnessResult (Exit 1/2/3 — §2.5)
    Runtime->>Files: append ties.jsonl (attempt=2), findings.jsonl tie_outcome, work/tie/tie-007.json round=2
    Runtime->>Runtime: plan-04b-summary → tied, confirmed += tie-007
    Runtime->>Runtime: _maybe_close() — closes IF q-02 is also already answered
    Runtime-->>Loop: reply text ("Answer applied to tie-007 (re-dispatched as a2): ...")
    Loop->>Files: append turns.jsonl
```

**Flow:**
1. The user types a reply into the still-open `q-01` QuestionCard. The event arrives carrying `question_id: "q-01"` — `agent_intent`'s very first check (§2.2 step 1) routes this to `answer`, unconditionally, before any other rule is even evaluated.
2. `handle()`'s first branch (§2.3 step 1) sends it to `answer_question()`. Because the event already names `q-01` explicitly, question resolution is trivial — no need to fall back to "the only open question."
3. The human's answer is logged as a `user_answer` row in `findings.jsonl`, and `q-01` is marked answered in session state — this happens **before** any re-dispatch, so the record survives even if the re-dispatch itself fails.
4. `answer_question()` builds a **new dispatch packet at `attempt=2`**, embedding the human's answer in `packet.answers` — this is a real re-dispatch through the identical `run_subA`/`suba_tie_ai.diagnose_tie_llm` path used for attempt 1, not a hardcoded resolution.
5. The worker reads `packet.answers`, typically calls `read_cell`/`resolve_formula` to confirm the human's explanation against the workbook, then calls `submit_outcome` — subject to the exact same 6-exit gate as any other dispatch.
6. The outcome is written to `ties.jsonl` (a new wave, `attempt: 2`) and `work/tie/tie-007.json` under a `round: 2` entry (the combined-file format keeps both attempts, keyed by round).
7. `plan-04b-summary` flips to `tied` and `tie-007` joins `confirmed`. `_maybe_close()` runs again — the session only closes if `q-02` (the other open question, if any) has *also* already been answered.

---

## 4. v1 audit UI — a separate, read-only layer on top

This is the earlier "3-doc spec set" system (`docs/archive/client/`). It reads pipeline artifacts (old **and** new) but never touches session state directly — it's a report over whatever is on disk, refreshed on demand.

```mermaid
flowchart TB
    subgraph PIPE["pipeline artifacts (read only from here)"]
        p1out[("p1/, p2a2/")]
        p3new[("p3/session-&lt;n&gt;/, sessions/session-&lt;n&gt;/<br/>(new p3-recon)")]
        p3old[("archive/p3/, archive/p4/<br/>(old categorization/recon)")]
    end

    subgraph CAPI["backend/services/client-api (clientapi)"]
        joins[joins.py / resolve.py / journey.py<br/>4 backend joins]
        findings["findings.py<br/>findings = f(artifacts), pure, no LLM"]
        api[api.py<br/>~14 GET endpoints]
    end

    clientdir[("cases/&lt;id&gt;/client/<br/>bugs.json, exports/, status/, audit/*.json")]

    subgraph FE2["frontend"]
        tabs["Overview / Reconciliation / Categorization tabs"]
    end

    p1out --> joins
    p3new --> joins
    p3old --> joins
    joins --> findings
    findings -- "writes" --> clientdir
    clientdir --> api
    api -- "JSON (Next rewrite → localhost:8000)" --> tabs

    cli[["python -m client_audit cases/&lt;id&gt;<br/>(client_audit.py shim, serverless)"]] --> findings
    refresh[["POST /cases/{id}/refresh"]] --> findings
```

Note the two live generations feeding the same shell: the **Reconciliation** tab is the new `p3recon/*` components hitting `/cases/{id}/recon/*` (session-backed, §2 above); **Overview**'s `ReconSummary` and the **Transaction Journey** still hit `/cases/{id}/recon-legacy/*`, which reads the *old* batch p4 output. Categorization tab reads old `/patterns`, `/measures` — p4-categorization proper doesn't exist yet.

**Flow:**
1. Pipeline artifacts accumulate on disk from three sources: current p1/p2a2 output, the new live p3-recon session trees, and old archived p3/p4 categorization/reconciliation output.
2. `joins.py` / `resolve.py` / `journey.py` in `backend/services/client-api` read across all of those and produce four backend joins (pattern join, record map, tie join, reverse indexes).
3. `findings.py` is a **pure function** over those joins — no LLM call, deterministic — and writes `cases/<id>/client/audit/{findings,p3_findings,p4_findings,summary}.json`.
4. This can be triggered two ways: on demand via `POST /cases/{id}/refresh`, or offline/serverless via `python -m client_audit cases/<id>` (the `client_audit.py` shim at the repo root).
5. `api.py` exposes ~14 GET endpoints as reshapes of the same joins plus the written findings files.
6. The frontend's tabs call those endpoints — but not uniformly: the Reconciliation tab reads the new session-backed routes, while Overview/Categorization still read the legacy report routes over old pipeline output.
7. Everything this layer writes lands under `cases/<id>/client/` — it never writes back into `p1/`, `p2a2/`, or the p3-recon session trees.

---

## 5. First-principles diagram (reference this one)

Everything above collapses to five ideas:

1. A **batch pipeline** (p1 → p2a2) turns raw spreadsheets into structured, case-scoped facts on disk. It's file-in, file-out, no sessions.
2. **p3 reconciliation** is not a batch stage — it's a **live session**: a durable event log (`inbox.jsonl` → `sessions/`) that one single-writer runtime drains, with LLM agents proposing/deciding and deterministic services (`cellstore`/`verifier`/`residuals`) being the only things allowed to touch numbers.
3. The runtime's own loop is: **event → intent classify → recon plan → dispatch tie workers → 6-exit harness → verified outcome → append to session**. p4 categorization would consume p3's confirmed ties, but doesn't exist yet.
4. A **separate read-only reporting layer** (v1 audit UI) sits above all pipeline output — old and new — and reshapes it into ~14 endpoints + a findings feed, entirely decoupled from the live session.
5. The **frontend is one shell, two backends' worth of data**: some tabs/components read the new session-backed `/recon/*` routes, others still read the legacy `/recon-legacy/*` batch-era routes — both coexist today, deliberately, mid-migration.

```mermaid
flowchart TB
    xlsx[("raw .xlsx files")]

    xlsx --> pipeline

    subgraph pipeline["1 · batch pipeline (file-in, file-out)"]
        direction LR
        p1b[p1 extraction] --> p2b[p2a2 case-prep]
    end

    pipeline --> facts[("case facts on disk<br/>records · dims · values · shape")]

    facts --> session

    subgraph session["2+3 · p3 reconciliation session (event-driven, single writer)"]
        direction TB
        ev[("event log<br/>inbox.jsonl")] --> classify[intent classify]
        classify --> plan[recon plan<br/>agent_recon]
        plan --> dispatch[dispatch tie workers<br/>suba_tie / suba_tie_ai / suba_crosstie]
        dispatch --> harness6[6-exit harness loop]
        harness6 --> det[["deterministic services<br/>cellstore · verifier · residuals<br/>(ONLY thing that computes numbers)"]]
        det --> harness6
        harness6 --> append[append verified outcome]
        append --> ev
    end

    session --> sessionfiles[("session artifacts<br/>ties.jsonl · findings.jsonl · audit.jsonl")]

    sessionfiles -.->|"confirmed ties (deferred)"| p4c["4 · p4 categorization<br/>(not built)"]

    facts --> report
    sessionfiles --> report
    oldfacts[("legacy/archived pipeline output")] --> report

    subgraph report["4 · read-only reporting layer (decoupled, on-demand)"]
        direction LR
        gen["findings = f(artifacts)<br/>pure, no LLM"] --> rjson[("client/audit/*.json")]
    end

    session -.->|"live poll, no SSE"| shell
    report --> shell

    subgraph shell["5 · frontend shell (two backends, one UI)"]
        direction LR
        tabnew["Reconciliation tab<br/>→ new session API"]
        tabold["Overview / Categorization<br/>→ legacy report API"]
    end

    style session fill:#2a1a3a,color:#fff
    style report fill:#1a2a3a,color:#fff
    style p4c stroke-dasharray: 5 5
```

**Flow:**
1. Raw `.xlsx` files go through the **batch pipeline** (p1 extraction → p2a2 case-prep) and come out as case facts on disk — file-in, file-out, nothing stateful.
2. Those facts feed the **p3 reconciliation session**, which is event-driven rather than batch: an event lands in the log, gets intent-classified, turns into a coverage plan, and gets dispatched to tie workers.
3. Every tie worker runs through the **6-exit harness loop**, which calls the deterministic services (`cellstore`, `verifier`, `residuals`) — the only components in the whole system allowed to compute a number — and loops until it gets a clean verified exit.
4. The verified outcome is appended back onto the event log and into the session's artifact files (`ties.jsonl`, `findings.jsonl`, `audit.jsonl`). Confirmed ties are the designed input to **p4 categorization**, which doesn't exist yet — that arrow is dashed because nothing consumes it today.
5. Independently of all that, a **read-only reporting layer** pulls from case facts, session artifacts, and legacy archived output alike, runs a pure `findings = f(artifacts)` function, and writes a findings feed — on demand, not live.
6. The **frontend shell** is the one place both worlds meet: its Reconciliation tab polls the live session API, while its Overview/Categorization tabs still read the older report API — both wired into the same UI today, mid-migration.

---
