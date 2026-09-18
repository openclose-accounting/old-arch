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

**Bounded, and it degrades rather than dies** (`notes/PRD.md` `BAT-10`, `DUP-6`).
Three rules, each added after the 2026-09-17 diagnosis (`V-02`, `V-16`):

- A zero-cent amount is never a target and never a pool member. Adding 0 to a
  set does not change its sum, so every subset of zero rows "sums" to any zero
  target — `recon-crux.md` § 2.2's degenerate class, excluded outright rather
  than tolerated. 30 zero rows a side used to raise `ComboSearchTooLarge` and
  strand the whole run.
- A search that outgrows its budget drops THAT ROW's combinations and is
  reported in `truncated`; every other row is still searched. It used to raise
  out of `prepare` and take the run down with it.
- Each target row keeps at most `_MAX_COMBOS_PER_ROW` sets — fewest members
  first, then nearest in date, then by id — and reports how many it dropped.
  60 rows a side of round amounts produced 225,260 sets (13,948 for one row),
  every one of which a batch would have injected into its prompt.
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

# How many sets one target row keeps, simplest first. More than this is not
# more help to the model — it is the same few amounts in a different order —
# and `test-sum` still checks any set the model wants to propose itself.
_MAX_COMBOS_PER_ROW = 25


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
    a+b=c set kept from either side. See `prepare_with_report` for what was
    dropped and why."""
    return prepare_with_report(rows_by_side, params)["combos"]


def prepare_with_report(rows_by_side: dict[str, list[dict]], params: dict) -> dict:
    """`{"combos": [...], "truncated": {id: reason}, "capped": {id: n_dropped}}`.

    Run once per side: for each row on that side, its strike-3 space on the
    OTHER side is the pool subset sums are searched over. `truncated` names the
    rows whose search outgrew `_MAX_STATES` (no sets kept for them); `capped`
    names the rows that found more than `_MAX_COMBOS_PER_ROW` sets, and how many
    were dropped. Both are reported upward, never silent (`PRD.md` `PR-11`).
    """
    sac = params["sum-and-compare"]
    seen: set[tuple] = set()
    combos: list[dict] = []
    truncated: dict[str, str] = {}
    capped: dict[str, int] = {}

    for side, other in (("lhs", "rhs"), ("rhs", "lhs")):
        pool = rows_by_side.get(other) or []
        by_id = {r["transaction_id"]: r for r in pool}
        for t in rows_by_side.get(side) or []:
            t_amount = params_mod.amount(t, params)
            if t_amount is None:
                continue
            target = _cents(t_amount)
            if target == 0:
                continue   # zero is not a target: every zero subset would "match" it
            result = space(t, 3, pool, params, live_matches=[])
            if isinstance(result, dict):   # {"refused": "row has no date"}
                continue
            t_date = params_mod.date(t, params)

            cents_by_id: dict[str, int] = {}
            dates: dict[str, object] = {}
            for entry in result:
                cand = by_id.get(entry["transaction_id"])
                if cand is None:
                    continue
                amt = params_mod.amount(cand, params)
                if amt is None:
                    continue
                cents = _cents(amt)
                if cents == 0:
                    continue   # a zero member never changes a sum
                cents_by_id[entry["transaction_id"]] = cents
                dates[entry["transaction_id"]] = params_mod.date(cand, params)

            tol = _tolerance_cents(sac, target)
            try:
                found = _subset_sums(cents_by_id, target, tol)
            except ComboSearchTooLarge as e:
                truncated[t["transaction_id"]] = str(e)
                continue

            def _distance(ids, _t_date=t_date, _dates=dates):
                if _t_date is None:
                    return 0
                return sum(abs((_dates[i] - _t_date).days) if _dates.get(i) else 10_000
                           for i in ids)

            ranked = sorted({tuple(sorted(s)) for s in found},
                            key=lambda ids: (len(ids), _distance(ids), ids))
            if len(ranked) > _MAX_COMBOS_PER_ROW:
                capped[t["transaction_id"]] = len(ranked) - _MAX_COMBOS_PER_ROW
                ranked = ranked[:_MAX_COMBOS_PER_ROW]

            for ids in ranked:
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

    return {"combos": combos, "truncated": truncated, "capped": capped}
