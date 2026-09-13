"""combos.py — Phase 3 step 1 (`recon-crux.md` "operation-grouping" § 2):
pre-prepared a+b=c combinations, before agent-recon ever sees a batch.

For every unmatched row `t`, every set of 2-or-more rows on the OTHER side,
drawn from `t`'s strike-3 space, whose sum lands inside `t`'s
`sum-and-compare` tolerance of its own amount. "Code only searches
many-on-one-side against single rows on the other" (recon-crux) — this is
that search, run once from each side.

`prepare()` is pure — it returns combos, it does not store them. Storage is
`repo.add_combinations(case_id, rel_id, run, combos)`, the caller's job
(`start-batches`, T9) once it has a `run` to attach them to.
"""

from __future__ import annotations

from decimal import Decimal

from . import params as params_mod
from .space import space

# A DP over reachable sums, not permutations of the pool — but if a
# relationship's strike-3 spaces are large enough that even the DP's state
# count runs away, that is exactly "the search does not finish" the spec
# says to stop and report rather than let hang. The number is a guess at
# "large enough to notice, small enough to never hit on real data" — see
# ComboSearchTooLarge.
_MAX_STATES = 200_000


class ComboSearchTooLarge(Exception):
    """The subset-sum search exceeded its budget. `notes/todo.md` T7: "If
    the search does not finish on a real case, stop and tell the user" —
    this is that stop, as a raise rather than a hang."""


def _cents(amount: Decimal) -> int:
    return int((amount * 100).to_integral_value())


def _tolerance_cents(sac: dict, target_cents: int) -> int:
    if sac["delta-type"] == "percent":
        return round(sac["delta-range"] / 100 * abs(target_cents))
    return round(sac["delta-range"] * 100)


def _subset_sums(cents_by_id: dict[str, int], target: int, tol: int) -> list[list[str]]:
    """Every subset (size >= 2) of `cents_by_id` whose sum falls inside
    `[target - tol, target + tol]`, as whole-cent integers.

    A state is `sum_cents -> [subset, ...]` reached so far. All-positive
    pools (the normal case — several receipts summing to one deposit) prune
    any branch already past `target + tol`, since only positive amounts are
    left to add: that branch can never re-enter the window. A pool with a
    negative amount (a fee row, a credit note) disables that prune — it is
    still correct, just slower, and `_MAX_STATES` is what stops it running
    away on a pathological case.
    """
    ids = list(cents_by_id)
    all_positive = all(c >= 0 for c in cents_by_id.values())
    states: dict[int, list[tuple]] = {0: [()]}
    total_states = 1
    for cid in ids:
        c = cents_by_id[cid]
        additions: dict[int, list[tuple]] = {}
        for total, combos in states.items():
            new_total = total + c
            if all_positive and new_total > target + tol:
                continue
            for combo in combos:
                additions.setdefault(new_total, []).append(combo + (cid,))
                total_states += 1
                if total_states > _MAX_STATES:
                    raise ComboSearchTooLarge(
                        f"combination search exceeded {_MAX_STATES} states"
                    )
        for total, combos in additions.items():
            states.setdefault(total, []).extend(combos)

    out = []
    for total, combos in states.items():
        if target - tol <= total <= target + tol:
            out.extend(combo for combo in combos if len(combo) >= 2)
    return out


def prepare(rows_by_side: dict[str, list[dict]], params: dict) -> list[dict]:
    """`[{"lhs": [id, ...], "rhs": [id, ...], "total": float}, ...]` — every
    a+b=c set found from either side, deduplicated. Run once per side: for
    each row on that side, its strike-3 space on the OTHER side is the pool
    subset sums are searched over.
    """
    sac = params["sum-and-compare"]
    seen: set[tuple] = set()
    combos: list[dict] = []

    for side, other in (("lhs", "rhs"), ("rhs", "lhs")):
        pool = rows_by_side.get(other) or []
        by_id = {r["transaction_id"]: r for r in pool}
        for t in rows_by_side.get(side) or []:
            t_amount = params_mod.amount(t, params)
            if t_amount is None:
                continue
            result = space(t, 3, pool, params, live_matches=[])
            if isinstance(result, dict):   # {"refused": "row has no date"}
                continue

            cents_by_id: dict[str, int] = {}
            for entry in result:
                cand = by_id.get(entry["transaction_id"])
                if cand is None:
                    continue
                amt = params_mod.amount(cand, params)
                if amt is None:
                    continue
                cents_by_id[entry["transaction_id"]] = _cents(amt)

            target = _cents(t_amount)
            tol = _tolerance_cents(sac, target)
            for id_set in _subset_sums(cents_by_id, target, tol):
                ids = tuple(sorted(id_set))
                key = (side, t["transaction_id"], ids)
                if key in seen:
                    continue
                seen.add(key)
                total = sum((Decimal(cents_by_id[i]) for i in ids), Decimal(0)) / Decimal(100)
                other_ids = list(ids)
                combos.append({
                    "lhs": [t["transaction_id"]] if side == "lhs" else other_ids,
                    "rhs": other_ids if side == "lhs" else [t["transaction_id"]],
                    "total": float(total),
                })

    return combos
