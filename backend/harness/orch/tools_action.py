"""tools_action.py — the 8 action tools from `tools.md § 4`.

These fetch nothing. They are **effects, not data access**, which is why the
read catalogue is larger than the set of things that can be written.

Two guards live here rather than in a prompt, because both are the shape of
the original bug:

* `synthesize_and_reply` is **code-gated** — rejected unless the gate has fired
  *and* the critic has passed (R-14). The rejection is returned **as a tool
  result**, not raised: the model needs to see the refusal and continue, and
  the schema list must never churn.
* `ask_user` is a **state-setter, not a pause** (R-17). It writes a question,
  marks the gap blocked, and the run continues to close-out. There is no pause
  primitive, no suspended process, no timeout to manage.
"""

from __future__ import annotations

from .state import GAP_STATUSES, Gap, Objective, Task
from store.refs import REF_TYPES

_REGISTRY: dict[str, dict] = {}


def tool(name: str, description: str, params: dict, required: list[str] | None = None):
    def _wrap(fn):
        _REGISTRY[name] = {
            "fn_name": fn.__name__,
            "schema": {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": {"type": "object", "properties": params,
                                   "required": required or []},
                },
            },
        }
        return fn
    return _wrap


class ToolError(Exception):
    """A malformed call. Returned to the model as a tool result, never coerced
    into something plausible."""


class ActionTools:
    def __init__(self, store, state, *, session: str, on_dispatch=None):
        self.store = store
        self.state = state
        self.session = session
        self.on_dispatch = on_dispatch
        self.critic_passed = False
        self.gate_fired = False
        self.replied = False
        self.dispatched_this_round: list[str] = []

    # ------------------------------------------------------------ objectives

    @tool("set_objectives",
          "Decompose the user's query into objectives. Call this once, in round 1, "
          "before planning any gaps. An objective is what the user wants to be true; "
          "a gap is a piece of work that makes it true.",
          {"objectives": {"type": "array", "items": {
              "type": "object",
              "properties": {"text": {"type": "string"}},
              "required": ["text"]}}},
          ["objectives"])
    def set_objectives(self, objectives: list[dict]) -> dict:
        if not objectives:
            raise ToolError("set_objectives needs at least one objective")
        self.state.objectives = [
            Objective(f"obj-{i:02d}", o["text"]) for i, o in enumerate(objectives, start=1)
        ]
        return {"ok": True, "objectives": [o.id for o in self.state.objectives]}

    # ------------------------------------------------------------------ gaps

    @tool("amend_gaps",
          "Add, edit, remove or merge gaps in your plan. Merge when you discover two "
          "gaps are one piece of work — the merged-away gap becomes abandoned, not "
          "deleted, so the record of the re-plan survives.",
          {"add": {"type": "array", "items": {
              "type": "object",
              "properties": {"objective_id": {"type": "string"},
                             "description": {"type": "string"},
                             "resolution_plan": {"type": "string"},
                             "depends_on": {"type": "array", "items": {"type": "string"}}},
              "required": ["objective_id", "description"]}},
           "edit": {"type": "array", "items": {
               "type": "object",
               "properties": {"gap_id": {"type": "string"},
                              "description": {"type": "string"},
                              "resolution_plan": {"type": "string"}},
               "required": ["gap_id"]}},
           "remove": {"type": "array", "items": {"type": "string"}},
           "merge": {"type": "array", "items": {
               "type": "object",
               "properties": {"into": {"type": "string"},
                              "from": {"type": "array", "items": {"type": "string"}}},
               "required": ["into", "from"]}}})
    def amend_gaps(self, add=None, edit=None, remove=None, merge=None) -> dict:
        out = {"added": [], "edited": [], "removed": [], "merged": []}
        for spec in add or []:
            gid = self.state.next_gap_id()
            self.state.orch_plan.append(Gap(
                gid, spec["objective_id"], spec["description"],
                depends_on=spec.get("depends_on", []),
                resolution_plan=spec.get("resolution_plan", ""),
            ))
            out["added"].append(gid)
        for spec in edit or []:
            g = self.state.gap(spec["gap_id"])
            if "description" in spec:
                g.description = spec["description"]
            if "resolution_plan" in spec:
                g.resolution_plan = spec["resolution_plan"]
            out["edited"].append(g.id)
        for gid in remove or []:
            self.state.gap(gid).status = "abandoned"
            out["removed"].append(gid)
        for spec in merge or []:
            target = self.state.gap(spec["into"])
            for gid in spec["from"]:
                g = self.state.gap(gid)
                # abandoned, not deleted: a re-plan that discovers two gaps are
                # one needs to say so, and the record of it must survive.
                g.status = "abandoned"
                if g.description and g.description not in target.description:
                    target.description = f"{target.description}; {g.description}"
                out["merged"].append(gid)
        return out

    @tool("update_gap",
          "Set a gap's status, or attach the evidence that resolves it. Every resolved "
          "gap needs at least one reference in resolved_by, and every reference must "
          "point at a record that exists — the gate checks both.",
          {"gap_id": {"type": "string"},
           "status": {"type": "string", "enum": list(GAP_STATUSES)},
           "resolved_by": {"type": "array", "items": {
               "type": "object",
               "properties": {"ref_type": {"type": "string", "enum": list(REF_TYPES)},
                              "ref_id": {"type": "string"}},
               "required": ["ref_type", "ref_id"]}}},
          ["gap_id"])
    def update_gap(self, gap_id: str, status: str | None = None,
                   resolved_by: list[dict] | None = None) -> dict:
        g = self.state.gap(gap_id)
        if status is not None:
            if status not in GAP_STATUSES:
                raise ToolError(f"bad gap status {status!r}; one of {GAP_STATUSES}")
            if status == "blocked_on_user":
                raise ToolError("use ask_user to block a gap — it writes the question too")
            g.status = status
        if resolved_by is not None:
            g.resolved_by = resolved_by
        if g.status == "resolved" and not g.resolved_by:
            raise ToolError(f"{gap_id} cannot be resolved with no evidence")
        return {"ok": True, "gap": gap_id, "status": g.status}

    # ----------------------------------------------------------------- tasks

    @tool("assign_task",
          "Dispatch agent-recon for a scoped piece of work. Pass relationship IDS, "
          "never a copy of a relationship's definition — agent-recon fetches what is "
          "current, so a re-dispatch never works from a stale copy. `relationship_ids` "
          "is OPTIONAL: omit it (or pass an empty list) when you know of no approved "
          "relationship that serves this gap. That is the NORMAL case on a case "
          "nothing has planned yet, it is not an error, and you do not need to create "
          "anything first — agent-recon works out what the gap needs and proposes the "
          "relationship itself.",
          {"gap_id": {"type": "string"},
           "relationship_ids": {"type": "array", "items": {"type": "string"},
                                "description": "OPTIONAL. The relationships you "
                                               "already know serve this gap. Omit "
                                               "when you know of none — that is the "
                                               "expected state before anything is "
                                               "planned"},
           "dispatch": {"type": "string",
                        "description": "your reasoning for this task — new guidance, "
                                       "not a copy of anything you read"}},
          ["gap_id", "dispatch"])
    def assign_task(self, gap_id: str, relationship_ids: list[str] | None = None,
                    dispatch: str = "") -> dict:
        """`relationship_ids` may be EMPTY, and that is a meaningful message rather than
        a missing argument — OMITTED counts as empty, which is the whole point.

        It was `required` in the schema and positional here, and that is what broke
        the one case the tool was written for. On a case nothing has planned yet the
        model has no ids to send, so it sent none — models drop an empty array rather
        than transmit it — and got back
        `TypeError: assign_task() missing 1 required positional argument:
        'relationship_ids'`. `dispatch()` returns that as a tool RESULT, so the model
        read it, concluded it had to create a relationship before it was allowed to
        delegate, and went off to plan one itself. The guard the docstring below says
        was removed had simply moved into the signature.

        Requiring an argument whose documented value in this situation is `[]` cannot
        be satisfied by a model that has nothing to put in it. The default makes
        "omitted" and "empty" the same fact, which is what they always were.

        This tool is ROUTING: the ids are the relationships the orch already knows
        serve this gap. On a case nothing has planned yet there are none, and the
        honest dispatch is "here is the gap, I know of nothing that serves it".
        Deciding what a gap actually needs is agent-recon's job (`reAct.md` §14) — it
        proposes a relationship itself from what it can see in OBSERVE. A guard here
        rejecting the empty list forced the orch to reason about coverage before it
        was allowed to delegate, which is the one thing this layer is not supposed
        to do.
        """
        # Normalised ONCE, here, so the task, the state and the tool result the model
        # reads back all say the same thing about an omitted argument.
        relationship_ids = list(relationship_ids or [])
        g = self.state.gap(gap_id)
        tid = self.state.next_task_id()
        task = Task(
            tid, gap_id, self.state.budget.get("rounds_used", 0) + 1,
            relationship_ids=[{"ref_type": "file-relationship", "ref_id": r}
                              for r in relationship_ids],
            dispatch=dispatch, status="queued",
        )
        self.state.tasks.append(task)
        g.status = "assigned"
        self.state.budget["dispatches_used"] = self.state.budget.get("dispatches_used", 0) + 1
        self.dispatched_this_round.append(tid)
        if self.on_dispatch is not None:
            self.on_dispatch(task)
        return {"ok": True, "task": tid, "relationships": relationship_ids}

    @tool("cancel_task",
          "Supersede a queued or dispatched task after a re-plan.",
          {"task_id": {"type": "string"}, "reason": {"type": "string"}},
          ["task_id", "reason"])
    def cancel_task(self, task_id: str, reason: str) -> dict:
        t = self.state.task(task_id)
        if t.status == "returned":
            raise ToolError(f"{task_id} has already returned; nothing to cancel")
        t.status = "failed"
        t.gate_errors.append(f"cancelled: {reason}")
        return {"ok": True, "task": task_id}

    # ------------------------------------------------------------ user + end

    @tool("ask_user",
          "Queue a question for the user and mark the gap as blocked on it. This does "
          "NOT pause the run — you continue to close-out and the question is delivered "
          "with your reply. Ask only what genuinely blocks the work; something merely "
          "worth reporting is a flag, not a question. `plan_approval` and `match_review` "
          "are minted by agent-recon itself, not by you — pass one of those kinds only "
          "to RE-ask an existing one (e.g. after a round where nothing changed), never "
          "to create a new plan or review card yourself.",
          {"gap_id": {"type": "string"},
           "text": {"type": "string"},
           "kind": {"type": "string",
                    "enum": ["fact", "decision", "plan_approval", "match_review"]}},
          ["gap_id", "text", "kind"])
    def ask_user(self, gap_id: str, text: str, kind: str) -> dict:
        if kind not in ("fact", "decision", "plan_approval", "match_review"):
            raise ToolError("kind must be fact, decision, plan_approval or match_review")
        g = self.state.gap(gap_id)
        existing = self.store.list_ids("questions", case_id=self.state.case_id)
        qid = f"q-{len(existing) + 1:02d}"
        while qid in existing:
            qid = f"q-{int(qid.split('-')[1]) + 1:02d}"
        self.store.write("questions", {
            # `question`, not `text` — that is the COLUMN name (`questions.question`).
            # PgStore rejects unknown keys, so the old spelling made `ask_user` raise
            # StoreError and take the whole round down with it. Nothing reads a
            # question's body under either name (`answer.text` is a different, nested
            # field), so this is purely the write side.
            "id": qid, "question": text, "status": "open", "kind": kind,
            # NULL, not `{}`. `questions_answer_status` is
            # `(status = 'answered') = (answer is not null)`, so an open question that
            # carried an empty object would claim to be answered by an answer with no
            # text in it. The column is nullable exactly so "not answered" has a
            # representation.
            "session_id": self.session, "asked_at": None, "answer": None,
            "blocks": [{"ref_type": "gap", "ref_id": gap_id}],
        }, case_id=self.state.case_id, by_entity="orchestrator", id=qid)
        g.status = "blocked_on_user"
        g.blocked_on = {"ref_type": "question", "ref_id": qid}
        return {"ok": True, "question": qid, "note": "the run continues; you are not paused"}

    @tool("submit_to_critic",
          "Submit your drafted reply for the verify pass. Call this only in close-out, "
          "after the gate has fired.",
          {"draft_reply": {"type": "string"},
           "claims": {"type": "array", "items": {
               "type": "object",
               "properties": {
                   "text": {"type": "string"},
                   "evidence": {"type": "array", "items": {
                       "type": "object",
                       "properties": {"ref_type": {"type": "string", "enum": list(REF_TYPES)},
                                      "ref_id": {"type": "string"}},
                       "required": ["ref_type", "ref_id"]}}},
               "required": ["text", "evidence"]}}},
          ["draft_reply", "claims"])
    def submit_to_critic(self, draft_reply: str, claims: list[dict]) -> dict:
        # Every claim carries evidence, and the SCHEMA makes it required — the
        # critic is the second line of defence here, not the first.
        for i, c in enumerate(claims):
            if not c.get("evidence"):
                raise ToolError(
                    f"claim {i} has no evidence; every claim must cite a record"
                )
        self.state.synthesis = {"draft_reply": draft_reply, "claims": claims}
        return {"ok": True, "claims": len(claims)}

    @tool("synthesize_and_reply",
          "Emit the final answer. Terminal. You cannot call this until the gate has "
          "fired and the critic has passed — if you try, you will get an error back and "
          "should keep working instead.",
          {"reply": {"type": "string"}},
          ["reply"])
    def synthesize_and_reply(self, reply: str) -> dict:
        # The guard is at the DISPATCHER (see dispatch below), not here, so the
        # refusal comes back as a tool result and the schema list never churns.
        self.state.synthesis = dict(self.state.synthesis or {})
        self.state.synthesis["draft_reply"] = reply
        self.replied = True
        return {"ok": True}

    # -------------------------------------------------------------- dispatch

    def dispatch(self, name: str, args: dict) -> dict:
        """Returns a tool RESULT dict in every case, including refusal.

        Malformed output is rejected and retried at the tool layer, never
        silently coerced — a coerced argument produces a record that looks
        decided and is not.
        """
        entry = _REGISTRY.get(name)
        if entry is None:
            return {"error": f"unknown tool {name!r}"}

        if name == "synthesize_and_reply" and not (self.gate_fired and self.critic_passed):
            missing = []
            if not self.gate_fired:
                missing.append("the gate has not fired")
            if not self.critic_passed:
                missing.append("the critic has not passed")
            return {"error": "synthesize_and_reply is not available yet: "
                             + " and ".join(missing)
                             + ". Keep working — close the remaining gaps first."}

        try:
            return getattr(self, entry["fn_name"])(**args)
        except ToolError as e:
            return {"error": str(e)}
        except (KeyError, TypeError, ValueError) as e:
            return {"error": f"{type(e).__name__}: {e}"}


ACTION_TOOL_NAMES: tuple[str, ...] = tuple(_REGISTRY)


def action_tool_schemas() -> list[dict]:
    return [e["schema"] for e in _REGISTRY.values()]


def is_action_tool(name: str) -> bool:
    return name in _REGISTRY
