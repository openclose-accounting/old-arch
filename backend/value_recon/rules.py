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
    for row in rows:
        raw = row.fields.get(field)
        key_val = _date_or_month(raw)[:7] if level == "month" else raw
        groups.setdefault((key_val, row.exact_key), []).append(row)

    out: list[RowView] = []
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


def _candidates(lhs_rows: list, rhs_rows: list, params: dict) -> dict:
    """Every eligible row's candidate list, id -> `[RowView, ...]`. Built
    fully before anything is matched (recon-crux: "candidates are counted
    before anything is matched, so any order gives the same result")."""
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

    run = repo.open_run(case_id, rel_id, session_id=session, by_entity="system")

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

    cands = _candidates(rows_by_side["lhs"], rows_by_side["rhs"], params)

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

    return {"run": run, "matched": matched, "unmatched": unmatched_counts,
            "dup_groups": dup_groups, "sum_groups": sum_groups}
