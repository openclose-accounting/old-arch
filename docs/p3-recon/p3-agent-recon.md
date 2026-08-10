# agent_recon — the harness, as actually built

A reference for the live `agent_recon` tool-calling loop: how it's invoked,
what request actually goes to the model, what it's told, what tools it has,
how its loop terminates, and where it currently falls short. **Everything
here is grounded in the real code and a real captured `llm_calls.jsonl`**
(session-10, run 2026-07-22 against the live OpenAI `gpt-4.1` backend), not
the design docs — where code and design diverge, this doc follows the code
and says so.

Code: [`backend/harness/agents/agent_recon.py`](../../backend/harness/agents/agent_recon.py)
(loop + tool schemas + system prompt),
[`backend/harness/agents/recon_runtime.py`](../../backend/harness/agents/recon_runtime.py)
(invocation + tool *implementations*),
[`backend/harness/agents/session_loop.py`](../../backend/harness/agents/session_loop.py)
(the drain that calls it),
[`backend/harness/agents/llm_client.py`](../../backend/harness/agents/llm_client.py) (the
raw call).

---

## 1. Invocation surface — how agent_recon comes alive

There is no daemon and no timer. agent_recon does not "run" between messages;
it is spun up fresh, synchronously, on an inbound event, and dies when the
turn ends. The chain, every time:

```
HTTP (frontend / curl / script)
  POST /cases/{id}/recon/chat        (source: chat)
  POST /cases/{id}/recon/actions     (source: button)
  GET  /cases/{id}/recon/chat        (self-healing: drains before reading)
        │  platform-api's ONLY write: append the event to inbox.jsonl
        ▼
session_loop.drain_session(case_id)         session_loop.py:62
  for each inbox event with no turns.jsonl row yet:
    digest = recon_runtime.session_digest(case_id)          # line 87
    route  = agent_intent.classify_intent(event, digest)    # line 88
    if route == "chat":  agent_chat.reply(...)              # line 90  ← NOT agent_recon
    else:                recon_runtime.handle(case_id, event, route)   # line 94
        │
        ▼
recon_runtime.handle(case_id, event, route)     recon_runtime.py:865
  if no plan.json yet:  _bootstrap(case_id)      # deterministic first-run draft
  build one `user_text` string from the event
  ctx = _ToolContext(case_id)
  agent_recon.run_loop(case_id, user_text, tools=ctx.as_tools())   # line 901
```

Two things worth naming precisely:

- **The drain is synchronous per request, not a 2s tick.** The POST doesn't
  return until the whole loop (including every `subA_tie` dispatch it fans
  out) has finished. Under a two-layer lock (`threading.Lock` +
  `fcntl.flock` on `.drain.lock`) so a concurrent poll can't re-drain the
  same event mid-flight.

- **The old "wake trigger table" is dead.** `WAKE_TRIGGERS_IMMEDIATE` and
  `evaluate_wake_trigger()` still exist in `agent_recon.py:31,96` but
  **nothing calls them** — grep confirms zero references in
  `recon_runtime.py`/`session_loop.py`. They're vestigial from the
  battery-era design (design.md's "Wake policy" section describes a world
  that no longer runs). The real trigger is dead simple: *an unhandled
  inbox event exists* → drain → route → maybe agent_recon. There are no
  "hooks" in the event-subscription sense; there is one trigger, and it is
  "a message arrived."

The gate in front of agent_recon is `agent_intent.classify_intent` — if it
returns `chat`, **agent_recon never runs at all**; `agent_chat` answers
instead. This is load-bearing for the shortfalls in §7.

---

## 2. The actual request sent to the model

From the captured `llm_calls.jsonl` (session-10, first agent_recon call).
The raw payload `complete_with_tools` builds (`llm_client.py:112`):

```jsonc
{
  "model": "gpt-4.1",          // from OPENAI_MODEL
  "max_tokens": 1200,
  "messages": [ /* see below */ ],
  "tools": [ /* the 8 tools, §4 */ ]
  // NOTE what is absent: no temperature (→ model default, ~1.0),
  //                      no tool_choice (→ model decides freely),
  //                      no response_format, no seed.
}
```

**The `messages` array on the first call of a turn is exactly two entries:**

```
[ {role: "system", content: <3899-char loop prompt, §3>},
  {role: "user",   content: <the one event, ~247 chars>} ]
```

That is the entire context agent_recon starts a turn with. **No prior
conversation, no plan, no session state is pushed into the prompt.** As the
loop iterates, `run_loop` appends the model's assistant turns and the tool
results to this same array (`agent_recon.py:263,304`), so a *later* call
within the same turn looks like:

```
system
user: "(answering question q-1) confirm all"
assistant: (tool_calls: [get_plan_status])
tool:      {"entries": [{plan-01 …}, …]}
assistant: (tool_calls: [amend_plan])
tool:      {"results": [{plan-01 confirm ok} …]}
assistant: (tool_calls: [subA_tie ×7])
tool:      {"tie_id":"tie-001","verdict":"MATCHED", …}
tool:      … (one result per dispatch)
…
```

So context grows *within* a turn from tool results, but every new turn (new
inbound message) starts over from the bare two-message array. **agent_recon
is stateless across turns except for what it re-reads from disk via its own
read tools.**

The `user_text` is templated by `handle()` (`recon_runtime.py:874-898`),
not passed raw:

| Situation | `user_text` the model receives |
|---|---|
| First event ever (no plan yet) | `"A coverage plan has just been drafted for this case. Call get_plan_status, then present it to the user via ask_user for confirmation…"` |
| Event carries/resolves a `question_id` | `"(answering question q-1) <raw_text>"` |
| Button event | `"[button action=plan_accept]"` |
| Plain chat | the raw text verbatim |

---

## 3. The system prompt (what it's told to be)

The full 3899-char prompt is `_LOOP_SYSTEM` (`agent_recon.py:150-170`). Its
substance, faithfully:

- **Identity + output contract:** *"You are agent_recon, the decider in a
  live tax reconciliation session. You are handed ONE inbound chat/button
  event and must decide what to do about it, using tools — your tool calls
  … ARE your output, not narration alone."*
- **Tool taxonomy in three tiers** (read / mid-loop action / terminal), each
  tool described inline (§4).
- **The consent rule:** *"an explicit user instruction is its own consent …
  Something YOU noticed that the user didn't ask about goes through
  ask_user first."*
- **A CRITICAL block on "accept means finish":** *"If the user accepts the
  coverage plan, do NOT stop after amend_plan confirms the entries. In the
  SAME turn, go on to call subA_tie for every newly-confirmed entry … until
  each has either reached a terminal verdict or produced something that
  needs a human … only THEN call reply/ask_user."*
- **The hard exit rule:** *"Never end a turn having only called
  amend_plan/subA_tie with no reply/ask_user."*
- **The integrity rule:** *"Never fabricate a verdict or number yourself;
  only subA_tie's dispatched workers compute those."*

Note what the prompt is entirely framed around: **executing reconciliation
work.** Confirm the plan, dispatch ties, report outcomes. It does not ask
the model to first work out *what kind of thing the user wants* — see §7.

---

## 4. The tools (all 8, exactly as sent)

Confirmed present in the request: `tie_data`, `get_plan_status`,
`get_findings_digest`, `get_open_questions`, `amend_plan`, `subA_tie`,
`ask_user`, `reply`. Schemas at `agent_recon.py:172-228`; implementations
injected by `recon_runtime._ToolContext.as_tools()` (`recon_runtime.py:854`).

**Read tools** (never mutate; the *only* way the agent learns session state):

| Tool | Args | Returns |
|---|---|---|
| `tie_data` | `tie_id? family? sheet? status? verdict? query? include_history?` | current-state row(s) per matched tie; `include_history:true` adds each tie's full round record from `work/tie/<id>.json` |
| `get_plan_status` | `family?` | the live `plan.json` entries (id, family, source, counterpart, status, tie_id) |
| `get_findings_digest` | `types? since_seq?` | recent findings-log rows |
| `get_open_questions` | — | currently-open `pending_questions` |

**Mid-loop actions** (mutate state; callable any number of times; NOT
terminal):

| Tool | Args | Effect / guard |
|---|---|---|
| `amend_plan` | `entries:[{op, id?, family?, source?, counterpart?, rationale?, tie_id?, note?}]`, `op ∈ {add, confirm, edit, remove, resolve_exception}` | edits the one cumulative `CoveragePlan` in place; may only touch entries still `proposed` (except `resolve_exception`) |
| `subA_tie` | `tie_id, guidance, answers?` | dispatches a tie through the harness. **A new tie is refused unless its plan entry is `confirmed`.** Also — real limitation — `tie_id` must be one of the 7 hardcoded `tie-001`…`tie-007`; any other id returns an error, so a plan entry the model invented can never actually dispatch |

**Terminal core-text** (the turn's statement of record; ≥1 required to end):

| Tool | Args | Effect |
|---|---|---|
| `ask_user` | `text, options?` | opens a `pending_questions` card (mints a `q-N` id); free-text box always present regardless of `options` |
| `reply` | `text` | plain answer; mutates nothing |

Plain assistant text produced between tool calls is **subtext** — captured
and shown to the user (`agent_recon.py:264-265`), interleaved, always
visible. `ask_user`/`reply` text is **core text** and is what lands in
`turns.jsonl`'s `reply.text`.

**Nested LLM calls** (agent_recon's loop is not the only model call in a
turn): inside the `subA_tie` implementation, `agent_recon.wake()` is called
to author per-tie guidance (`recon_runtime.py:430`), and the dispatched
`suba_tie_ai` worker runs its *own* tool-calling loop per tie. One "confirm
all" turn in session-10 produced 24 `agent_recon` calls + 21 `suba_tie_ai`
calls in `llm_calls.jsonl`.

---

## 5. How the loop works (`run_loop`, agent_recon.py:233-319)

It is **not** goal/objective-driven in any explicit sense — there is no
stated objective object, no "am I done with the user's goal?" check. The
loop's only termination condition is structural: **at least one
`reply`/`ask_user` call has been made.**

```
messages = [system, user_text]
for turn in range(_MAX_TURNS = 14):
    assistant = complete_with_tools(messages, TOOLS, max_tokens=1200)
    append assistant (its plain content, if any, is captured as subtext)
    if no tool_calls:
        if already closed_with_core_text: break        # done
        else: inject "you must end with reply/ask_user" and continue
    for each tool_call (hard cap _MAX_TOOL_CALLS = 48):
        run the tool, append its result
        if it was ask_user/reply and succeeded: closed_with_core_text = True
    if closed_with_core_text: break                    # ← the exit
```

Consequences of this exact shape:

- **The exit is "said something official," not "finished the job."** The
  loop stops the moment a `reply`/`ask_user` succeeds. The "finish the work"
  behavior (dispatch all confirmed ties before replying) is enforced *only*
  by the system-prompt CRITICAL block, not by the loop — a model that
  replies early simply ends the turn early. There is no verifier that the
  confirmed work actually got dispatched.
- **Budgets bound runaway, not correctness.** 14 turns, 48 tool calls; on
  overflow the tool returns an error telling the model to wrap up. Nothing
  checks that what it did was *right* — cf. the hallucinated "late-filing
  penalty" plan entry from live testing, which the loop accepted and wrote.
- **Failure fallback:** if the budget runs out with no core-text call, a
  canned "I wasn't able to reach a clear answer…" string is appended
  (`agent_recon.py:314`).

---

## 6. What agent_recon knows about session state — the short answer: almost nothing is *given*; it must *fetch*

This is the single most important structural fact, and it's easy to miss.

- **`session_digest` is computed every drain** (`recon_runtime.py:218`) —
  `{status(open/caught_up), recon_started, open_questions, confirmed,
  findings_summary}` — **but it is passed only to `agent_intent` and
  `agent_chat`** (`session_loop.py:87-91`). **It is NOT passed to
  agent_recon.** The actor with all the power gets none of the pre-computed
  summary.
- **No conversation history is passed to agent_recon at all.** Contrast
  `agent_chat.reply()`, which explicitly receives `history` (last 10 turns,
  `agent_chat.py:42,60`). agent_recon's message array is `[system,
  user_text]` and nothing else (§2, confirmed in the capture).
- **So the ONLY way agent_recon learns anything about the session is by
  choosing to call `get_plan_status` / `get_open_questions` /
  `get_findings_digest` / `tie_data` during the turn.** If it doesn't call
  them, it's flying blind; and even when it does, it sees opaque structured
  rows (`family: "SS <-> SPA cross-check"`), never the actual thing the user
  said two turns ago.

`phase` is retired — `session_digest`'s docstring says so
(`recon_runtime.py:221`) — and nothing routes on it. State is now the plan
entries' own statuses plus `pending_questions`, read on demand.

---

## 7. Diagnosed shortfalls (as of this capture)

Grounded in the live session-10 run and a second manual transcript.

1. **No cross-turn memory for the actor (root cause).** agent_recon starts
   every turn from `[system, user_text]` with no history and no digest
   (§6). Directly produces "there are no coverage plan entries for these two
   files" *after* it had drafted plan-02 (which is exactly those two files)
   two turns earlier — it simply doesn't remember. Asymmetric with
   agent_chat, which *does* get history but has no tools/data.

2. **The routing split fragments the conversation.** `agent_intent` sends
   each turn to *either* chat *or* recon, and only the winner runs, so no
   single agent ever holds both the conversation and the ability to act.
   Natural phrasing ("yea sure go for it") misroutes to chat, which then
   *claims* it did something ("I've noted your confirmation") while nothing
   changed on disk — the same dead-end feeling as the original hard-close
   bug, relocated.

3. **The agent never diagnoses the user's *objective*.** The system prompt
   (§3) frames every event as a reconciliation action to execute. There is
   no first step of "what is this person actually trying to do — reconcile?
   explain? investigate a discrepancy? compare two files? ask what a term
   means?" Not everything is a recon job, but the loop only has recon-shaped
   moves plus a bare `reply`. An investigative or explanatory ask either
   gets forced into the recon frame (hallucinated plan entries) or bounced
   to the toolless `agent_chat`. This is the "not agentic enough / goal
   unclear" gap: **the loop optimizes for "say something official and
   stop," not for "figure out and achieve what the user wants."**

4. **`subA_tie` is capped to a 7-tie hardcoded catalog.** The model can
   `amend_plan` a brand-new entry (e.g. PayPal), confirm it, and then
   *cannot* dispatch it — `tie_id` outside `tie-001…tie-007` errors. New
   scope is a dead end one ordinary message away.

5. **No correctness guard on mutations.** The loop's exit is structural
   (§5), so a hallucinated `amend_plan` (the "late-filing penalty" entry)
   is written and persisted with nothing to catch it; a follow-up "remove
   that, it's wrong" was ignored by the model and the bad entry stayed.

6. **Dangling questions break the answer shortcut.** Chat-routed turns don't
   close open plan cards, so `q-1` leaks open; when a later `q-2` also
   opens, `handle()`'s "if exactly one open question, attach the answer to
   it" shortcut (`recon_runtime.py:882`) fails on two, and a plain "yes"
   resolves to nothing ("no open question with the ID q-2").

Items 1–3 share a root: **agent_recon is a stateless, recon-framed executor
behind a lossy classifier, when what the copilot goal needs is a single
stateful agent that first works out the user's intent and then has both the
memory and the tools to pursue it.**
