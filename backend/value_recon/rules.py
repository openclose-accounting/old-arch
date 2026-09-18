"""rules.py — Phases 1–2 of `recon-crux.md`: `run-rules`, by `system`.

Every row (a real transaction, or a `sum-grouped-by` fold of several) is
lifted into one `RowView` shape before Phase 1 or 2 ever look at it, so both
phases — and the candidate search inside Phase 2 — never have to branch on
"is this a real row or a group". `RowView.fields` holds every value a
candidate check needs (amount and every `match-within-delta` field),
resolved once, up front.

**Grouping key, one refinement on the spec:** recon-crux groups rows by the
`sum-grouped-by` field alone. When that field is not also (a subset of)
`match-exactly`, two rows with the same group value but a DIFFERENT
`exact_key` could land in the same fold — e.g. grouping by `sku` while
`match-exactly` is `[sku, location]` genuinely can merge two locations. So
here the group key is `(field value, exact_key)`: every member of a fold
already agrees on `match-exactly`, which is what makes "the group's
exact_key" well-defined at all. Any `match-within-delta` field OTHER than
the grouping field is left unresolved (`None`) on a grouped row — none of
`recon-crux.md`'s three domains combine a non-date grouping field with a
separate date requirement, so this is undesigned territory, not a corner
this cuts.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field as _field
from decimal import Decimal

from . import gate as gate_mod
from . import params as params_mod


@dataclass
class RowView:
    id: str                       # a transaction_id, or "grp-NNN"
    side: str                     # "lhs" | "rhs"
    fields: dict                  # field name -> resolved value (raw, as `resolve()` gives it)
    amount: Decimal | None
    exact_key: tuple
    members: list                 # real transaction_ids this row expands to
    dup_group: str | None = None
    sum_group: str | None = None


def _to_decimal(value) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    s = str(value).strip().replace(",", "")
    if not s:
        return None
    try:
        return Decimal(s)
    except Exception:
        return None


def _date_or_month(raw):
    """A resolved value, read as either a `date` (day precision) or a
    `"YYYY-MM"` string (month precision, from a grouped row) — `None` when
    it is neither."""
    if raw is None:
        return None
    s = str(raw)
    if len(s) == 7 and s[4] == "-":
        return s
    try:
        return _dt.date.fromisoformat(s[:10])
    except ValueError:
        return None


def _dates_compatible(a_raw, b_raw, delta_range) -> bool:
    """recon-crux's "dates compare at that level" rule: if EITHER side is
    only month-resolved (a `sum-grouped-by` fold), the other is truncated to
    its month too and they must match exactly — a day delta does not apply
    to a row that no longer has a day."""
    a, b = _date_or_month(a_raw), _date_or_month(b_raw)
    if a is None or b is None:
        return False
    if isinstance(a, str) or isinstance(b, str):
        a_month = a if isinstance(a, str) else a.strftime("%Y-%m")
        b_month = b if isinstance(b, str) else b.strftime("%Y-%m")
        return a_month == b_month
    return params_mod.within(a, b, "days", delta_range)


def _fields_needed(params: dict) -> set:
    needed = set((params.get("match-within-delta") or {}).keys())
    sgb = params.get("sum-grouped-by")
    if sgb:
        needed.add(sgb["field"])
    return needed


def _row_view(txn: dict, side: str, params: dict, fields_needed: set) -> RowView:
    fields = {f: params_mod.resolve(txn, f, params) for f in fields_needed}
    return RowView(
        id=txn["transaction_id"], side=side, fields=fields,
        amount=params_mod.amount(txn, params),
        exact_key=params_mod.exact_key(txn, params),
        members=[txn["transaction_id"]],
    )


# ------------------------------------------------------------- sum-grouped-by --

def _apply_grouping(rows: list, sgb: dict, next_id: int) -> tuple[list, int]:
    """recon-crux "operation-grouping": fold rows sharing the field (at month
    level, when declared) into one row each, summed. "A side already at
    [one row per group] folds 1-to-1" — a lone member is returned as itself,
    never wrapped in a `grp-` id nobody needed."""
    field = sgb["field"]
    level = sgb.get("level")
    groups: dict[tuple, list] = {}
    out: list[RowView] = []
    for row in rows:
        raw = row.fields.get(field)
        if level == "month":
            # `_date_or_month` gives a `date` for a day-level value and a
            # "YYYY-MM" string for one already at month level — both fold to
            # "YYYY-MM". It used to slice the result directly, which raised
            # TypeError on every day-level date: the whole day -> month case
            # (`PRD.md` `V-04`). A value that is not a date at all cannot be
            # placed in a month, so it stays its own row rather than being
            # folded into a `None` bucket with every other unreadable date.
            parsed = _date_or_month(raw)
            if parsed is None:
                out.append(row)
                continue
            key_val = parsed if isinstance(parsed, str) else parsed.strftime("%Y-%m")
        else:
            key_val = raw
        groups.setdefault((key_val, row.exact_key), []).append(row)

    n = next_id
    for (key_val, exact_key), members in groups.items():
        if len(members) < 2:
            out.extend(members)
            continue
        gid = f"grp-{n:03d}"
        n += 1
        total = sum((m.amount for m in members if m.amount is not None), Decimal(0))
        fields = {k: None for k in members[0].fields}
        fields[field] = key_val
        out.append(RowView(
            id=gid, side=members[0].side, fields=fields, amount=total,
            exact_key=exact_key, members=[tid for m in members for tid in m.members],
        ))
    return out, n


# --------------------------------------------------------------------- Phase 1 --

def _mark_duplicates(rows: list, next_id: int) -> int:
    """recon-crux Phase 1: two-or-more rows on one side, same `exact_key` AND
    same amount, form a with-duplicates-group — excluded from Phase 2 (a
    with-duplicates row's amount is uninformative on its own)."""
    groups: dict[tuple, list] = {}
    for row in rows:
        groups.setdefault((row.exact_key, row.amount), []).append(row)
    n = next_id
    for key, members in groups.items():
        if len(members) < 2:
            continue
        did = f"dup-{n:03d}"
        n += 1
        for m in members:
            m.dup_group = did
    return n


# --------------------------------------------------------------------- Phase 2 --

def _within_delta_fields(a: RowView, b: RowView, wd: dict) -> bool:
    for field, spec in wd.items():
        av, bv = a.fields.get(field), b.fields.get(field)
        if spec["delta-type"] == "days":
            if not _dates_compatible(av, bv, spec["delta-range"]):
                return False
        else:
            da, db = _to_decimal(av), _to_decimal(bv)
            if da is None or db is None:
                return False
            if not params_mod.within(da, db, spec["delta-type"], spec["delta-range"]):
                return False
    return True


def _pair_key(a: RowView, b: RowView) -> tuple:
    """`(sorted lhs ids, sorted rhs ids)` — the same identity `rejected_pairs`
    and `batch_tools.make_match` use for a pair."""
    lhs, rhs = (a, b) if a.side == "lhs" else (b, a)
    return (tuple(sorted(lhs.members)), tuple(sorted(rhs.members)))


def _candidates(lhs_rows: list, rhs_rows: list, params: dict,
                rejected: frozenset = frozenset()) -> dict:
    """Every eligible row's candidate list, id -> `[RowView, ...]`. Built
    fully before anything is matched (recon-crux: "candidates are counted
    before anything is matched, so any order gives the same result").

    A pair on `rejected` is not a candidate at all — not merely skipped at
    match time — so a row whose only other candidate is a rejected one is
    still counted correctly (`PRD.md` `RUL-4`, `V-03`: Phase 2 used to
    re-create a pair the user had rejected, as a `system` match nobody would
    ever review)."""
    sac = params["sum-and-compare"]
    wd = params.get("match-within-delta") or {}
    eligible_lhs = [r for r in lhs_rows if r.dup_group is None]
    eligible_rhs = [r for r in rhs_rows if r.dup_group is None]
    cands: dict[str, list] = {r.id: [] for r in eligible_lhs + eligible_rhs}
    for a in eligible_lhs:
        if a.amount is None:
            continue
        for b in eligible_rhs:
            if a.exact_key != b.exact_key or b.amount is None:
                continue
            if not params_mod.within(a.amount, b.amount, sac["delta-type"], sac["delta-range"]):
                continue
            if not _within_delta_fields(a, b, wd):
                continue
            if rejected and _pair_key(a, b) in rejected:
                continue
            cands[a.id].append(b)
            cands[b.id].append(a)
    return cands


def _arithmetic(a: RowView, b: RowView) -> tuple[dict, str]:
    lhs_total, rhs_total = a.amount, b.amount
    delta = lhs_total - rhs_total
    reason = "exact" if delta == 0 else "rounding"
    return ({"lhs_total": float(lhs_total), "rhs_total": float(rhs_total),
            "delta": float(delta)}, reason)


def run_rules(store, repo, case_id: str, rel_id: str, *, session: str,
             failed_this_task: set) -> dict:
    """recon-crux Phases 1–2, code-only, on `rel_id`'s currently-unmatched
    rows. See the module docstring for the grouping refinement."""
    if rel_id in failed_this_task:
        return {"refused": f"{rel_id} failed earlier this task"}

    plan_ids = store.list_ids("recon_plan", case_id=case_id)
    plans = [store.read("recon_plan", case_id=case_id, id=pid) for pid in plan_ids]
    if not any(p.get("file_relationship_id") == rel_id for p in plans):
        return {"refused": f"no recon_plan entry points at {rel_id}"}

    rel = repo.get_relationship(case_id, rel_id)
    params = rel["params"]

    # A run still open is unfinished work, not a reason to start another one:
    # a second `run-rules` used to open run N+1 with `gate: None` on top of it,
    # and the task gate then failed "no finished run" on a relationship that
    # was fine (`PRD.md` `AGT-4`, `V-11`).
    runs = rel.get("runs") or []
    latest = max(runs, key=lambda r: r["run"]) if runs else None
    if latest is not None and latest.get("gate") is None:
        if latest.get("batches"):
            return {"refused": f"run {latest['run']} was interrupted during Phase 3 — "
                               f"call start-batches to resume it"}
        return {"refused": f"run {latest['run']} is still open — call start-batches to "
                           f"finish it before starting another"}

    run = repo.open_run(case_id, rel_id, session_id=session, by_entity="system",
                        params_hash=gate_mod.params_hash(params))

    unmatched = repo.unmatched(case_id, rel_id)
    all_txns = (store.read("case_all_transactions", case_id=case_id).get("records") or [])
    by_id = {t["transaction_id"]: t for t in all_txns}

    fields_needed = _fields_needed(params)
    rows_by_side: dict[str, list] = {"lhs": [], "rhs": []}
    for u in unmatched:
        txn = by_id.get(u["transaction_id"])
        if txn is None:
            continue
        rows_by_side[u["side"]].append(_row_view(txn, u["side"], params, fields_needed))

    sgb = params.get("sum-grouped-by")
    sum_groups = 0
    if sgb:
        next_id = 1
        for side in ("lhs", "rhs"):
            rows_by_side[side], next_id = _apply_grouping(rows_by_side[side], sgb, next_id)
        sum_groups = next_id - 1

    dup_groups = 0
    next_id = 1
    for side in ("lhs", "rhs"):
        next_id = _mark_duplicates(rows_by_side[side], next_id)
    dup_groups = next_id - 1

    rejected = frozenset(
        (tuple(sorted(rp["lhs"])), tuple(sorted(rp["rhs"])))
        for rp in repo.rejected_pairs(case_id, rel_id))
    cands = _candidates(rows_by_side["lhs"], rows_by_side["rhs"], params, rejected)

    matched = 0
    for a in rows_by_side["lhs"]:
        if a.dup_group is not None or len(cands.get(a.id, [])) != 1:
            continue
        b = cands[a.id][0]
        back = cands.get(b.id, [])
        if len(back) != 1 or back[0].id != a.id:
            continue
        arithmetic_done, reason = _arithmetic(a, b)
        repo.make_match(case_id, {
            "file_relationship_id": rel_id,
            "reason": reason,
            "arithmetic_done": arithmetic_done,
            "evidence": [], "confidence": None, "runner_up": None, "review": None,
            "run": run, "by_entity": "system",
            "members": (
                [{"transaction_id": tid, "side": "lhs"} for tid in a.members]
                + [{"transaction_id": tid, "side": "rhs"} for tid in b.members]
            ),
        })
        matched += 1

    run_rows: dict[str, dict] = {}
    for side in ("lhs", "rhs"):
        for row in rows_by_side[side]:
            sum_group = row.id if row.id.startswith("grp-") else None
            for tid in row.members:
                run_rows[tid] = {"transaction_id": tid, "strike": 0,
                                 "dup_group": row.dup_group, "sum_group": sum_group}
    repo.upsert_run_rows(case_id, rel_id, run, list(run_rows.values()))

    still_unmatched = repo.unmatched(case_id, rel_id)
    unmatched_counts = {"lhs": 0, "rhs": 0}
    for u in still_unmatched:
        unmatched_counts[u["side"]] += 1

    out = {"run": run, "matched": matched, "unmatched": unmatched_counts,
           "dup_groups": dup_groups, "sum_groups": sum_groups}

    # "A run is finished when every row is matched or retired, including a run
    # whose Phase 2 left nothing unmatched" (`reAct.md` § 9.7). Nothing closed
    # such a run before — only `start-batches` ever did, and the agent is told
    # not to call it when nothing is unmatched — so a perfect Phase 2 still
    # failed the task gate "no finished run" (`PRD.md` `GAT-4`).
    if not still_unmatched:
        gate = gate_mod.end_of_run_gate(store, repo, case_id, rel_id, run)
        repo.close_run(case_id, rel_id, run, gate)
        out["gate"] = {"exit": gate["exit"]}
    return out
