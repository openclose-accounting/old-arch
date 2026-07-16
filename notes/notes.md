suba id: A-0 (1, 2, 3, ascending per client, all runs are stored)

- client bakcground
- transaction ranges assigned to it (range or list, list is minimum 1)
- assignment type ranges (header type which containes list under it, eg: revenue, expenses, etc)
- orchestrator instructions
- relevant client notes [list of client notes. client notes is a json struct with, it will have client-note id, the info, etc]
- user notes -

how will suba-a know the output types?  (expenses.goodwill, expenses.depreciation, etc)

with operator to log into actual board. 

Sub-A harness: 

---

Identity & lifecycle

agent_id: A-{n}, ascending per client, never reused.
Every run (packet + full tool-call log + completion report) is persisted permanently — no overwrites. This is what makes edit_log entries traceable to {by: "agent:A-3", at: ...} instead of just "agent".
Input contract (dispatch packet) — full picture, including the new field that answers "how does it know the output types":

{
  "sub_agent_id": "A-3",
  "client_background": {
    "client_id": "mike-a",
    "entity_type": "individual",
    "tax_year": 2024,
    "state": "ID"
    "country": "United States"
  },
  "input_range": {
  "shape": {
    "RENTAL_PROPERTY_EXPENSES": [
      "Internet_and_TV", "Insurance", "Repairs_tools_parts", "Idaho_Power"
    ]
  },
  "transactions": [
    { "id": "e5f6g7h8", "path": "RENTAL_PROPERTY_EXPENSES.Internet_and_TV" },
    { "id": "i9j0k1l2", "path": "RENTAL_PROPERTY_EXPENSES.Insurance" }
  ]
},
  "output_range": {
    "expenses": {
      "depreciation": "schedule_e.expenses.depreciation",
      "repairs": "schedule_e.expenses.repairs",
      "utilities": "schedule_e.expenses.utilities"
    },
    "non_deductible": {
      "personal_use_portion": "non_deductible.personal"
    }
  },
  "orchestrator_instructions": ["..."],
  "client_notes": [
    { "note_id": "n-042", "applies_to": "e5f6g7h8", "info": "80% business use confirmed.", "source": "intake", "created_at": "2024-11-02" }
  ],
  "user_notes": ["Flag anything under 85% confidence this season."]
}

output range given by orchestrator is sourced from a preset list, the orchestrator picks which are relevant and list them to sub-agents to assign. 

Harness responsibilities:

Assemble — build the session (system prompt + scope + taxonomy slice + notes) from the packet above. Nothing enters the agent's context that isn't explicitly here.
Register scoped tools, validate every call:
assign(transaction_id, position, confidence, flag, note) / assign_group(group_path, position, confidence, exclude=[]) — reject if transaction_id isn't in this dispatch's scope, position isn't a leaf in assignment_type_ranges, or confidence is out of range.
lookup_tax_rule(...) — capped at one call per transaction_id, enforced by the harness, not the prompt.
A validated write is immediately pushed to the Operator's queue — streamed as it happens, not batched at session end. If the session crashes mid-way, whatever already validated isn't lost.
Two distinct "can't resolve" outcomes — worth keeping separate rather than collapsing into one flagged bucket:
flag — genuine ambiguity within the given menu (e.g. personal/business split unknown). Goes to human review, per the existing spec.
escalation — "nothing in assignment_type_ranges fits this at all," which signals the header-level filter was wrong, not that the taxonomy needs a new leaf. Routes back to the orchestrator to re-check with a broader taxonomy slice, not straight to human review.
Completion check against its own call log, not the agent's self-report. Before letting the session close, the harness checks: does every transaction_id in scope have a validated terminal call (assign/flag/escalation)? If not, it re-prompts with exactly the missing ids — doesn't trust "I'm done."
Step/turn cap — backstop against a runaway session; on hit, force-flag whatever's left unresolved rather than letting it spin.
Derive the completion report mechanically from the validated call log:
{
  "agent_id": "A-3",
  "status": "complete",
  "assigned": 20,
  "flagged": ["e5f6g7h8"],
  "escalations": [],
  "positions_used": ["schedule_e.expenses.repairs", "schedule_e.expenses.utilities"],
  "unresolved": []
}
Operator (unchanged from before, restated for completeness): a single deterministic queue consumer, not an agent. Drains writes from every concurrently-running sub-agent, commits into the real board/position_map serially, tags each edit_log entry with the originating agent_id, and on a rare clash (id already resolved by someone else) holds it for the Layer 2 conflict check instead of overwriting or crashing.

---

## Sub-A harness v2 (supersedes assign/assign_group/lookup_tax_rule above)

Architecture / roles:
- Orchestrator (dumb dispatcher) — still assigns each sub-agent a scope/range it's responsible for writing, but now hands over the entire shape (whole sheet) as context every time, not a pre-filtered subtree. No relevance judgment on the orchestrator's side.
- Harness — owns Assemble: measures the size of the full shape and branches.
  - Small shape → dump the whole shape into the agent's context, one pass, full output in one go.
  - Large shape → two-phase: agent first does a high-level pass over top-level sections to decide what's relevant to its assigned scope, then gets fed just those sections for the real decisions.
  Also validates the agent's output against scope, enforces step/turn cap, runs the completion check, persists every run.
- Agent (A-n) — does 100% of the thinking. No structured tool calls with side effects anymore — outputs a single flat JSON map.
- Operator (term unchanged) — the only thing that touches position_map.json/board.json. Matches the agent's output keys against source_infile_path (tab/file/client already known from dispatch context, not re-stated by the agent), resolves to transaction_id, writes board_position, moves board columns, appends edit_log, stamps timestamps. Also owns clash-holding for concurrent-agent conflicts ("merge conflict" is the Operator's job, not the sub-agent's).

Interface:
- Agent output: { "<source_infile_path>": "<full position path>" } — e.g. {"RENTAL_PROPERTY_EXPENSES.Net_goodwill": "schedule_e.expenses.goodwill"}.
- Input key = source_infile_path only, no tab prefix (Operator already knows tab/file/client from dispatch context).
- Output value = full dot-path from the Position Registry.
- assign / assign_group tool split — dropped entirely. Batching is implicit: multiple keys sharing one value in the same JSON blob is the group decision. No exclude param needed.

Scope:
- lookup_tax_rule — deferred entirely, not in v1. Added later as a separate factor (when to use it: treatment ambiguity vs. factual ambiguity — citation would change the answer vs. only a client fact would).
- Confidence/review — kept basic for v1: agent self-reports confidence, harness does whatever mechanical accept/reject is possible. No rubric-based derivation for now (considered, parked for later).

Standing from v1, unchanged:
- Two distinct "can't resolve" outcomes: flag (ambiguous, human review) vs. escalation (nothing in scope fits, back to orchestrator for a broader slice).
- Step/turn cap as backstop, force-flags whatever's unresolved on hit.
- Every run persisted permanently; completion checked against actual output coverage, not agent self-report.
- Cross-agent memory mid-run — out of scope for v1.

Open questions — not yet resolved:
1. Where does confidence actually live in the output? The flat map example only carries a position, no confidence field. Needs a shape decision (e.g. value becomes {position, confidence} instead of a bare string).
2. How do flag and escalation show up in this format? A bare path:position map has no obvious way to express "can't resolve this" — needs a convention (special value, separate list, null position + reason?).
3. Streaming vs. single blob — v1 streamed validated writes to the Operator as they happened so a crash mid-session loses nothing. Unclear if the new flat-map output is still incremental (partial map per turn) or one full blob at session end.
4. Escalation retry bound — if a broader taxonomy slice still doesn't fit, what's the terminal state? Never answered.
