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
