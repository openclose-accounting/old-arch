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

from . import combos as combos_mod
from . import params as params_mod
from .batch_tools import BatchTools
from .gate import end_of_run_gate
from .prompts import BATCH_PROMPT

_MAX_BATCH_TOOL_CALLS = 40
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
        "description": "Every column of a row you have been shown this batch, not just the "
                       "declared ones.",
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
        "description": "Whether a set of ids sums to a target within sum-and-compare's "
                       "tolerance.",
        "parameters": {"type": "object", "properties": {
            "ids": {"type": "array", "items": {"type": "string"}},
            "target": {"type": "number"}}, "required": ["ids", "target"]}}},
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
    """Declared columns only (`reAct.md` § 9.4): the amount, every
    `match-exactly` field, the date field, the name (raw; `resolved` is
    always null — TEMPORARY(value-recon): name matching), every `show-only`
    field."""
    out: dict = {"amount": float(params_mod.amount(txn, params) or 0)}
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


def _run_one_batch(case_id: str, tools: BatchTools, hot: dict, *,
                   rel_id: str, run: int, batch_n: int, complete_fn) -> dict:
    """One fresh model context. Returns `{"freed", "matches_made",
    "matches_undone", "flagged_ambiguous"}`."""
    messages = [{"role": "system", "content": BATCH_PROMPT},
               {"role": "user", "content": _json.dumps(hot, default=str)}]
    freed: list[dict] = []
    counts = {"matches_made": 0, "matches_undone": 0, "flagged_ambiguous": 0}
    used = 0
    budget_hit = False

    while True:
        assistant = complete_fn(messages, _TOOLS, case_id=case_id, actor="agent_recon_batch",
                                temperature=0,
                                tags={"relationship_id": rel_id, "run": run, "batch": batch_n})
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
                result, call_freed = _dispatch(name, args, tools)
                freed.extend(call_freed)
                if name == "make-match" and "id" in result:
                    counts["matches_made"] += 1
                elif name == "undo-match" and result.get("status") == "undone":
                    counts["matches_undone"] += 1
                elif name == "flag-ambiguous" and "seq" in result:
                    counts["flagged_ambiguous"] += 1
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": _json.dumps(result, default=str)})
        if budget_hit:
            break

    return {"freed": freed, **counts}


def start_batches(store, repo, case_id: str, rel_id: str, *, by_entity: str,
                  complete_fn=None) -> dict:
    """`reAct.md` § 9.4. Refused unless the latest run has not started Phase
    3 yet, and the TEMPORARY(value-recon) no-date rule."""
    complete_fn = complete_fn or llm_client.complete_with_tools

    rel = repo.get_relationship(case_id, rel_id)
    params = rel["params"]

    runs = rel.get("runs") or []
    if not runs:
        return {"refused": "no run has been opened for this relationship — call run-rules "
                           "first"}
    latest = max(runs, key=lambda r: r["run"])
    if latest.get("batches"):
        return {"refused": f"run {latest['run']} has already started Phase 3"}
    run = latest["run"]
    existing_run_rows = repo.get_run_rows(case_id, rel_id, run)
    dup_group_of = {r["transaction_id"]: r.get("dup_group") for r in existing_run_rows}
    sum_group_of = {r["transaction_id"]: r.get("sum_group") for r in existing_run_rows}

    if params_mod._date_field(params) is None:
        # TEMPORARY(value-recon): no date field — Phase 3 needs one.
        return {"refused": "Phase 3 needs a date field; relationships without one are not "
                           "designed yet"}

    all_txns = store.read("case_all_transactions", case_id=case_id).get("records") or []
    by_id = {t["transaction_id"]: t for t in all_txns}

    unmatched = repo.unmatched(case_id, rel_id)
    rows_by_side: dict[str, list] = {"lhs": [], "rhs": []}
    for u in unmatched:
        txn = by_id.get(u["transaction_id"])
        if txn is not None:
            rows_by_side[u["side"]].append(txn)

    combos = combos_mod.prepare(rows_by_side, params)
    if combos:
        repo.add_combinations(case_id, rel_id, run, combos)

    date_field = params_mod._date_field(params)

    def _sort_key(t):
        return (params_mod.resolve(t, date_field, params) or "", t["transaction_id"])

    order: dict[str, list] = {
        side: [{"id": t["transaction_id"], "strike": 0}
              for t in sorted(rows_by_side[side], key=_sort_key)]
        for side in ("lhs", "rhs")
    }
    strike_of: dict[str, int] = {r["id"]: 0 for side in order for r in order[side]}
    side_of: dict[str, str] = {r["id"]: side for side in order for r in order[side]}
    retired_ids: set[str] = set()
    undone_this_run: set = set()

    batch_size = params["batch-size"]
    batch_n = 0
    matches_made = matches_undone = flagged_ambiguous = 0

    while order["lhs"] or order["rhs"]:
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
        batch_combos = [c for c in combos
                        if batch_ids_set & (set(c["lhs"]) | set(c["rhs"]))]
        batch_rows = [{"id": r["id"], "side": side, "strike": r["strike"]}
                     for side in ("lhs", "rhs") for r in batch_entries[side]]

        tools = BatchTools(store, repo, case_id, rel, run, batch_rows, batch_combos,
                           params, by_entity, undone_this_run, session=None)

        batch_hot = []
        for side in ("lhs", "rhs"):
            for r in batch_entries[side]:
                txn = by_id.get(r["id"])
                if txn is None:
                    continue
                entry = {"id": r["id"], "side": side, "strike": r["strike"]}
                entry.update(_row_hot(txn, params))
                batch_hot.append(entry)
        hot = {
            "batch": batch_hot,
            "params": params,
            "combinations": batch_combos,
            "case_notes": _case_notes(store, case_id, rel),
            "period": _case_period(store, case_id),
        }

        result = _run_one_batch(case_id, tools, hot, rel_id=rel_id, run=run,
                                batch_n=batch_n, complete_fn=complete_fn)
        matches_made += result["matches_made"]
        matches_undone += result["matches_undone"]
        flagged_ambiguous += result["flagged_ambiguous"]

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
                if r["strike"] >= 3:
                    retired_ids.add(r["id"])
                    run_rows_to_write.append(
                        {"transaction_id": r["id"], "strike": r["strike"], "retired": True,
                         "dup_group": dup_group_of.get(r["id"]),
                         "sum_group": sum_group_of.get(r["id"])})
                else:
                    still.append(r)
                    run_rows_to_write.append(
                        {"transaction_id": r["id"], "strike": r["strike"], "retired": False,
                         "dup_group": dup_group_of.get(r["id"]),
                         "sum_group": sum_group_of.get(r["id"])})
            order[side] = still + order[side]

        for f in result["freed"]:
            tid, side = f["transaction_id"], f["side"]
            if tid in batch_ids_set:
                continue  # already handled above with this batch's own strike
            retired_ids.discard(tid)
            strike = strike_of.get(tid, 0)
            order[side].insert(0, {"id": tid, "strike": strike})
            run_rows_to_write.append(
                {"transaction_id": tid, "strike": strike, "retired": False,
                 "dup_group": dup_group_of.get(tid), "sum_group": sum_group_of.get(tid)})

        if run_rows_to_write:
            repo.upsert_run_rows(case_id, rel_id, run, run_rows_to_write)

    gate = end_of_run_gate(store, repo, case_id, rel_id, run)
    repo.close_run(case_id, rel_id, run, gate)

    still_unmatched = repo.unmatched(case_id, rel_id)
    unmatched_counts = {"lhs": 0, "rhs": 0}
    for u in still_unmatched:
        unmatched_counts[u["side"]] += 1
    retired_counts = {"lhs": sum(1 for tid in retired_ids if side_of.get(tid) == "lhs"),
                      "rhs": sum(1 for tid in retired_ids if side_of.get(tid) == "rhs")}

    return {
        "run": run, "batches": batch_n,
        "matches_made": matches_made, "matches_undone": matches_undone,
        "flagged_ambiguous": flagged_ambiguous,
        "unmatched": unmatched_counts, "retired": retired_counts,
        "gate": {"exit": gate["exit"]},
    }
