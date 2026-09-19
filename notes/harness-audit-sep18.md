# Harness audit — orchestrator tools & system prompt (2026-09-18)

Empirical only: every claim below is from `llm_calls` / `orch_trace` / `orch_state` /
`recon_agent_submitto_orch` on `organization-my-organization`, case `case-001`. Performance
(latency, cost) is out of scope except where it's a symptom of wrong tool use.

## Runs audited

| run | user asked | orch LLM calls | bare-call rejections | text-only (no tool) | prompt tokens | dispatches | outcome |
|---|---|---|---|---|---|---|---|
| **A** `session-1/turn-012` | "Please reconcile all the files on this case." | 38 | 11 (29%) | 2 | 161k | 2 | budget hit, reply says "could not be completed" |
| **B** `session-4/turn-003` | "what can u do?" | 93 | **45 (48%)** | 14 | 326k | 0 | 8 rounds + ~10 close-out attempts, **4 replies emitted for one message** |
| **C** `session-5/turn-001` | "hi what can u do?" | 55 | 19 (35%) | 12 | 209k | 0 | 8 rounds (budget hit) for a capability question |

Tool calls the orch made, total per run:

- **A**: get_file_profile 10, query_files 8, query_relationships 6, get_relationship 4, submit_to_critic 4, case_overview 2, amend_gaps 2, assign_task 2, query_matches 2, set_objectives 1, get_working_notes 1, get_open_questions 1
- **B**: get_file_profile 19, get_case_metadata 19, case_overview 17, get_client_metadata 14, query_files 13, submit_to_critic 12, query_relationships 5, set_objectives 3, get_relationship 3, query_transactions 2, get_prior_session_reports 1, get_chat_compaction 1
- **C**: get_relationship 14, query_files 13, query_relationships 13, get_case_metadata 8, submit_to_critic 7, case_overview 2, query_matches 2, get_client_metadata 2, set_objectives 1, amend_gaps 1

`update_gap` was called **0 times in all three runs**. That means no gap was ever resolved, so the
gate could never say "done" and every run used up its round budget.

Counts include the duplicate call after each bare-call rejection (see P2).

---

## Your four questions, answered from the data

### 1. "orch does not assign task to agent recon"

It does, but it gets nothing useful back, so it looks like it never delegated.

- In run A the orch dispatched twice: `task-001` (no relationship ids) in round 3, and `task-002`
  (`relationship-001`) in round 4.
- agent-recon ran for real on task-001: `run-rules` → `start-batches` (**crashed:** `null value in
  column "session_id" of relation "case_state_working_notes"`) → sampled 4 sheets →
  `propose-relationship` ×6, **all refused with `file None is not on this case`** → wrote
  `note-002` on gap-01 explaining it couldn't get full coverage.
- task-002 **failed its gate**: `relationship-001: no finished run`.
- **What the orch actually saw** in rounds 4–8, every time:
  ```
  ## New findings (0)
    none — nothing new has landed since your last round
  ## Task task-001 returned
    gap gap-01 · 0 relationship(s)
  ```
  It never saw the crash, the 6 refusals, note-002, run 1, or that task-002 failed. In round 4 it
  read "0 relationship(s)" as *"agent-recon did not identify any additional relationships"*. The
  line is really `len(t.relationship_ids)`, the ids **the orch itself passed in** (none), not what
  recon produced. With nothing to act on, the orch went back to reading on its own.
- In runs B and C, not dispatching was correct: a capability question doesn't need recon. The
  problem there is P5/P8 (such questions get the full 8-round loop at all).

### 2. "orch calls many tools and tries to solve it itself (file relationships many times)"

Confirmed: get_relationship ×14 and query_relationships ×13 in run C, get_file_profile ×19 in
run B. Five causes compound:

1. **Memory wipes (P1).** From round 4–6 on, every round starts from a context holding only the
   round-N delta. There's no system prompt, no user question, and no record of earlier reads, so
   the orch starts over with `query_files → query_relationships → get_relationship`.
2. **Every read is paid twice (P2).** The "state what changed" guard rejects any tool call without
   text, *including reads*, so each read is issued, refused, then issued again.
3. **The prompt pushes toward reading (P6).** "Reading costs nothing … Read as much as you need"
   and "Do it yourself when it is reading existing records" are an open invitation.
4. **The catalogue lets it investigate files itself (P7).** get_file_profile, query_transactions
   and query_matches are row/shape-level tools, which contradicts "you do not read spreadsheets".
5. **Recon's output never reaches it (P3),** so reading is the only way it has to make progress.

### 3. "orch loops its reasoning; observe keeps showing the same thing"

Yes. The observe block is literally identical from round 4 to round 8 in run A (only the round
number changes), and the same holds in run C:

- `New findings (0)`. It's wrong in run A (P3), and correct but useless in C.
- `Task task-001 returned · 0 relationship(s)` is re-rendered **every round**, although it's
  meant to be a delta. `task-002` never appears because observe only renders `status ==
  "returned"`, and task-002 is `failed`.
- The gate reason `remaining_require_user_action: gap-01 (no task resolved it)` repeats each
  round. It's mislabelled, since gap-01 needs no user action.
- `## Already fetched` is **never rendered**: `orch_state.fetched = []` for runs A and C. The
  system prompt promises it ("Already fetched lists every id you have already read … do not
  re-issue a read"), so the rule the prompt relies on to stop re-reads has no data behind it.
- Rounds can end with **no action at all**: after 3 text-only iterations `run_round` returns
  `committed=False`. The next round then observes the same state again. Run C rounds 4–8 are
  all like this: reads, a paragraph of prose, the "Now act" nudge, more reads, and the round ends.

### 4. What it called, what it observed, what it should have called

**Run A: "reconcile all files"**

| round | called | observed | should have |
|---|---|---|---|
| 1 | case_overview (rejected as bare, re-issued) → set_objectives | 4 files, 1 relationship, 369 rows, 4 open qs | same, minus the rejection |
| 2 | query_relationships + query_files → amend_gaps (**one** vague gap for everything) | rel-001 file-001↔file-002; 4 files | one gap **per pairing**: card takings↔settlement (rel-001), POS SALES↔Sales Summary, Sales Payment Analysis↔Sales Summary |
| 3 | assign_task(gap-01, no rel ids) | ok, task-001 | assign_task per gap; rel-001 for the first, none for the proposals |
| 4 | assign_task(gap-01, rel-001) | "task-001 returned · 0 relationship(s)", 0 findings | should have been told: run 1 = 0 matched / 29+62 unmatched, start-batches DB error, 3 proposals refused, note-002 |
| 5 | get_relationship, query_matches, get_working_notes, get_open_questions → submit_to_critic | matches `[]`, working notes `[]` (wrong id passed: `case-001`) | with real recon feedback: `ask_user` / file a defect, or re-dispatch with a fixed task |
| 6–8 | **fresh context each round**: query_files, query_relationships, get_file_profile ×8 (file-003/004 fetched twice back-to-back), get_relationship, amend_gaps | same four files, same one relationship, profiles without headers | nothing new to read; the right move was ask_user or cancel_task + report |
| close-out | fresh context again: query_files, submit_to_critic ×3 | | answer with what failed and why |

**Runs B/C: "what can u do?"**

| should have | actually |
|---|---|
| case_overview → reply (1–2 calls), or ideally never enter the loop (P8) | 8 rounds, 55–93 calls, 7–12 critic submissions, repeated reads of every file/relationship/metadata tool |
| resolve gap-01 with `update_gap(resolved_by=[case])` then submit_to_critic | update_gap never called; the gap stays queued, so the gate never fires and the budget runs out |
| critic accepts a capability answer | critic rejected capability claims as "no evidence" / "speculative" (B: 7 critic runs, C: 4) |

---

## Problems, ranked

### P1. Resumed `drive()` starts with an empty context and no system prompt 🔴

`run.drive()` does `messages: list[dict] = []` and resumes at `rounds_completed + 1`.
`observe()` only returns the system prompt on `round_no == 1`, so a resumed round N sends a single
user message: no system prompt, no user question, no plan history, but still all 30 tools.
Evidence: run A calls 14/23/29 (rounds 6/7/8) and run C rounds 4–8 all have `nmsgs=1` with role
`user` only. Round 6 even appears twice in run C (orch_trace ids 36/37), which is a round re-entered.
Without the system prompt, the orch no longer knows it's meant to delegate, the phase order, or
the reasoning rule, and it re-discovers the case from scratch each round. That is the loop you're
seeing.

The close-out has the same problem: every critic rejection starts a fresh `close_out` whose first
message is the close-out prompt alone (B: 10 fresh close-out contexts).

What triggers the resume (a code reload under `--reload`, a crash in
`_run_dispatched_tasks`/gate/save, or the 401 on 23:21) isn't recorded anywhere. That's a gap in
`orch_trace` too.

### P2. The reasoning guard rejects reads, doubling every call 🔴

`loop.py`: `if calls and not turn.get("content")` → an error for every call, plus the `NUDGE` user
message. The prompt says the rule applies *"before you mutate anything"*, but the code applies it
to reads too. In run B that's 45 of 93 calls (48%). The model (gpt-4.1) leaves `content` null
alongside tool calls almost every time, so this fires on nearly every first attempt. It also
pushes long "Change: … Why this matters: …" essays into context, which is most of the
"looping reasoning dialogue" you're reading.

Same pattern in close-out (`think_and_draft`) and in agent-recon ("Say why before you act").

### P3. Recon's results never reach the orch 🔴

Two separate defects:

1. **The cursor swallows task output.** Order in `drive()`: `run_round` → `_run_dispatched_tasks`
   (recon runs synchronously; run 1 created 23:11:28, note-002 written, task returned 23:13:19)
   → `advance_cursor`. The cursor moves past everything the task just produced **before the orch
   has observed it**. Round 4 (23:13:25) reports `New findings (0)`. The docstring on
   `advance_cursor` ("called at the END of a round, after the model has seen them") doesn't hold
   once tasks run in between.
2. **The task-return block is empty of content.** `observe.render_observation` renders only
   `status == "returned"` tasks, so `failed` tasks (task-002) are invisible. It shows
   `len(t.relationship_ids)`, which is the *input* ids, and it shows no produced refs, no recon
   notes, no tool errors, and no run summary. `recon_agent_submitto_orch.produced` exists but
   isn't shown.

### P4. No way to close a gap that has nothing to cite 🟠

Gaps only resolve via `update_gap(resolved_by=[refs])`. For "what can u do?" there's no record
to cite, and the orch never tried `update_gap` in any run. The gate therefore keeps returning
`continue`/`converged` with `obj-01 (0/1 gaps resolved)`, and every capability question burns
the full 8 rounds. The critic then rejects capability claims for lacking evidence (B: "Two claims
cite a 'case' file whose actual contents are not shown"; C: "claim about abilities is not backed
by specific supporting evidence"), which makes the loop inescapable.

### P5. Tools with the same or overlapping output 🟠

- `get_client_metadata` returns **the same payload** as `get_case_metadata` (orch_trace
  61 vs 62), yet it was called 14× in B.
- `case_overview` / `query_files` / `query_relationships` / `get_case_metadata` overlap heavily,
  and the orch calls all four back-to-back to answer "what exists".
- `get_file_profile` for file-003/004 comes back without headers or money columns (orch: "do not
  display column details or money columns"), so the orch re-fetches it expecting more.
- 22 read tools vs 8 action tools. Several read tools the orch never needs to plan: `query_transactions`,
  `get_transaction`, `get_file_profile`, `query_matches`, `get_findings_log`,
  `get_round_history`, `get_chat_compaction`.

### P6. The system prompt invites self-solving 🟠

- "Reading costs nothing but tokens and changes nothing. **Read as much as you need.**"
- "Delegating vs doing … **Do it yourself** when it is reading existing records and drawing a
  conclusion from them."
- It promises an "Already fetched" list (see Q3) that never appears.
- It requires "State what changed and why before you mutate anything" but doesn't give a short
  format, so the model writes essays.
- There's no guidance for non-work questions (capabilities, greetings past the pleasantry filter,
  "what are the files") or for what to do when a task comes back failed or empty.
- The phase order says "Dispatch work. One task can cover several recons". In A that produced
  one giant "reconcile everything" gap with no relationship ids, which is exactly the task recon
  handled worst.

### P7. The catalogue contradicts "you do not read spreadsheets" 🟡

`get_file_profile` (headers, money columns, anomaly notes) and `query_transactions` (rows) give the
orch just enough file shape to *try* to plan relationships itself, as in A rounds 6–7 and B rounds
3/5 (`query_transactions` limit 30/65). That's recon's job (`get-fidelity-snapshot`,
`propose-relationship`). The orch should see "file X: profiled, sheets [...], covered by
relationship? y/n", not the profile itself.

### P8. No route for meta and capability questions 🟡

`intent.classify` only knows answer, new_query, pleasantry and ambiguous. "what can u do?" is a
`new_query`, so it gets objectives, gaps, the gate and the critic. It needs a direct-reply path,
like pleasantry.

### P9. Small prompt and label problems in observe/gate 🟡

- `remaining_require_user_action: gap-01 (no task resolved it)` for a gap nobody asked the user
  about. The label says the opposite of the problem.
- `open: obj-01 (0/0 gaps resolved)` has a ragged alignment gap in the rendered text.
- Close-out traces show `rounds_used: 2` / `round=2` after 8 rounds in C and `round=6` in B, so
  round numbers aren't trustworthy after a resume.
- Run A: the orch passed `get_working_notes(id="case-001")` and got `[]`. The id param accepts
  anything and gives no hint that a note id (`wn-…`) was expected.

---

## Seen in passing (not tools/prompt, but they break the runs above)

- **agent-recon `propose-relationship` schema is untyped**: `lhs/rhs: {type: array, items:
  {type: object}}` with no properties. The model wrote `file-id` (kebab, matching every other
  recon arg), `phase0.py` reads `file_id`, so all 6 proposals were refused as `file None`.
- **start-batches crashes**: `case_state_working_notes.session_id` is null on the working-note
  write (`null value in column "session_id"`). Retried twice by recon.
- **relationship-001 params point at the wrong lhs column**: `amount.file-001 = "Total (RM)"`, but
  the `CR.CARD COLLECTION` snapshot's column is `TOTAL`. Every lhs amount became `0.0`, which
  gave 0 matches and a "GENUINE_VARIANCE" verdict built on it. Also, the rhs `CBSB - CIH` dates are
  2026-01, while lhs is 2026-02.
- The **batch sub-agent** (8-tool context) answered all 12 batches in prose with no tool calls,
  which is correct for 0 candidates but costs a full call each.
- **Run B emitted 4 replies to one user message** (reply-011, 012, 014, 015; turn-003 handled
  23:15 → 01:08). A critic pass plus emit (reply-012) didn't end the thread.
- **intent-classifier: 647 calls on one turn (B)**, including a 401 "API key invalidated" retry
  storm of ~6/min from 23:21. Four stale open questions (q-02…q-06, from 2026-09-12) force an
  LLM classify on every message.

---

## Fix direction (to discuss, not yet done)

1. **P1**: persist or rebuild the message prefix on resume: always send the system prompt plus the
   round-1 task block, and re-inject a compact "what you already know" block from `orch_state` +
   `orch_state_accrued`. Close-out should continue the round's messages rather than start empty.
2. **P2**: apply the guard to action tools only. Better still, accept reasoning in a required
   `reason` argument on each action tool instead of free `content`.
3. **P3**: advance the cursor *before* `_run_dispatched_tasks`, or snapshot it before dispatch.
   Render a real task-return block: status (incl. failed), gate errors, produced refs, recon
   notes and tool errors from that task.
4. **P4/P8**: add a direct-answer route for capability/meta questions, and let a gap resolve with
   `resolved_by: [{ref_type: "case"}]` or an explicit "answered from knowledge" status that the
   critic accepts for non-numeric claims.
5. **P5/P7**: shrink the orch read set to planning-level tools: case_overview (with file ids, the
   relationship list and task/notes status folded in), get_relationship, get_open_questions,
   get_recon_notes/task result, get_prior_session_reports. Drop the row- and profile-level tools.
6. **P6**: rewrite "Delegating vs doing" so that anything about file contents is dispatched.
   Remove "read as much as you need", add "one gap per relationship/pairing", and add a
   failed/empty task playbook (report, ask, or re-dispatch with a changed instruction, never
   re-read).

## Reproduce

```bash
# rows used above (scratch helper loads .env and routes via the control plane)
python3 q.py organization-my-organization \
  "select session_id, thread, round, request, response from llm_calls
   where by_entity='orchestrator' and created_at > '2026-09-18' order by created_at"
```
