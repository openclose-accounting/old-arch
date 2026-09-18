"""activity.py — the live activity feed.

`state.py` says what the plan IS, folded once a round COMMITS. This says what
the orchestrator is DOING, right now, at the granularity of one tool call —
written by `loop.py` as each call happens, inside the THINK/COMMIT loop, so a
client watching mid-round sees "retrieving recon-04" rather than nothing until
the round finishes.

ONE DOCUMENT PER THREAD, not one row per entry. `ActivityFeed` holds the
running list in memory for the life of one `drive()` call — loaded once, from
whatever a resumed thread already has — and overwrites the WHOLE array in
Postgres on every entry. There is no accrued log to fold here (unlike
`orch_state`/`orch_state_accrued`'s A1/A2 split): the in-memory list already
IS the fold, so a full-document write each time is simpler than an append-only
table and its own read path, and cheap — this is a few hundred short JSON
objects at the very most, not thousands of rows.

`describe()` classifies by TOOL CLASS, the same test `loop.py` already makes
(`is_read_tool`) for the THINK/COMMIT boundary itself — a call is `retrieve`
because of what kind of tool it is, never because of a label something set.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .tools_read import is_read_tool

# One phrase per read tool. Not exhaustive by necessity — `_describe_read`'s
# fallback humanises the tool name for anything not listed here — but every
# read tool with an identifying argument worth surfacing gets a real one.
_READ_DESC = {
    "get_recon": lambda a: f"recon {a.get('id', '?')}",
    "query_recons": lambda a: (
        f"reconciliations ({a['recon_type']})" if a.get("recon_type") else "reconciliations"
    ),
    "get_transaction": lambda a: f"transaction {a.get('id', '?')}",
    "get_transaction_group": lambda a: f"transaction group {a.get('id', '?')}",
    "query_transactions": lambda a: (
        f"transactions for {a['period']}" if a.get("period") else "transactions"
    ),
    "query_transaction_groups": lambda a: "transaction groups",
    "get_file_profile": lambda a: a.get("file_id") or "a file",
    "query_files": lambda a: "the file list",
    "get_append_notes": lambda a: "notes",
    "get_case_metadata": lambda a: "case metadata",
    "get_client_metadata": lambda a: "client metadata",
    "get_recon_plan": lambda a: f"recon plan {a['id']}" if a.get("id") else "the recon plan",
    "get_working_notes": lambda a: "working notes",
    "get_orch_working_notes": lambda a: "its own working notes",
    "get_open_questions": lambda a: "open questions",
    "get_question": lambda a: f"question {a.get('id', '?')}",
    "get_chat_compaction": lambda a: "the chat summary",
    "get_findings_log": lambda a: "the findings log",
    "get_defects": lambda a: "known defects",
    "get_prior_session_reports": lambda a: "prior session reports",
    "get_orch_plan": lambda a: a.get("gap_id") or "the plan",
    "get_round_history": lambda a: "round history",
}

# tool name -> category, for every action tool `tools_action.py` defines.
_ACTION_CATEGORY = {
    "set_objectives": "plan",
    "amend_gaps": "plan",
    "update_gap": "plan",
    "assign_task": "dispatch",
    "cancel_task": "dispatch",
    "ask_user": "ask",
    "submit_to_critic": "reply",
    "synthesize_and_reply": "reply",
}


def _describe_read(name: str, args: dict) -> str:
    fn = _READ_DESC.get(name)
    if fn:
        try:
            return fn(args)
        except Exception:
            pass  # a malformed call shape falls through to the generic label
    return name.replace("query_", "").replace("get_", "").replace("_", " ")


def _describe_action(name: str, args: dict) -> str:
    if name == "amend_gaps":
        parts = []
        if args.get("add"):
            parts.append(f"{len(args['add'])} new")
        if args.get("edit"):
            parts.append(f"{len(args['edit'])} edited")
        if args.get("remove"):
            parts.append(f"{len(args['remove'])} removed")
        if args.get("merge"):
            parts.append("a merge")
        return "the plan (" + ", ".join(parts) + ")" if parts else "the plan"
    if name == "update_gap":
        gap = args.get("gap_id") or "a gap"
        return f"{gap} → {args['status']}" if args.get("status") else gap
    if name == "assign_task":
        return f"a task against {args.get('gap_id') or 'a gap'}"
    if name == "cancel_task":
        return args.get("task_id") or "a task"
    if name == "ask_user":
        # One call now mints the whole assembled set (R-128), so the label names
        # the first question and how many followed it rather than one `text`.
        qs = args.get("questions") or []
        first = (qs[0].get("question") if qs and isinstance(qs[0], dict) else "") or ""
        first = first.strip()[:140]
        if len(qs) > 1:
            return f"{first} (+{len(qs) - 1} more)" if first else f"{len(qs)} questions"
        return first or "a question"
    if name == "submit_to_critic":
        return "a draft reply, for review"
    if name == "synthesize_and_reply":
        return "the final reply"
    if name == "set_objectives":
        return f"{len(args.get('objectives') or [])} objective(s)"
    return name.replace("_", " ")


def describe(name: str, args: dict) -> tuple[str, str]:
    """(category, description) for one tool call."""
    if is_read_tool(name):
        return "retrieve", _describe_read(name, args)
    return _ACTION_CATEGORY.get(name, "dispatch"), _describe_action(name, args)


@dataclass
class ActivityFeed:
    """The in-memory accumulator for one thread's activity document.

    `load()` once per `drive()` call, before the round loop starts — a
    resumed thread picks its feed up where the last attempt left off, rather
    than starting a second document for the same thread. Every `log_*` call
    appends in memory and writes the WHOLE list back; there is no partial
    update, so a crash mid-round leaves the document exactly as of the last
    entry that landed, never a torn write.
    """

    store: object
    case_id: str
    session: str
    thread: str
    entries: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, store, case_id: str, session: str, thread: str) -> "ActivityFeed":
        entries: list[dict] = []
        if store.exists("orch_activity", case_id=case_id, session=session, thread=thread):
            doc = store.read("orch_activity", case_id=case_id, session=session, thread=thread)
            entries = list(doc.get("feed", []))
        return cls(store, case_id, session, thread, entries)

    def _save(self) -> None:
        self.store.write("orch_activity", {"feed": self.entries}, case_id=self.case_id,
                         by_entity="system", session=self.session, thread=self.thread)

    def log_tool_call(self, *, round_no: int, name: str, args: dict) -> None:
        category, description = describe(name, args)
        self.entries.append({"round": round_no, "category": category, "tool": name,
                             "description": description})
        self._save()

    def log_think(self, *, round_no: int, content: str) -> None:
        """Reasoning text with no tool call attached — rendered plain, no bold
        label (`describe()` never returns `think`, this is the only writer)."""
        text = (content or "").strip()
        if not text:
            return
        self.entries.append({"round": round_no, "category": "think", "tool": None,
                             "description": text})
        self._save()
