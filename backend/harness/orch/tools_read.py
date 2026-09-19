"""tools_read.py — `case_overview()`, the database read tools, and the orch's
own state reads. `tools.md §§ 1–3` is the catalogue: exactly those names, no
more and no fewer.

Two rules that shape the whole file:

**The tool array is static across every phase.** It is the first prompt-cache
block, so swapping it per phase invalidates the entire prefix including the
system prompt at every transition. Phase order is enforced at the dispatcher
(⑤), never by changing the array.

**Descriptions carry static routing guidance only** — never counts, never live
data (M-12). A count in a description invalidates the whole prefix on every
case edit, which is the worst possible placement for the most volatile data.
That is what `case_overview()` is for.

Each tool is a function **plus** its schema, kept adjacent so they cannot
drift, and the `tools` array is built from the same registry the dispatcher
uses.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from store.port import NotFound  # noqa: E402
from store.recon_repo import repo_for  # noqa: E402
from store.refs import REF_TYPES, Reference, register_resolver  # noqa: E402
from value_recon import verdict as verdict_mod  # noqa: E402

_REGISTRY: dict[str, dict] = {}


def _summarize_outcome(ref_type: str, result) -> str:
    """One line for the `Already fetched` block (R-122) — enough to tell success
    from empty from refusal without re-fetching to find out. Best-effort: an
    unrecognised shape falls back to a generic line rather than raising, since a
    wrong ledger entry is far cheaper than a broken read tool."""
    if isinstance(result, dict) and result.get("error"):
        return f"error: {result['error']}"
    if result in (None, [], {}):
        return "empty"
    if ref_type == "file":
        # `file_profiles.sheets` is `text[]` — a LIST of sheet names. This read it
        # as a dict (`.keys()`), the legacy projection's shape, so on a live case it
        # raised AttributeError after every successful `get_file_profile` — and since
        # `_note_fetch` runs inside the read, the orch could never read a file
        # profile at all. `list()` accepts either shape.
        sheets = [str(s) for s in (result.get("sheets") or [])]
        return f"{len(sheets)} sheet(s): {', '.join(sheets[:4])}" if sheets else "no sheets"
    if ref_type == "file-relationship":
        return f"phase={result.get('phase')}, {len(result.get('runs') or [])} run(s)"
    if ref_type in ("question", "gap", "task"):
        return f"status={result.get('status')}"
    if isinstance(result, list):
        return f"{len(result)} row(s)"
    return "fetched"


def tool(name: str, description: str, params: dict | None = None,
         required: list[str] | None = None):
    """Bind a function to its OpenAI schema at the point of definition."""
    def _wrap(fn):
        _REGISTRY[name] = {
            "fn_name": fn.__name__,
            "schema": {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": {
                        "type": "object",
                        "properties": params or {},
                        "required": required or [],
                    },
                },
            },
        }
        fn._tool_name = name
        return fn
    return _wrap


class ReadTools:
    """Every read the orchestrator can perform. Nothing here mutates state:
    that is what makes an extra THINK iteration cost tokens and nothing else.

    The single exception is `fetched[]`, the retrieval ledger — appended via
    the store's `resolve()` rather than at each call site, so it cannot be
    forgotten (M-11 / M-23).
    """

    def __init__(self, store, case_id: str, *, session: str | None = None,
                 thread: str | None = None, state=None):
        self.store = store
        self.case_id = case_id
        self.session = session
        self.thread = thread
        self.state = state
        self.repo = repo_for(store)
        # Per-call memoization, live for as long as this instance is (one
        # `drive()` call, many rounds — see `run.py`). Nothing in THINK
        # mutates state, so a read repeated later in the same round or in a
        # later round with no commit in between is guaranteed to still be
        # correct; `loop.py` clears this the moment a round actually commits.
        self._cache: dict = {}

    # -- ledger ------------------------------------------------------------

    def _note_fetch(self, ref_type: str, ref_id: str, result=None) -> None:
        """Record the read AND its outcome (R-122). A bare `ref_type:ref_id` told
        the model an id had been touched, never whether the call had succeeded,
        found nothing, or refused — so the model re-asked to find out. Update in
        place rather than append-if-absent: a later fetch of the same id (a new
        round, after a task wrote to it) can have a different outcome than the
        first, and the ledger should say the current one."""
        if self.state is None:
            return
        outcome = _summarize_outcome(ref_type, result)
        for entry in self.state.fetched:
            if entry["ref_type"] == ref_type and entry["ref_id"] == ref_id:
                entry["outcome"] = outcome
                return
        self.state.fetched.append({"ref_type": ref_type, "ref_id": ref_id, "outcome": outcome})

    def _r(self, artifact, **kw):
        return self.store.read(artifact, case_id=self.case_id, **kw)

    def _prepped_file_ids(self) -> list[str]:
        """File ids whose p1 extraction has actually finished.

        `p1_3_result_id is not None` is the same "prepped" signal
        `read_model.list_files` derives for the UI (`p1_3_result_id is not
        null`) — reused rather than a second, possibly-drifting definition of
        "processed". An unprepped file has no extracted content behind it, so
        surfacing it here would let the model cite or reason about a file it
        cannot actually read anything from yet.
        """
        return [
            fid for fid in self.store.list_ids("file_profiles", case_id=self.case_id)
            if (
                self._r("file_profiles", id=fid).get("p1_3_result_id") is not None
                or (
                    self._r("file_profiles", id=fid).get("source_type") == "pdf"
                    and self._r("file_profiles", id=fid).get("processing_status") == "imported"
                )
            )
        ]

    # ================================================================ 1 · nav

    @tool("case_overview",
          "Counts only, computed live. The navigation layer: every non-zero number "
          "means there is something here worth fetching, and nothing more. Call this "
          "first in any run — it is how you find out what exists on this case.")
    def case_overview(self) -> dict:
        relationships = self.repo.list_relationships(self.case_id)
        by_phase: dict[str, int] = {}
        for pid in self.store.list_ids("recon_plan", case_id=self.case_id):
            phase = self._r("recon_plan", id=pid).get("phase") or "unknown"
            by_phase[phase] = by_phase.get(phase, 0) + 1

        files = self._prepped_file_ids()
        notes = self._r("append_note_accrued")
        # A note attached to a file, a sheet column or a cell all count for that
        # file: every one of those ref ids starts with the file id.
        noted_files = {rid.split("!")[0] for n in notes for rid in _appended_to_ids(n)}
        superseded = sum(
            1 for f in files if self._r("file_profiles", id=f).get("superseded_by")
        )

        questions = [self._r("questions", id=q)
                     for q in self.store.list_ids("questions", case_id=self.case_id)]
        try:
            txns = self._r("case_all_transactions").get("records", [])
        except NotFound:
            txns = []

        return {
            "case_id": self.case_id,
            "relationships": {"total": len(relationships), "by_phase": by_phase},
            "files": {"total": len(files),
                      "with_append_note": len(noted_files & set(files)),
                      "superseded": superseded},
            "questions": {"open": sum(1 for q in questions if q.get("status") == "open"),
                          "answered": sum(1 for q in questions if q.get("status") == "answered")},
            # `type`, the column (`append_note_type`) — not `note_type`, which is
            # the WORKING-note column and never exists on an append-note.
            "append_notes": {"total": len(notes),
                             "corrections": sum(1 for n in notes
                                                if n.get("type") == "correction")},
            "defects": {"total": len(self.store.list_ids("defects", case_id=self.case_id))},
            "transactions": {"rows": len(txns),
                             "with_append_note": sum(1 for t in txns if t.get("note"))},
            "prior_replies": len(self.store.list_ids("orch_submitTo_user", case_id=self.case_id)),
        }

    # =========================================================== 2 · database

    @tool("query_relationships",
          "Every file_relationship on the case, with its phase, computed verdict, and "
          "matched / unmatched / pending-review counts. Use to orient before fetching "
          "one in full.")
    def query_relationships(self) -> list[dict]:
        report = self.repo.report(self.case_id)
        rows = report.get("relationships") or []
        return [{**r, "verdict": verdict_mod.verdict(self.repo, self.case_id, r["id"])}
               for r in rows]

    @tool("get_relationship",
          "One file_relationship in full: the files on each side, its approved params, "
          "and every run it has had, each with its gate.",
          {"id": {"type": "string", "description": "e.g. relationship-001"}}, ["id"])
    def get_relationship(self, id: str) -> dict:
        rel = self.repo.get_relationship(self.case_id, id)
        self._note_fetch("file-relationship", id, rel)
        return rel

    @tool("query_matches",
          "recon_data entries for one relationship — every match agent-recon or a "
          "human has made, filtered by status, review, reason or by_entity.",
          {"relationship_id": {"type": "string"},
           "status": {"type": "string", "description": "live | undone"},
           "review": {"type": "string", "description": "pending | accepted"},
           "reason": {"type": "string"}, "by_entity": {"type": "string"}},
          ["relationship_id"])
    def query_matches(self, relationship_id: str, status: str | None = None,
                      review: str | None = None, reason: str | None = None,
                      by_entity: str | None = None) -> list[dict]:
        # `live_matches` is the only listing `ReconRepo` exposes (undone matches
        # are not otherwise retained anywhere queryable) — `status` narrows to
        # that when it names anything else, honestly, rather than pretending
        # to a listing that does not exist.
        if status is not None and status != "live":
            return []
        rows = self.repo.live_matches(self.case_id, relationship_id)
        if review is not None:
            rows = [m for m in rows if m.get("review") == review]
        if reason is not None:
            rows = [m for m in rows if m.get("reason") == reason]
        if by_entity is not None:
            rows = [m for m in rows if m.get("by_entity") == by_entity]
        return rows

    @tool("query_transactions",
          "Transactions filtered by file or sheet. Returns rows, so prefer a narrow "
          "filter — this is the largest artifact on the case.",
          {"file_id": {"type": "string"}, "sheet": {"type": "string"},
           "limit": {"type": "integer"}})
    def query_transactions(self, file_id: str | None = None, sheet: str | None = None,
                           limit: int = 50) -> list[dict]:
        rows = self._r("case_all_transactions").get("records", [])
        if file_id:
            rows = [r for r in rows if r.get("file_id") == file_id]
        if sheet:
            rows = [r for r in rows if r.get("sheet") == sheet]
        return rows[:limit]

    @tool("get_transaction", "One transaction row by id.",
          {"id": {"type": "string"}}, ["id"])
    def get_transaction(self, id: str) -> dict:
        for r in self._r("case_all_transactions").get("records", []):
            if r.get("transaction_id") == id:
                self._note_fetch("transaction", id, r)
                return r
        raise NotFound(f"no transaction {id!r}")

    # NOT a `@tool`, deliberately. It was one, and the orch used it exactly as the
    # description invited: given per-file, per-day, per-tender label templates,
    # "which column anchors which measure" becomes answerable at THIS altitude, so
    # the model answered it — four calls, one per file, reasoning about recon
    # anchors. That is agent-recon's job (`reAct.md` §14), and agent-recon reaches
    # the same ground through its own measure inventory (`recon_adapter`), so
    # removing the door here leaves no hole below it.
    #
    # The system prompt already promised this: "You plan and delegate. You do not
    # read spreadsheets." A label is not a cell, so the tool never broke the LETTER
    # of that sentence — it broke what the sentence is FOR. A prompt rule cannot
    # hold a line the tool surface leaves open; removing the tool can.
    #
    # The METHOD stays. It is a legitimate read over `p2a2_5_folded_shape` and
    # `test_label_patterns_carry_no_cells` still guards Bucket 1 through it. It is
    # simply no longer something the orchestrator's model can call.
    def query_label_patterns(self, source_file_name: str | None = None,
                             contains: str | None = None, pattern_id: str | None = None,
                             limit: int = 50) -> list[dict]:
        """Bucket 7's first door.

        `p2a2_5_folded_shape` has been written on every run since p2a2 existed
        and read by nothing: none of the artifacts this catalogue reaches is a
        `p2a2_*`. So the label structure the whole pipeline derives — which
        columns repeat per day, which outlet they belong to, what a tender
        column is actually called in each file — was reachable by no entity
        above subA, and the orch was left inferring it from filenames.

        Not a quarantine breach: a pattern is a LABEL and its coverage, never a
        value and never a cell address (`5_folded_shape.json` carries
        `template` / `samples` / `dims_coverage`, no `source_cell`). Bucket 1
        stays unreachable.

        `member_ids` is returned only for a single-`pattern_id` lookup. It is
        28 transaction ids on a daily pattern, which is noise across a listing
        and the point of the query when you are following one pattern down to
        its rows.
        """
        try:
            shape = self._r("p2a2_5_folded_shape")
        except NotFound:
            # A case projected from a legacy tree has no p2a2 rows at all.
            # Empty, not an error: "this case has no label structure stored"
            # is a true answer, and raising here would read to the model as a
            # broken tool and stop it reasoning about the case at all.
            return []
        if isinstance(shape, list):
            shape = shape[0] if shape else {}
        patterns = ((shape or {}).get("payload") or {}).get("patterns") or []

        if pattern_id:
            patterns = [p for p in patterns if p.get("pattern_id") == pattern_id]
        if source_file_name:
            patterns = [p for p in patterns if p.get("source_file_name") == source_file_name]
        if contains:
            needle = contains.lower()
            patterns = [p for p in patterns if needle in (p.get("template") or "").lower()]

        out = []
        for p in patterns[:limit]:
            row = {k: p.get(k) for k in ("pattern_id", "source_file_name", "source_tab",
                                         "template", "leaf_count", "dims_coverage", "samples")}
            if pattern_id:
                row["member_ids"] = p.get("member_ids") or []
            out.append(row)
        return out

    @tool("query_files",
          "Every FULLY PROCESSED file on the case, with its real file_id, filename, "
          "outlet and supersession status. `case_overview()` gives you only the "
          "count — call this to learn the actual ids before citing or fetching one; "
          "a guessed id will not resolve. A file still being extracted does not "
          "appear here yet — there is nothing to read from it.")
    def query_files(self) -> list[dict]:
        out = []
        for fid in self._prepped_file_ids():
            f = self._r("file_profiles", id=fid)
            out.append({
                "file_id": f["file_id"],
                "filename": f["filename"],
                "outlet": f.get("outlet"),
                "uploaded_at": f["uploaded_at"],
                "supersedes": f.get("supersedes"),
                "superseded_by": f.get("superseded_by"),
            })
        return out

    @tool("get_file_profile",
          "A file's profile: content hash, per-sheet header row, date axis, money "
          "columns and the profiler's anomaly notes. This is how you learn a file's "
          "shape — there is no tool that reads raw cells. Get the id from "
          "`query_files()` first; it is not guessable.",
          {"file_id": {"type": "string", "description": "from query_files() — e.g. file-006"}},
          ["file_id"])
    def get_file_profile(self, file_id: str) -> dict:
        profile = self._r("file_profiles", id=file_id)
        self._note_fetch("file", file_id, profile)
        return profile

    @tool("get_append_notes",
          "Append-notes attached to a record — corrections and general notes, including "
          "the profiler's data-quality findings. Pass a ref to filter to one target.",
          {"ref_id": {"type": "string"}, "note_type": {"type": "string"}})
    def get_append_notes(self, ref_id: str | None = None,
                         note_type: str | None = None) -> list[dict]:
        notes = self._r("append_note_accrued")
        if ref_id:
            # `startswith`, so a file id also finds notes on its columns and cells.
            notes = [n for n in notes
                     if any(rid.startswith(ref_id) for rid in _appended_to_ids(n))]
        if note_type:
            # The ARGUMENT keeps its established LLM-facing name; the COLUMN it
            # filters is `type` (see `_appended_to_ids`).
            notes = [n for n in notes if n.get("type") == note_type]
        return notes

    @tool("get_case_metadata",
          "The case's period, mode, and the registry/tie-catalogue snapshot in force "
          "when it was created.")
    def get_case_metadata(self) -> dict:
        metadata = self._r("case_metadata")
        self._note_fetch("case", self.case_id, metadata)
        return metadata

    @tool("get_client_metadata", "Facts about the entity: client id, entity type, country.")
    def get_client_metadata(self) -> dict:
        return self._r("client_metadata")

    @tool("get_recon_plan",
          "agent-recon's per-recon plan entries with their phase. Pass an id for one.",
          {"id": {"type": "string"}})
    def get_recon_plan(self, id: str | None = None):
        if id:
            plan = self._r("recon_plan", id=id)
            self._note_fetch("recon-plan", id, plan)
            return plan
        return [self._r("recon_plan", id=p)
                for p in self.store.list_ids("recon_plan", case_id=self.case_id)]

    @tool("get_working_notes",
          "Case-scoped working notes — hypotheses and their findings. These are shared "
          "case knowledge, not run narrative.",
          {"id": {"type": "string"}, "note_type": {"type": "string"}})
    def get_working_notes(self, id: str | None = None, note_type: str | None = None):
        ids = [id] if id else self.store.list_ids("case_state_working_notes",
                                                  case_id=self.case_id)
        out = []
        for wid in ids:
            for entry in self._r("case_state_working_notes", id=wid):
                if note_type and entry.get("note_type") != note_type:
                    continue
                out.append(entry)
        if id:
            self._note_fetch("working-note", id, out)
        return out

    @tool("get_open_questions",
          "Every question still awaiting an answer, whoever raised it. You are the only "
          "entity that speaks to the user, so this is how you learn what is outstanding — "
          "and it is also how you avoid asking something that has already been asked.")
    def get_open_questions(self) -> list[dict]:
        # status = "open" ONLY, never by_entity. A profiler data-quality question
        # needs an answer as much as one the orch asked itself; filtering by
        # entity strands those forever. by_entity comes back as a FIELD.
        return [q for q in self._all_questions() if q.get("status") == "open"]

    @tool("get_question", "One question by id, with its answer if it has one.",
          {"id": {"type": "string"}}, ["id"])
    def get_question(self, id: str) -> dict:
        question = self._r("questions", id=id)
        self._note_fetch("question", id, question)
        return question

    def _all_questions(self) -> list[dict]:
        return [self._r("questions", id=q)
                for q in self.store.list_ids("questions", case_id=self.case_id)]

    @tool("get_chat_compaction",
          "The compacted conversation so far, in buckets: decisions, open threads, user "
          "constraints. The most recent turn is already in your context verbatim.")
    def get_chat_compaction(self) -> dict:
        try:
            return self._r("chat_compaction", session=self.session)
        except NotFound:
            return {"covers_turns": [], "decisions": [], "open_questions": [],
                    "user_constraints": []}

    @tool("get_findings_log",
          "Findings before your cursor. Use this to follow a `restates` pointer into a "
          "round that compaction has already dropped, or to see every reading of one "
          "record in order — which is what makes a disagreement inspectable.",
          {"from_seq": {"type": "integer"}, "ref_id": {"type": "string"}})
    def get_findings_log(self, from_seq: int = 0, ref_id: str | None = None) -> list[dict]:
        from orch.findings import build_findings_log  # local: avoids a cycle
        entries = build_findings_log(self.store, self.case_id)
        if ref_id:
            entries = [e for e in entries if e.get("ref", {}).get("ref_id") == ref_id]
        return [e for e in entries if e["seq"] > from_seq]

    @tool("get_defects", "Data-quality defects surfaced on this case.",
          {"id": {"type": "string"}})
    def get_defects(self, id: str | None = None):
        if id:
            defect = self._r("defects", id=id)
            self._note_fetch("defect", id, defect)
            return defect
        return [self._r("defects", id=d)
                for d in self.store.list_ids("defects", case_id=self.case_id)]

    @tool("get_prior_session_reports",
          "Replies already sent to the user on this case. Read before answering so you "
          "do not repeat or contradict an earlier answer.",
          {"id": {"type": "string"}})
    def get_prior_session_reports(self, id: str | None = None):
        if id:
            reply = self._r("orch_submitTo_user", id=id)
            self._note_fetch("reply", id, reply)
            return reply
        return [self._r("orch_submitTo_user", id=r)
                for r in self.store.list_ids("orch_submitTo_user", case_id=self.case_id)]

    # ========================================================= 3 · orch state

    @tool("get_orch_plan",
          "One gap in full — its resolution plan and all of its evidence. The hot plan "
          "render is recitation only, so this is where the detail behind it lives.",
          {"gap_id": {"type": "string"}}, ["gap_id"])
    def get_orch_plan(self, gap_id: str) -> dict:
        from dataclasses import asdict
        gap = asdict(self.state.gap(gap_id))
        self._note_fetch("gap", gap_id, gap)
        return gap

    @tool("get_orch_working_notes", "Your own earlier reasoning notes, by round.",
          {"round": {"type": "integer"}})
    def get_orch_working_notes(self, round: int | None = None) -> list[dict]:
        notes = self.state.orch_working_notes if self.state else []
        return [n for n in notes if round is None or n.get("round") == round]

    @tool("get_round_history",
          "Prior rounds: verdicts, what was dispatched, and the state hash. Use when you "
          "suspect the loop is repeating itself.",
          {"round": {"type": "integer"}})
    def get_round_history(self, round: int | None = None) -> list[dict]:
        rows = self.store.read("orch_state_accrued", case_id=self.case_id,
                               session=self.session, thread=self.thread)
        return [r for r in rows if round is None or r.get("round") == round]

    # ============================================================== dispatch

    def is_cached(self, name: str, args: dict) -> bool:
        """True if `call(name, args)` would return a memoized result rather than
        actually dispatching (R-121) — `loop.py` uses this to keep a repeat read
        from spending the round's `_MAX_READS` fuse a second time."""
        return (name, tuple(sorted(args.items()))) in self._cache

    def call(self, name: str, args: dict):
        entry = _REGISTRY.get(name)
        if entry is None:
            raise KeyError(f"unknown read tool {name!r}")
        cache_key = (name, tuple(sorted(args.items())))
        if cache_key in self._cache:
            return self._cache[cache_key]
        result = getattr(self, entry["fn_name"])(**args)
        self._cache[cache_key] = result
        return result

    def invalidate_cache(self) -> None:
        """Called once a round actually commits (`loop.py`) — the only event
        that can make a cached read stale."""
        self._cache.clear()


READ_TOOL_NAMES: tuple[str, ...] = tuple(_REGISTRY)


def read_tool_schemas() -> list[dict]:
    return [e["schema"] for e in _REGISTRY.values()]


def is_read_tool(name: str) -> bool:
    return name in _REGISTRY


# ============================================================== resolvers ==
#
# The read-tool set and the resolver registry are THE SAME OBJECT rather than
# two lists that can disagree. `test_every_ref_type_has_a_resolver` (①) is what
# holds this closed: a Reference the orch is handed with no tool to follow it
# is a dead pointer.

def _tools(store, ctx) -> ReadTools:
    return ReadTools(store, ctx["case_id"], session=ctx.get("session"),
                     thread=ctx.get("thread"), state=ctx.get("state"))


def _safe(fn):
    def _inner(ref: Reference, *, store, ctx):
        try:
            return fn(ref, store, ctx)
        except NotFound:
            return None
    return _inner


# "recon" -> the match with members (T13); a bare `get_recon_plan()` call
# takes no id, so the resolver reads the whole plan and picks the entry out —
# same shape `_resolve_working_note` already uses below.
register_resolver("recon")(_safe(lambda r, s, c: _tools(s, c).repo.get_match(c["case_id"], r.ref_id)))
register_resolver("recon-plan")(_safe(lambda r, s, c: _tools(s, c).get_recon_plan(r.ref_id)))
register_resolver("transaction")(_safe(lambda r, s, c: _tools(s, c).get_transaction(r.ref_id)))
register_resolver("file")(_safe(lambda r, s, c: _tools(s, c).get_file_profile(r.ref_id)))
register_resolver("question")(_safe(lambda r, s, c: _tools(s, c).get_question(r.ref_id)))
register_resolver("defect")(_safe(lambda r, s, c: _tools(s, c).get_defects(r.ref_id)))
register_resolver("reply")(_safe(lambda r, s, c: _tools(s, c).get_prior_session_reports(r.ref_id)))
register_resolver("case")(_safe(lambda r, s, c: _tools(s, c).get_case_metadata()))


@register_resolver("file-relationship")
@_safe
def _resolve_file_relationship(ref, store, ctx):
    """The relationship + its `file_relationship_report` row + the computed
    verdict (T13) — everything close-out needs to explain one reconciliation
    without a second fetch."""
    tools = _tools(store, ctx)
    relationship = tools.get_relationship(ref.ref_id)
    report_row = next((r for r in tools.repo.report(ctx["case_id"]).get("relationships") or []
                       if r["id"] == ref.ref_id), None)
    return {**relationship, "report": report_row,
           "verdict": verdict_mod.verdict(tools.repo, ctx["case_id"], ref.ref_id)}


@register_resolver("working-note")
@_safe
def _resolve_working_note(ref, store, ctx):
    entries = _tools(store, ctx).get_working_notes(id=ref.ref_id)
    return entries[-1] if entries else None


@register_resolver("append-note")
@_safe
def _resolve_append_note(ref, store, ctx):
    for n in store.read("append_note_accrued", case_id=ctx["case_id"]):
        if n.get("append_note_id") == ref.ref_id:
            return n
    return None


@register_resolver("software-improvement")
@_safe
def _resolve_software_improvement(ref, store, ctx):
    for row in store.read("software_improvements", case_id=ctx["case_id"],
                          session=ctx.get("session")):
        if row.get("id") == ref.ref_id:
            return row
    return None


@register_resolver("turn")
@_safe
def _resolve_turn(ref, store, ctx):
    for t in store.read("turns", case_id=ctx["case_id"], session=ctx.get("session")):
        if t.get("turn_id") == ref.ref_id:
            return t
    return None


@register_resolver("objective")
@_safe
def _resolve_objective(ref, store, ctx):
    st = ctx.get("state")
    if st is None:
        return None
    for o in st.objectives:
        if o.id == ref.ref_id:
            return {"id": o.id, "text": o.text, "status": st.objective_status(o.id)}
    return None


@register_resolver("gap")
@_safe
def _resolve_gap(ref, store, ctx):
    from dataclasses import asdict
    st = ctx.get("state")
    return asdict(st.gap(ref.ref_id)) if st else None


@register_resolver("task")
@_safe
def _resolve_task(ref, store, ctx):
    from dataclasses import asdict
    st = ctx.get("state")
    return asdict(st.task(ref.ref_id)) if st else None


# `column` and `cell` resolve to a DESCRIPTOR, never to a value.
#
# This is the capability boundary, not an oversight. Bucket 1 is unreachable
# from the orch — there is no raw-cell tool, which is what justifies the second
# agent layer existing at all. But `cell` is a ref_type, so a Reference to one
# must still be followable or the closure test fails and the orch can be handed
# a pointer it cannot use. The resolution is: say what the cell IS (which file,
# which sheet, which append-notes point at it) without saying what it CONTAINS.

def _appended_to_ids(note: dict) -> list[str]:
    """The ref ids an append-note is attached to.

    `append_note_accrued.appended_to` is a LIST of references
    (`append_note_accrued_j_appended_to`), and every live writer —
    `batch_tools.append_note`, `recon_adapter._append_note`, checkout's
    promotion — writes it that way. This module used to read a single
    `pointed_at` dict instead, which is the shape only the legacy
    `store/project.py` ever produced. There is no `pointed_at` column, so on
    Postgres that read could never match anything: every filtered lookup came
    back empty and every append-note count came back zero, silently. The tests
    did not catch it because their fixture WAS that legacy projection.
    """
    return [r.get("ref_id") or "" for r in (note.get("appended_to") or [])
            if isinstance(r, dict)]


def _parse_cell_ref(ref_id: str) -> dict:
    parts = ref_id.split("!")
    return {
        "file_id": parts[0] if parts else None,
        "sheet": parts[1] if len(parts) > 1 else None,
        "cell": parts[2] if len(parts) > 2 else None,
    }


@register_resolver("cell")
@_safe
def _resolve_cell(ref, store, ctx):
    loc = _parse_cell_ref(ref.ref_id)
    t = _tools(store, ctx)
    notes = [n for n in t.get_append_notes() if ref.ref_id in _appended_to_ids(n)]
    return {**loc, "append_notes": notes,
            "value": None,
            "note": "cell values are not readable from the orch layer — "
                    "dispatch a recon task to have them read"}


@register_resolver("column")
@_safe
def _resolve_column(ref, store, ctx):
    loc = _parse_cell_ref(ref.ref_id)
    profile = _tools(store, ctx).get_file_profile(loc["file_id"])
    # Live `file_profiles`: `sheets` is a list of names and `columns` is
    # `[{column, column_header, measure}]`. It carries NO per-sheet header or
    # data-row bounds — those are p1 stage output — so this no longer pretends to
    # report them. It used to index `sheets` as a dict, which raised on every live
    # profile; `_safe` only catches NotFound, so a `column` reference crashed.
    col = next((c for c in (profile.get("columns") or [])
                if isinstance(c, dict) and c.get("column") == loc["cell"]), {})
    return {**loc,
            "sheet_exists": loc["sheet"] in (profile.get("sheets") or []),
            "is_money_column": loc["cell"] in (profile.get("money_columns") or []),
            "column_header": col.get("column_header"),
            "value": None}


assert set(REF_TYPES) <= set(__import__("store.refs", fromlist=["RESOLVERS"]).RESOLVERS), (
    "every ref_type must have a resolver — see ①'s closure test"
)
