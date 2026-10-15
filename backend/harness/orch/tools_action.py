"""Action tools that let the assistant inspect and update reconciliation work.

These fetch nothing. They are **effects, not data access**, which is why the
read catalogue is larger than the set of things that can be written.

Two guards live here rather than in a prompt, because both are the shape of
the original bug:

* `synthesize_and_reply` is checked in code. It is rejected unless the gate has
  fired and the review step has passed. The rejection is returned **as a tool
  result**, not raised: the model needs to see the refusal and continue, and
  the schema list must never churn.
* `ask_user` saves a question and marks its gap as blocked. It does not pause
  marks the gap blocked, and the run continues to close-out. There is no pause
  primitive, no suspended process, no timeout to manage.
"""

from __future__ import annotations

import re

from .state import GAP_STATUSES, Gap, Objective, Task
from store.refs import REF_TYPES

# — the second arm of the one-question-per-card guard.
#
# Counting '?' alone is not enough, and the case that proves it is the example the
# design doc itself uses: "Is E22 a real check, and should the leg target D12/D20?"
# is two questions carrying ONE question mark. So a conjunction followed by the head
# of a second interrogative clause is the other signal.
#
# Asymmetric between `and` and `or`, deliberately. "and should", "and is", "and what"
# join two questions. But "or" usually joins ALTERNATIVES INSIDE one question — "is
# this a check or is it a bug?" is one question — so `or` only counts when it is
# followed by an interrogative word ("or what should we do?"), never a bare auxiliary.
_AUX = ("is", "are", "was", "were", "do", "does", "did", "can", "could", "should",
        "shall", "will", "would", "has", "have", "had", "if")
_WH = ("what", "which", "who", "whose", "when", "where", "why", "how", "whether")
_COMPOUND_RE = re.compile(
    r"\band\s+(?:" + "|".join(_AUX + _WH) + r")\b"
    r"|\bor\s+(?:" + "|".join(_WH) + r")\b",
    re.IGNORECASE,
)


def _compound_question(text: str) -> str | None:
    """Why this is more than one question, or None if it reads as one.

    Not a proof, and not meant to be: a compound phrased without either signal
    ("tell me whether E22 is a check and which cells the leg should target" — caught
    by `and which`, but its cousins are not) still gets through, which is why
    `ask_user`'s description carries the rule in words too. A guard that catches most
    of it in code beats one that catches all of it in prose, which is to say none.
    """
    if text.count("?") > 1:
        return f"it carries {text.count('?')} question marks"
    hit = _COMPOUND_RE.search(text)
    if hit:
        return f"{hit.group(0).strip()!r} starts a second question"
    return None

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
    """Validate and apply model-issued mutations to one orchestration run."""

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
        Deciding what a gap actually needs is the reconciliation agent's job — it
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
          "Put the assembled set of questions to the user. ONE QUESTION PER ENTRY — "
          "never two in one entry: 'is E22 a real check, and should the leg target "
          "D12/D20?' is TWO questions and must be two entries. A question carrying more "
          "than one '?' is refused. You AUTHOR these questions: when agent-recon raised "
          "them (a question_request working note) its words are input, not a draft to "
          "forward — split anything compound, and name the note(s) in `raised_by` so the "
          "answers travel back to the task that asked. Pass the WHOLE set in one call: "
          "the set is what the user's lightning round counts and what the hand-back "
          "waits on, and rows minted one per call are not a set. This does NOT pause the "
          "run — you continue to close-out and the questions are delivered with your "
          "reply. Ask only what genuinely blocks the work; something merely worth "
          "reporting is a flag, not a question. `plan_approval` and `match_review` are "
          "minted by agent-recon itself, not by you — pass one of those kinds only to "
          "RE-ask an existing one (e.g. after a round where nothing changed), never to "
          "create a new plan or review card yourself.",
          {"questions": {"type": "array", "minItems": 1, "items": {
              "type": "object",
              "properties": {
                  "question": {"type": "string",
                               "description": "EXACTLY ONE question. Two questions are "
                                              "two entries in this array"},
                  "kind": {"type": "string",
                           "enum": ["fact", "decision", "plan_approval", "match_review"]},
                  "gap_ids": {"type": "array", "items": {"type": "string"},
                              "description": "every gap this ONE question unblocks — "
                                             "several gaps may wait on one fact"}},
              "required": ["question", "kind", "gap_ids"]}},
           "raised_by": {"type": "array", "items": {
               "type": "object",
               "properties": {"ref_type": {"type": "string", "enum": list(REF_TYPES)},
                              "ref_id": {"type": "string"}},
               "required": ["ref_type", "ref_id"]},
               "description": "the question_request working note(s) this set answers. "
                              "Omit when you are asking on your own account"}},
          ["questions"])
    def ask_user(self, questions: list[dict], raised_by: list[dict] | None = None) -> dict:
        """Save the complete set of questions in one call.

        The signature was `(gap_id, text, kind)` — one question, one gap. Both
        halves were wrong. One gap per question made *"these three gaps all wait
        on one fact"* inexpressible; one question per call left the rows of a set
        only incidentally related, so nothing could count them, which is what
        both the lightning round's depth and the hand-back barrier need.
        """
        if not questions:
            raise ToolError("ask_user needs at least one question")
        raised = list(raised_by or [])

        # Validate the whole set before writing any of it. Saving only part
        # would leave the user answering questions from an incomplete set.
        for i, q in enumerate(questions):
            text = (q.get("question") or "").strip()
            kind = q.get("kind")
            if not text:
                raise ToolError(f"questions[{i}] has no question text")
            if kind not in ("fact", "decision", "plan_approval", "match_review"):
                raise ToolError(f"questions[{i}].kind must be fact, decision, "
                                f"plan_approval or match_review")
            if kind == "plan_approval":
                raise ToolError(
                    "plan_approval questions are created by propose-plan with a persisted "
                    "proposal; use kind=decision for a standalone user choice"
                )
            #, enforced here rather than asked for in the prompt.
            why = _compound_question(text)
            if why is not None:
                raise ToolError(
                    f"questions[{i}] holds more than one question — {why}: {text!r}. "
                    f"One question per entry: split it into separate entries in this "
                    f"same call, or rephrase it as a single question"
                )
            if not q.get("gap_ids"):
                raise ToolError(f"questions[{i}] names no gap_ids; a question that "
                                f"blocks nothing is a flag, not a question")
            for gid in q["gap_ids"]:
                # KeyError on an unknown gap, which `dispatch` returns as a tool
                # result. Raised here, in the pre-pass, so an unknown gap in the
                # third question cannot leave the first two already written.
                self.state.gap(gid)

        existing = list(self.store.list_ids("questions", case_id=self.state.case_id))
        existing_records = [
            self.store.read("questions", case_id=self.state.case_id, id=qid)
            for qid in existing
        ]
        minted: list[str] = []
        for q in questions:
            requested_gaps = set(q["gap_ids"])
            # Match-review questions represent one decision on one blocked
            # gap. Repeated close-out rounds may phrase that decision
            # differently; do not mint another open card for the same gap.
            if q["kind"] == "match_review":
                open_match_reviews = [
                    row for row in existing_records
                    if row.get("kind") == "match_review"
                    and row.get("status") == "open"
                ]
                duplicate = next(
                    (
                        row for row in open_match_reviews
                        if requested_gaps.intersection(
                            block.get("ref_id")
                            for block in (row.get("blocks") or [])
                            if block.get("ref_type") == "gap"
                        )
                    ),
                    None,
                )
                # Agent-recon owns relationship-scoped review cards, while
                # the orchestrator may receive a later "question_request"
                # for the same single review. When there is exactly one open
                # card on the case, it is the only safe target to re-present.
                if duplicate is None and len(open_match_reviews) == 1:
                    duplicate = open_match_reviews[0]
                if duplicate is not None:
                    qid = duplicate["id"]
                    for gid in q["gap_ids"]:
                        gap = self.state.gap(gid)
                        gap.status = "blocked_on_user"
                        gap.blocked_on = {"ref_type": "question", "ref_id": qid}
                    minted.append(qid)
                    continue
            # A long-running round can ask the same fact/decision again after
            # it has already been placed in the user's queue. Reusing the
            # open card is safer than minting q-03, q-04, ... for identical
            # wording: the answer must have one durable target, and the UI
            # must not make the accountant answer the same question twice.
            if q["kind"] in {"fact", "decision"}:
                question_key = " ".join(text.lower().split()).rstrip("?!.")
                duplicate = next(
                    (
                        row for row in existing_records
                        if row.get("kind") == q["kind"]
                        and row.get("status") == "open"
                        and " ".join(str(row.get("question") or "").lower().split())
                            .rstrip("?!.") == question_key
                        and requested_gaps.intersection(
                            block.get("ref_id")
                            for block in (row.get("blocks") or [])
                            if block.get("ref_type") == "gap"
                        )
                    ),
                    None,
                )
                if duplicate is not None:
                    qid = duplicate["id"]
                    for gid in q["gap_ids"]:
                        gap = self.state.gap(gid)
                        gap.status = "blocked_on_user"
                        gap.blocked_on = {"ref_type": "question", "ref_id": qid}
                    minted.append(qid)
                    continue
            qid = f"q-{len(existing) + 1:02d}"
            while qid in existing:
                qid = f"q-{int(qid.split('-')[1]) + 1:02d}"
            existing.append(qid)
            record = {
                # `question`, not `text` — that is the COLUMN name (`questions.question`).
                # PgStore rejects unknown keys, so the old spelling made `ask_user` raise
                # StoreError and take the whole round down with it. Nothing reads a
                # question's body under either name (`answer.text` is a different, nested
                # field), so this is purely the write side.
                "id": qid, "question": q["question"].strip(), "status": "open",
                "kind": q["kind"],
                # NULL, not `{}`. `questions_answer_status` is
                # `(status = 'answered') = (answer is not null)`, so an open question that
                # carried an empty object would claim to be answered by an answer with no
                # text in it. The column is nullable exactly so "not answered" has a
                # representation.
                "session_id": self.session, "asked_at": None, "answer": None,
                "blocks": [{"ref_type": "gap", "ref_id": gid} for gid in q["gap_ids"]],
                # This list links the questions to the notes that raised them.
                # Use NULL when the orchestrator created the questions itself;
                # an empty list would incorrectly claim there were source notes.
                "raised_by": raised or None,
            }
            self.store.write("questions", record,
                             case_id=self.state.case_id, by_entity="orchestrator", id=qid)
            existing_records.append({**record, "id": qid})
            for gid in q["gap_ids"]:
                g = self.state.gap(gid)
                g.status = "blocked_on_user"
                g.blocked_on = {"ref_type": "question", "ref_id": qid}
            minted.append(qid)

        return {"ok": True, "questions": minted,
                "note": "the run continues; you are not paused. The user answers these "
                        "one at a time, and the set is handed back whole once every one "
                        "of them is closed"}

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
