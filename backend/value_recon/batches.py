"""batches.py — `start-batches`: Phase 3, the batch loop (`reAct.md` § 9.4,
`recon-crux.md`).

One fresh model context per batch: nothing survives from one batch's
conversation to the next except what the database already carries forward
(matches already made, case notes, the run rows' strike/retired state,
which this loop tracks itself since it is the one caller driving the whole
run start to finish).

**Scope decision, following `batch_tools.py`'s own precedent.** A
`sum-grouped-by` group that survives Phase 1–2 unmatched is NOT folded back
into one `grp-NNN` row for Phase 3 here — it enters the batch queue as its
individual real transactions, same as any other unmatched row.
`batch_tools.py` already made this call for the batch tools themselves
("recon-crux.md's own three domains never send a sum-grouped-by case
through Phase 3 (stock balances resolves in Phase 2; the other two never
group at all)"); this loop follows the same decision rather than inventing
new grouping machinery.

A row's with-duplicates-group id (`dup_group`, written by `run_rules`,
T6) is likewise not surfaced in the batch hot context, even though it is
now readable back (`recon_repo.get_run_rows`, added here to stop this
loop's own `upsert_run_rows` calls from clobbering it — see below):
`prompts.BATCH_PROMPT` tells the model the general rule (a
with-duplicates-group shares one amount) so it can recognise one from the
batch rows' own values, rather than growing the hot-context shape for
something none of recon-crux's three domains exercise through Phase 3.

`dup_group`/`sum_group` are read once per run (`get_run_rows`) and carried
forward on every `upsert_run_rows` call this loop makes — the SQL upsert
sets both columns unconditionally, so silently omitting them would erase
what `run_rules` already wrote for a row Phase 3 later touches.

**What the 2026-09-18 fixes guarantee** (`notes/PRD.md` § 7, § 15):

- Every batch is bounded by MODEL CALLS (`_MAX_BATCH_TURNS`), not only tool
  calls. The R-21 nudge path never spent the tool budget, so a model that sent
  tool calls with no text looped forever (`V-01`).
- A tool that raises returns an error as its tool result; it does not take the
  batch down (the same rule `agent_recon._invoke` already follows).
- A model call that fails INTERRUPTS the run instead of stranding it. Strikes
  and retirements are persisted after every batch, so the run stays open
  (`gate: None`, `batches > 0`) and `start-batches` on it RESUMES from the
  database — the queue is rebuilt from what is unmatched and not retired, each
  row at its persisted strike (`V-05`, `BAT-11`). Only a CLOSED run is refused.
- A relationship with no date field is closed with a `phase-3:
  not_applicable` check instead of being refused forever — the rows Phase 2
  could not place stay unmatched, honestly, and the task can finish
  (`V-08`). What a dateless space should be is still open (`PRD.md` `Q-3`).
- At the end of a run, code flags every with-duplicates group left
  unmatched, so "20 rows against 19" reaches the accountant as a flag rather
  than depending on the model to raise one (`V-15`, recon-crux § 7.1).
- The session reaches `BatchTools`: `case_state_working_notes.session_id` and
  `append_note_accrued.session_id` are NOT NULL on Postgres, so a batch's
  `flag-ambiguous` / `append-note` with no session could never land there.
"""

from __future__ import annotations

import json as _json
import sys
from pathlib import Path

# Bare sys.path + bare import, matching `agent_recon.py`/`recon_adapter.py`'s
# own convention for reaching `llm_client` — NOT `from harness.agents import
# llm_client`. `harness/agents/harness.py` (the unrelated legacy 6-exit loop)
# shadows the `harness` namespace package the instant `harness/agents` is on
# `sys.path`, which `run.py` itself does unconditionally at import time; a
# dotted import here would work in an isolated test and break the moment
# this module is actually reached through the live orch process (T13).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness" / "agents"))
import llm_client  # noqa: E402
import agent_views  # noqa: E402

from . import combos as combos_mod
from . import params as params_mod
from .batch_tools import BatchTools
from .gate import end_of_run_gate
from .prompts import BATCH_PROMPT

_MAX_BATCH_TOOL_CALLS = 40
# Model calls per batch, whatever each one carries. Above the tool-call cap so
# a batch that is actually working never hits it first.
_MAX_BATCH_TURNS = 50
# Combinations injected into one batch's hot context. Each target row already
# keeps at most `combos._MAX_COMBOS_PER_ROW`; this bounds the prompt when many
# rows' sets touch the same batch.
_MAX_BATCH_COMBOS = 200
_BUDGET_MESSAGE = "tool-call budget for this batch is spent — stop"

_R21_NUDGE = ("Say why before you act: repeat those calls with a sentence of reasoning "
             "in the message. A tool call with no stated reason is not accepted.")

_TOOLS = [
    {"type": "function", "function": {
        "name": "plusminus-range",
        "description": "For each row given (must be in this batch), the other side's rows "
                       "inside its current space — matched or not, with the match each one "
                       "is in and its by_entity.",
        "parameters": {"type": "object", "properties": {
            "rows": {"type": "array", "items": {"type": "string"}}},
            "required": ["rows"]}}},
    {"type": "function", "function": {
        "name": "get-row",
        "description": "Non-numeric context for a row you have been shown this batch; "
                       "authoritative amounts stay code-only.",
        "parameters": {"type": "object", "properties": {
            "id": {"type": "string"}}, "required": ["id"]}}},
    {"type": "function", "function": {
        "name": "lookup-name",
        "description": "The alias table, for a name that did not resolve. Not built yet — "
                       "always returns resolved: null.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"}}, "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "test-sum",
        "description": "Whether ids are within tolerance of the code-owned target "
                       "identified by target_ref; returns only a categorical outcome.",
        "parameters": {"type": "object", "properties": {
            "ids": {"type": "array", "items": {"type": "string"}},
            "target_ref": {"type": "string"}}, "required": ["ids", "target_ref"]}}},
    {"type": "function", "function": {
        "name": "make-match",
        "description": "Write a match. Refused when the totals differ by more than "
                       "sum-and-compare, any id was not shown this batch, a row is already "
                       "in a live match, the dates are further apart than the current range, "
                       "the evidence named does not separate the choice from the runner-up, "
                       "or the pair was rejected or undone earlier this run.",
        "parameters": {"type": "object", "properties": {
            "lhs": {"type": "array", "items": {"type": "string"}},
            "rhs": {"type": "array", "items": {"type": "string"}},
            "reason": {"type": "string",
                      "enum": ["exact", "rounding", "merge-split", "fee", "identical"]},
            "evidence": {"type": "array",
                        "items": {"type": "string",
                                 "enum": ["amount", "date", "name", "show-only"]}},
            "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
            "runner-up": {"type": "object", "properties": {
                "ids": {"type": "array", "items": {"type": "string"}},
                "why": {"type": "string"}}, "required": ["ids", "why"]},
            "note": {"type": "string"}},
            "required": ["lhs", "rhs", "reason", "evidence", "confidence", "runner-up"]}}},
    {"type": "function", "function": {
        "name": "undo-match",
        "description": "Undo a match you or an earlier batch made. Refused on a match a "
                       "human made or one a user already accepted. An undone pair cannot be "
                       "remade this run.",
        "parameters": {"type": "object", "properties": {
            "match-id": {"type": "string"},
            "reason": {"type": "string"}}, "required": ["match-id", "reason"]}}},
    {"type": "function", "function": {
        "name": "flag-ambiguous",
        "description": "Hand a genuinely unclear group to a human instead of guessing.",
        "parameters": {"type": "object", "properties": {
            "ids": {"type": "array", "items": {"type": "string"}},
            "note": {"type": "string"}}, "required": ["ids", "note"]}}},
    {"type": "function", "function": {
        "name": "append-note",
        "description": "Record something worth every later batch and run knowing — a "
                       "settlement lag, a confirmed alias.",
        "parameters": {"type": "object", "properties": {
            "appended-to": {"type": "array", "items": {"type": "object", "properties": {
                "ref_type": {"type": "string"}, "ref_id": {"type": "string"}},
                "required": ["ref_type", "ref_id"]}},
            "type": {"type": "string", "enum": ["general_note", "correction"]},
            "message": {"type": "string"},
            "empirical-evidence": {"type": "array", "items": {"type": "string"}}},
            "required": ["appended-to", "type", "message"]}}},
]


def tool_schemas() -> list[dict]:
    return list(_TOOLS)


def _dispatch(name: str, args: dict, tools: BatchTools) -> tuple[dict, list]:
    """One tool call. Returns `(result, freed)` — `freed` is the members
    (`{"transaction_id", "side"}`) an `undo-match` set live again, captured
    BEFORE the call so the freed ids are known even though `repo.undo_match`
    itself does not return them."""
    if name == "plusminus-range":
        return tools.plusminus_range(rows=args.get("rows") or []), []
    if name == "get-row":
        return tools.get_row(id=args.get("id")), []
    if name == "lookup-name":
        return tools.lookup_name(name=args.get("name")), []
    if name == "test-sum":
        if args.get("target_ref") is not None:
            return tools.test_sum(ids=args.get("ids") or [], target_ref=args["target_ref"]), []
        # Replay compatibility for an in-flight older model request. New model
        # calls cannot use this branch because the public schema exposes only
        # the opaque target_ref.
        return tools.test_sum(ids=args.get("ids") or [], target=args.get("target")), []
    if name == "make-match":
        result = tools.make_match(
            lhs=args.get("lhs") or [], rhs=args.get("rhs") or [],
            reason=args.get("reason"), evidence=args.get("evidence") or [],
            confidence=args.get("confidence"), runner_up=args.get("runner-up"),
            note=args.get("note"))
        return result, []
    if name == "undo-match":
        match_id = args.get("match-id")
        live = tools.repo.live_matches(tools.case_id, tools.rel_id)
        match = next((m for m in live if m["id"] == match_id), None)
        result = tools.undo_match(match_id=match_id, reason=args.get("reason"))
        freed = list(match.get("members") or []) if match is not None and "status" in result else []
        return result, freed
    if name == "flag-ambiguous":
        return tools.flag_ambiguous(ids=args.get("ids") or [], note=args.get("note")), []
    if name == "append-note":
        return tools.append_note(
            appended_to=args.get("appended-to") or [], type=args.get("type"),
            message=args.get("message"),
            empirical_evidence=args.get("empirical-evidence")), []
    return {"error": f"unknown tool {name!r}"}, []


def _case_period(store, case_id: str) -> dict:
    from store.port import NotFound
    try:
        meta = store.read("case_metadata", case_id=case_id)
    except NotFound:
        return {"start": None, "end": None}
    return {"start": meta.get("period_start"), "end": meta.get("period_end")}


def _case_notes(store, case_id: str, rel: dict) -> list[dict]:
    """`append_note_accrued` entries that name one of the relationship's
    files or the relationship itself (TEMPORARY(value-recon): case notes —
    not otherwise designed, `notes/todo.md`)."""
    from store.port import NotFound
    file_ids = {f["file_id"] for f in (rel.get("lhs") or []) + (rel.get("rhs") or [])}
    wanted = {("file", fid) for fid in file_ids} | {("file-relationship", rel["id"])}
    try:
        notes = store.read("append_note_accrued", case_id=case_id) or []
    except NotFound:
        notes = []
    out = []
    for n in notes:
        if n.get("type") not in ("general_note", "correction"):
            continue
        refs = {(a.get("ref_type"), a.get("ref_id")) for a in (n.get("appended_to") or [])}
        if refs & wanted:
            out.append({"message": n.get("message"), "type": n.get("type")})
    return out


def _row_hot(txn: dict, params: dict) -> dict:
    """Declared columns only (`reAct.md` § 9.4): amount presence, every
    `match-exactly` field, the date field, the name (raw; `resolved` is
    always null — TEMPORARY(value-recon): name matching), every `show-only`
    field."""
    # Numeric values stay in the code-owned matcher. The model receives only
    # the fact that a declared amount exists; candidate combinations and the
    # write-time validator use the authoritative value internally.
    out: dict = {"amount": {"present": params_mod.amount(txn, params) is not None,
                             "kind": "numeric", "authority": "code_only"},
                 "comparison_ref": f"target-row:{txn['transaction_id']}"}
    for field in params.get("match-exactly") or []:
        out[field] = params_mod.resolve(txn, field, params)
    date_field = params_mod._date_field(params)
    if date_field:
        out["date"] = params_mod.resolve(txn, date_field, params)
    mbn = params.get("match-by-name")
    if mbn:
        out["name_raw"] = params_mod.resolve(txn, mbn["field"], params)
        out["name_resolved"] = None
    for field in params.get("show-only") or []:
        out[field] = params_mod.resolve(txn, field, params)
    return out


class BatchInterrupted(Exception):
    """A model call failed mid-batch. The run is left open for `start-batches`
    to resume; see the module docstring."""


def _run_one_batch(case_id: str, tools: BatchTools, hot: dict, *,
                   rel_id: str, run: int, batch_n: int, complete_fn,
                   store=None, session: str | None = None) -> dict:
    """One fresh model context. Returns `{"freed", "matches_made",
    "matches_undone", "flagged_ambiguous", "budget_hit"}`. Raises
    `BatchInterrupted` when a model call fails — whatever this batch already
    wrote stays written (every write is checked and complete on its own).

    Also raises `llm_client.StopRequested`, deliberately NOT caught by the
    `except Exception` below (see there) — it means the human asked to stop,
    not that the call failed."""
    messages = [{"role": "system", "content": BATCH_PROMPT},
               {"role": "user", "content": _json.dumps(agent_views.payload_for_agent(hot), default=str)}]
    freed: list[dict] = []
    counts = {"matches_made": 0, "matches_undone": 0, "flagged_ambiguous": 0}
    used = 0
    turns = 0
    budget_hit = False

    while True:
        turns += 1
        if turns > _MAX_BATCH_TURNS:
            budget_hit = True
            break
        # Between turns of the SAME batch, not just between batches — a batch
        # can run up to `_MAX_BATCH_TURNS` model calls of its own before
        # `start_batches`'s outer loop ever gets control back.
        llm_client.check_stop()
        try:
            assistant = complete_fn(messages, _TOOLS, case_id=case_id,
                                    actor="agent_recon_batch", temperature=0,
                                    tags={"relationship_id": rel_id, "run": run,
                                          "batch": batch_n})
        except llm_client.StopRequested:
            # Not a failed call — the turn was stopped (`llm_client.check_stop`
            # runs inside every model call). Unwind as a stop, not as a
            # `BatchInterrupted` the task would report as an error.
            raise
        except Exception as e:  # noqa: BLE001 — any failure of the call itself
            raise BatchInterrupted(f"model call failed in batch {batch_n}: "
                                   f"{type(e).__name__}: {e}") from e
        messages.append(assistant)
        calls = assistant.get("tool_calls") or []
        if not calls:
            break

        if not (assistant.get("content") or "").strip():
            for call in calls:
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": _json.dumps({"error": _R21_NUDGE})})
            messages.append({"role": "user", "content": _R21_NUDGE})
            continue

        for call in calls:
            name = call["function"]["name"]
            try:
                args = _json.loads(call["function"].get("arguments") or "{}")
            except _json.JSONDecodeError:
                args = {}
            used += 1
            if used > _MAX_BATCH_TOOL_CALLS:
                result = {"error": _BUDGET_MESSAGE}
                budget_hit = True
            else:
                try:
                    result, call_freed = _dispatch(name, args, tools)
                except Exception as e:  # noqa: BLE001 — a tool failing is news, not a crash
                    result, call_freed = {"error": f"{name} failed: "
                                                   f"{type(e).__name__}: {e}"}, []
                freed.extend(call_freed)
                if name == "make-match" and "id" in result:
                    counts["matches_made"] += 1
                elif name == "undo-match" and result.get("status") == "undone":
                    counts["matches_undone"] += 1
                elif name == "flag-ambiguous" and "id" in result:
                    counts["flagged_ambiguous"] += 1
            visible_result = agent_views.tool_result_for_agent(name, result)
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": _json.dumps(visible_result, default=str)})
        if budget_hit:
            break

    return {"freed": freed, "budget_hit": budget_hit, **counts}


def _batch_combos(combos: list[dict], batch_ids: set) -> tuple[list[dict], int]:
    """The combinations touching this batch, simplest first — sets whose
    single-row side is a batch row lead — capped at `_MAX_BATCH_COMBOS`.
    Returns `(kept, omitted_count)`."""
    touching = [c for c in combos if batch_ids & (set(c["lhs"]) | set(c["rhs"]))]

    def _key(c):
        single = c["lhs"] if len(c["lhs"]) == 1 else c["rhs"]
        return (0 if single[0] in batch_ids else 1, len(c["lhs"]) + len(c["rhs"]),
                c["lhs"], c["rhs"])

    touching.sort(key=_key)
    return touching[:_MAX_BATCH_COMBOS], max(0, len(touching) - _MAX_BATCH_COMBOS)


def _flag_unresolved_duplicates(repo, case_id: str, rel_id: str, params: dict,
                                by_id: dict, dup_group_of: dict, session) -> int:
    """recon-crux § 7.1: when rows nothing declared can tell apart are left
    unmatched — 20 identical rows on one side, 19 on the other — "it will flag
    that there is one that doesnt have a match". Code raises that flag; it does
    not depend on the model deciding to (`PRD.md` `DUP-5`, `V-15`).

    One flag per (walls, amount) key, covering every still-unmatched row on
    either side with that key. Not re-raised while an unresolved flag names the
    same rows. Returns how many flags it wrote."""
    unmatched = repo.unmatched(case_id, rel_id)
    by_key: dict[tuple, dict[str, list]] = {}
    dup_keys: set = set()
    for u in unmatched:
        txn = by_id.get(u["transaction_id"])
        if txn is None:
            continue
        key = (params_mod.exact_key(txn, params), params_mod.amount(txn, params))
        by_key.setdefault(key, {"lhs": [], "rhs": []})[u["side"]].append(u["transaction_id"])
        if dup_group_of.get(u["transaction_id"]):
            dup_keys.add(key)

    open_sets = {tuple(sorted(f["transaction_ids"]))
                 for f in repo.ambiguous_flags(case_id, rel_id) if not f.get("resolved")}
    written = 0
    for key in sorted(dup_keys, key=lambda k: (k[0], str(k[1]))):
        sides = by_key[key]
        ids = sorted(sides["lhs"] + sides["rhs"])
        if tuple(ids) in open_sets:
            continue
        walls = ", ".join(f"{f}={v}" for f, v in zip(params.get("match-exactly") or [],
                                                     key[0]))
        note = (f"{len(sides['lhs'])} left-side and {len(sides['rhs'])} right-side row(s) "
                f"share amount {key[1]}{' (' + walls + ')' if walls else ''} and nothing "
                f"declared tells them apart. They were left unmatched rather than paired "
                f"by guesswork — which one lacks a partner needs a person.")
        repo.flag_ambiguous(case_id, rel_id, ids, note, "system", session=session)
        written += 1
    return written


def start_batches(store, repo, case_id: str, rel_id: str, *, by_entity: str,
                  complete_fn=None, session: str | None = None) -> dict:
    """`reAct.md` § 9.4. Refused when there is no open run. An open run that
    Phase 3 already started (and was interrupted) is RESUMED, not refused —
    see the module docstring."""
    complete_fn = complete_fn or llm_client.complete_with_tools

    rel = repo.get_relationship(case_id, rel_id)
    params = rel["params"]

    runs = rel.get("runs") or []
    if not runs:
        return {"refused": "no run has been opened for this relationship — call run-rules "
                           "first"}
    latest = max(runs, key=lambda r: r["run"])
    run = latest["run"]
    if latest.get("gate") is not None:
        return {"refused": f"run {run} has already finished — call run-rules to open a "
                           f"new run"}
    resuming = bool(latest.get("batches"))

    existing_run_rows = repo.get_run_rows(case_id, rel_id, run)
    dup_group_of = {r["transaction_id"]: r.get("dup_group") for r in existing_run_rows}
    sum_group_of = {r["transaction_id"]: r.get("sum_group") for r in existing_run_rows}
    persisted_strike = {r["transaction_id"]: r.get("strike") or 0 for r in existing_run_rows}
    retired_before = {r["transaction_id"] for r in existing_run_rows if r.get("retired")}

    if params_mod._date_field(params) is None:
        # TEMPORARY(value-recon): no date field — what a dateless space should be
        # is `PRD.md` `Q-3`. Until decided the run is CLOSED, honestly, with the
        # reason on its gate, instead of refused forever (`V-08`).
        unmatched = repo.unmatched(case_id, rel_id)
        note = (f"Phase 3 is not built for relationships without a date field "
                f"(PRD Q-3); {sum(1 for u in unmatched if u['side'] == 'lhs')} left-side "
                f"and {sum(1 for u in unmatched if u['side'] == 'rhs')} right-side row(s) "
                f"Phase 2 could not place are left unmatched")
        gate = end_of_run_gate(store, repo, case_id, rel_id, run, extra_checks=[
            {"check": "phase-3", "result": "not_applicable", "note": note}])
        repo.close_run(case_id, rel_id, run, gate)
        return {"run": run, "batches": 0, "phase_3": "not_applicable", "note": note,
                "matches_made": 0, "matches_undone": 0, "flagged_ambiguous": 0,
                "unmatched": _side_counts(unmatched), "retired": {"lhs": 0, "rhs": 0},
                "gate": {"exit": gate["exit"]}}

    from store.port import NotFound
    try:
        all_txns = store.read("case_all_transactions", case_id=case_id).get("records") or []
    except NotFound:
        all_txns = []
    by_id = {t["transaction_id"]: t for t in all_txns}

    unmatched = repo.unmatched(case_id, rel_id)
    rows_by_side: dict[str, list] = {"lhs": [], "rhs": []}
    for u in unmatched:
        txn = by_id.get(u["transaction_id"])
        if txn is not None:
            rows_by_side[u["side"]].append(txn)

    report = combos_mod.prepare_with_report(rows_by_side, params)
    combos = report["combos"]
    if combos and not resuming:
        # Written once, before the first batch (`reAct.md` R-117). A resumed run
        # recomputes over what is still unmatched but does not append a second
        # copy to the stored list.
        repo.add_combinations(case_id, rel_id, run, combos)

    date_field = params_mod._date_field(params)

    def _sort_key(t):
        return (str(params_mod.resolve(t, date_field, params) or ""), t["transaction_id"])

    order: dict[str, list] = {
        side: [{"id": t["transaction_id"], "strike": persisted_strike.get(t["transaction_id"], 0)}
              for t in sorted(rows_by_side[side], key=_sort_key)
              if t["transaction_id"] not in retired_before]
        for side in ("lhs", "rhs")
    }
    strike_of: dict[str, int] = {r["id"]: r["strike"] for side in order for r in order[side]}
    side_of: dict[str, str] = {r["id"]: side for side in order for r in order[side]}
    undone_this_run: set = set()

    batch_size = params["batch-size"]
    batch_n = latest.get("batches") or 0
    matches_made = matches_undone = flagged_ambiguous = batches_cut_short = 0
    interrupted: str | None = None

    while order["lhs"] or order["rhs"]:
        # Before this batch's setup (building `hot`, `BatchTools`) as well as
        # before spending anything on it — a batch's own writes are only
        # durable once `_run_one_batch` returns and the bookkeeping below
        # runs, so stopping here is exactly as clean as `BatchInterrupted`
        # already leaving the run open mid-batch for a later resume.
        llm_client.check_stop()
        batch_n += 1
        batch_entries: dict[str, list] = {"lhs": [], "rhs": []}
        for side in ("lhs", "rhs"):
            take, rest = order[side][:batch_size], order[side][batch_size:]
            for r in take:
                r["strike"] += 1
            batch_entries[side] = take
            order[side] = rest

        repo.set_batches(case_id, rel_id, run, batch_n)

        batch_ids_set = {r["id"] for side in ("lhs", "rhs") for r in batch_entries[side]}
        batch_combos, combos_omitted = _batch_combos(combos, batch_ids_set)
        batch_rows = [{"id": r["id"], "side": side, "strike": r["strike"]}
                     for side in ("lhs", "rhs") for r in batch_entries[side]]

        tools = BatchTools(store, repo, case_id, rel, run, batch_rows, batch_combos,
                           params, by_entity, undone_this_run, session=session)

        batch_hot = []
        for side in ("lhs", "rhs"):
            for r in batch_entries[side]:
                txn = by_id.get(r["id"])
                if txn is None:
                    continue
                entry = {"id": r["id"], "side": side, "strike": r["strike"]}
                entry.update(_row_hot(txn, params))
                batch_hot.append(entry)
        agent_combinations = []
        for combo in batch_combos:
            visible_combo = dict(combo)
            target_ids = combo.get("lhs") if len(combo.get("lhs") or []) == 1 else None
            if target_ids is None and len(combo.get("rhs") or []) == 1:
                target_ids = combo.get("rhs")
            if target_ids:
                visible_combo["target_ref"] = f"target-row:{target_ids[0]}"
            agent_combinations.append(visible_combo)
        hot = {
            "batch": batch_hot,
            "params": params,
            "combinations": agent_combinations,
            "case_notes": _case_notes(store, case_id, rel),
            "period": _case_period(store, case_id),
        }
        # Said, not silent: which rows' combination lists are incomplete, so the
        # model knows to check its own sets with `test-sum` (`PRD.md` `BAT-10`).
        capped = {i: n for i, n in report["capped"].items() if i in batch_ids_set}
        not_searched = sorted(i for i in report["truncated"] if i in batch_ids_set)
        if capped or not_searched or combos_omitted:
            hot["combinations_incomplete"] = {
                "more_sets_than_shown": capped, "search_too_large": not_searched,
                "omitted_from_this_batch": combos_omitted}

        try:
            result = _run_one_batch(case_id, tools, hot, rel_id=rel_id, run=run,
                                    batch_n=batch_n, complete_fn=complete_fn,
                                    store=store, session=session)
        except BatchInterrupted as e:
            # Leave the run open. This batch's rows keep their persisted strikes
            # (the in-memory increments above are simply not written), so a
            # resume re-offers them at the offer they were on.
            interrupted = str(e)
            break
        matches_made += result["matches_made"]
        matches_undone += result["matches_undone"]
        flagged_ambiguous += result["flagged_ambiguous"]
        batches_cut_short += 1 if result["budget_hit"] else 0

        live = repo.live_matches(case_id, rel_id)
        live_ids = {mem["transaction_id"] for m in live for mem in m.get("members") or []}
        run_rows_to_write = []
        for side in ("lhs", "rhs"):
            still = []
            for r in batch_entries[side]:
                strike_of[r["id"]] = r["strike"]
                side_of[r["id"]] = side
                if r["id"] in live_ids:
                    continue  # matched — leaves the queue for good
                retired = r["strike"] >= 3
                run_rows_to_write.append(
                    {"transaction_id": r["id"], "strike": min(r["strike"], 3),
                     "retired": retired, "dup_group": dup_group_of.get(r["id"]),
                     "sum_group": sum_group_of.get(r["id"])})
                if not retired:
                    still.append(r)
            order[side] = still + order[side]

        for f in result["freed"]:
            tid, side = f["transaction_id"], f["side"]
            if tid in batch_ids_set:
                continue  # already handled above with this batch's own strike
            strike = strike_of.get(tid, persisted_strike.get(tid, 0))
            side_of[tid] = side
            if strike >= 3:
                # Already had its three offers (it was the PARTNER in a match
                # another batch made, then undone). Re-queuing it would offer
                # it a fourth time — and strike 4 violates the Postgres check
                # `file_relationship_run_rows_strike`.
                run_rows_to_write.append(
                    {"transaction_id": tid, "strike": 3, "retired": True,
                     "dup_group": dup_group_of.get(tid), "sum_group": sum_group_of.get(tid)})
                continue
            order[side].insert(0, {"id": tid, "strike": strike})
            run_rows_to_write.append(
                {"transaction_id": tid, "strike": strike, "retired": False,
                 "dup_group": dup_group_of.get(tid), "sum_group": sum_group_of.get(tid)})

        if run_rows_to_write:
            repo.upsert_run_rows(case_id, rel_id, run, run_rows_to_write)

    still_unmatched = repo.unmatched(case_id, rel_id)
    retired_now = {r["transaction_id"] for r in repo.get_run_rows(case_id, rel_id, run)
                   if r.get("retired")}
    retired_counts = {"lhs": 0, "rhs": 0}
    for u in still_unmatched:
        if u["transaction_id"] in retired_now:
            retired_counts[u["side"]] += 1

    out = {"run": run, "batches": batch_n, "resumed": resuming,
           "matches_made": matches_made, "matches_undone": matches_undone,
           "flagged_ambiguous": flagged_ambiguous,
           "unmatched": _side_counts(still_unmatched), "retired": retired_counts}
    if batches_cut_short:
        out["batches_cut_short"] = batches_cut_short
    if report["truncated"] or report["capped"]:
        out["combinations"] = {"search_too_large": len(report["truncated"]),
                               "rows_with_more_sets_than_kept": len(report["capped"])}

    if interrupted is not None:
        out["interrupted"] = interrupted
        out["resume"] = (f"run {run} is still open — call start-batches again to resume it "
                         f"from where it stopped")
        return out

    out["duplicate_flags"] = _flag_unresolved_duplicates(
        repo, case_id, rel_id, params, by_id, dup_group_of, session)

    extra = []
    if report["truncated"] or report["capped"]:
        extra.append({
            "check": "combination-search", "result": "skipped",
            "note": (f"{len(report['truncated'])} row(s) searched too large to keep any set; "
                     f"{len(report['capped'])} row(s) kept only their "
                     f"{combos_mod._MAX_COMBOS_PER_ROW} simplest sets")})
    if batches_cut_short:
        extra.append({"check": "batch-budget", "result": "skipped",
                      "note": f"{batches_cut_short} batch(es) ended on their call budget"})
    gate = end_of_run_gate(store, repo, case_id, rel_id, run, extra_checks=extra)
    repo.close_run(case_id, rel_id, run, gate)
    out["gate"] = {"exit": gate["exit"]}
    return out


def _side_counts(rows: list[dict]) -> dict:
    counts = {"lhs": 0, "rhs": 0}
    for u in rows:
        counts[u["side"]] += 1
    return counts
