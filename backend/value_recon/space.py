"""space.py — `plusminus-range` (`reAct.md` § 9.5) / "Space-based consideration
range" (`recon-crux.md` § 3): everything on the OTHER side a row could
plausibly pair with, at its current strike.

`space()` returns candidate DESCRIPTORS — id plus live-match status — not
full transaction records. A caller that needs a candidate's actual columns
already has another way to get them (`get-row`, T8) or already holds the
record it passed in as a candidate; duplicating that content here would be a
second copy of the row disagreeing the moment either one changes.
"""

from __future__ import annotations

import datetime as _dt
import decimal as _dec

from . import params as params_mod


def space(row: dict, strike: int, other_side_rows: list[dict], params: dict,
         live_matches: list[dict]) -> list[dict] | dict:
    """`row`'s space at `strike`: other-side rows sharing its `exact_key`
    (the wall), inside `[date - days_before, date + days_after]`, narrowed to
    the nearest `nearest` by day-distance (ties by `transaction_id`) UNIONED
    with every same-name row still inside the day bound. `{"refused": ...}`
    when `row` has no date — there is no space to compute without one.
    """
    d = params_mod.date(row, params)
    if d is None:
        return {"refused": "row has no date"}

    nearest, days_before, days_after = params_mod.space_bounds(params, strike)
    key = params_mod.exact_key(row, params)
    lo = d - _dt.timedelta(days=days_before)
    hi = d + _dt.timedelta(days=days_after)

    # The wall (recon-crux § 3): different exact_key is excluded outright,
    # never widened by strike.
    inside_wall = []
    for cand in other_side_rows:
        if params_mod.exact_key(cand, params) != key:
            continue
        cd = params_mod.date(cand, params)
        if cd is None or not (lo <= cd <= hi):
            continue
        inside_wall.append((cand, cd))

    by_distance = sorted(inside_wall,
                         key=lambda pair: (abs((pair[1] - d).days), pair[0]["transaction_id"]))
    selected = {c["transaction_id"]: c for c, _ in by_distance[:nearest]}

    row_name = params_mod.name(row, params)
    if row_name is not None:
        for cand, _cd in inside_wall:
            if params_mod.name(cand, params) == row_name:
                selected[cand["transaction_id"]] = cand

    band = params.get("space-value-band")
    if band:
        lo_mult, hi_mult = (_dec.Decimal(str(band[0])), _dec.Decimal(str(band[1])))
        row_amount = params_mod.amount(row, params)
        kept = {}
        for tid, cand in selected.items():
            cand_amount = params_mod.amount(cand, params)
            # TEMPORARY(value-recon): zero, near-zero and negative amounts —
            # space-value-band is not applied when either amount is <= 0.
            if (row_amount is None or cand_amount is None
                    or row_amount <= 0 or cand_amount <= 0):
                kept[tid] = cand
                continue
            if lo_mult * row_amount <= cand_amount <= hi_mult * row_amount:
                kept[tid] = cand
        selected = kept

    match_of: dict[str, dict] = {}
    for m in live_matches or []:
        for mem in m.get("members") or []:
            match_of[mem["transaction_id"]] = m

    out = []
    for tid in selected:
        m = match_of.get(tid)
        out.append({
            "transaction_id": tid,
            "match_id": m["id"] if m else None,
            "match_members": m.get("members") if m else None,
            "by_entity": m.get("by_entity") if m else None,
        })
    return out
