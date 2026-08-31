"""suba_tie.py — the heuristic backend for the subA worker (design.md §7.4).
No LLM: every decision below is deterministic code standing in for the
model's judgment, exactly as `ai | openai | heuristic` backends work in the
old p4 harness. This is what lets the whole runtime be tested without a
network call.

Column/file mappings per family are case configuration (like a coverage-plan
entry's `source`/`counterpart`), not hardcoded magic numbers baked into the
diagnostic *algorithm* — the algorithm itself (composite threshold,
budget-limited reverse_lookup, swap-netting discovery, lag-rule testing,
cross-tie TAXONOMY_GAP) is generic and reusable across families.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from contracts.dispatch import Tie
from contracts.outcome import DayGridRow, Outcome
from harness import BudgetExhausted, ParkRequested

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "p3-reconciliation"))
from verifier import normalize_date, resolve_side, verify_tie  # noqa: E402

_ZERO_EPSILON = 0.01


def _day_grid_rows(result) -> list[DayGridRow]:
    """verifier.VerifyResult.day_grid() returns plain dicts; the outcome
    contract wants DayGridRow objects."""
    return [DayGridRow(day=d["day"], lhs=d["lhs"], rhs=d["rhs"]) for d in result.day_grid()]


def diagnose_simple_tie(*, tie_id: str, tie: Tie, cellstore, lhs_file: str, lhs_sheet: str,
                        lhs_row_start: int, lhs_row_end: int, lhs_date_col: str,
                        rhs_file: str, rhs_sheet: str, rhs_row_start: int, rhs_row_end: int,
                        rhs_date_col: str, narrative_extra: str = "",
                        force_verdict: str | None = None) -> Outcome:
    """Baseline exact tie: cash<->cash_book, SS<->SPA cross-check, AMEX<->
    acquirer. MATCHED if every aligned day is exact; `force_verdict` lets a
    caller mark a clean day-level match as LABEL_MISMATCH_RESOLVED /
    STRUCTURAL_MISPARSE_RESOLVED once it has independently verified the
    monthly-total corroboration those verdicts require (V2)."""
    lhs = resolve_side(cellstore, tie.lhs, lhs_row_start, lhs_row_end, file_name=lhs_file,
                       sheet_name=lhs_sheet, date_column=lhs_date_col)
    rhs = resolve_side(cellstore, tie.rhs, rhs_row_start, rhs_row_end, file_name=rhs_file,
                       sheet_name=rhs_sheet, date_column=rhs_date_col)
    result = verify_tie(tie, lhs, rhs, tie_id=tie_id)

    clean = result.mismatched == 0 and result.one_sided == 0
    # Days a declared window absorbed: the same amount arriving N days later.
    lagged = [i for i in result.instances if (i.explained_by or "").startswith("lag ")]

    if force_verdict and clean:
        verdict = force_verdict
    elif not clean:
        verdict = "GENUINE_VARIANCE"
    elif lagged:
        # Clean, but only because a window absorbed a settlement offset. Reporting
        # MATCHED here would be true in substance and misleading about what
        # happened — the books agreed six days apart, not on the day.
        verdict = "MATCHED_WITH_EXPLANATIONS"
    else:
        verdict = "MATCHED"

    # `reconciled_str`, not `match_str`: an accountant reading "26/28" means "did
    # these agree", and a day explained by a known settlement cycle did. The
    # strict same-day count stays available on the VerifyResult for anyone who
    # needs it — it is simply not the headline.
    head = result.reconciled_str()
    detail = ""
    if lagged:
        offsets = sorted({i.explained_by for i in lagged})
        detail = f", {len(lagged)} of them {' and '.join(offsets)}"

    return Outcome(
        proposal_id=tie_id, attempt=1, verdict=verdict, match=head,
        lhs_sum=result.lhs_sum, rhs_sum=result.rhs_sum,
        # A lag-paired day reconciled, so it is not a residual. Everything else
        # that is not an exact match still is — a cash-rounding difference is
        # small, not absent, and dropping it here would hide it.
        residuals=[{"day": i.day, "diff": i.diff} for i in result.instances
                   if i.status != "match" and not (i.explained_by or "").startswith("lag ")],
        explained=[{"day": i.day, "diff": i.diff, "explained_by": i.explained_by}
                   for i in lagged],
        narrative=(f"{head} reconciled at day level{detail}, "
                   f"sums {result.lhs_sum}/{result.rhs_sum}."
                  + (f" {narrative_extra}" if narrative_extra else "")),
        cell_refs=result.cell_refs(), day_grid=_day_grid_rows(result),
    )


def diagnose_composite_tie(*, tie_id: str, tie: Tie, cellstore, lhs_file: str, lhs_sheet: str,
                           lhs_row_start: int, lhs_row_end: int, lhs_date_col: str,
                           rhs_file: str, rhs_sheet: str, rhs_row_start: int, rhs_row_end: int,
                           rhs_date_col: str, sibling_diffs_by_day: dict[str, float] | None,
                           reverse_lookup_budget: int, active_hypotheses: list,
                           excluded_sheets: frozenset = frozenset()) -> Outcome:
    """Composite-threshold + swap-netting diagnosis (design.md's hardest
    mechanism, V1). `sibling_diffs_by_day` is the sibling family's OWN
    per-day diffs (read directly by whichever subA gets there first — the
    case-wide raw-access boundary, not a shared blackboard write); if a
    divergent day nets to ~zero against the sibling's diff on the same day,
    that's swap-netting, not an unexplained residual.

    `excluded_sheets` scopes reverse_lookup's corroboration (V2): a hit
    landing in a sheet that belongs to a DIFFERENT tender family whose cells
    are already accounted for by another active hypothesis (e.g. SINOPAY's
    wallet columns, already fully explained by hyp-alipay-lag) is not a new
    explanation — a bare numeric coincidence there must not be accepted."""
    lhs = resolve_side(cellstore, tie.lhs, lhs_row_start, lhs_row_end, file_name=lhs_file,
                       sheet_name=lhs_sheet, date_column=lhs_date_col)
    rhs = resolve_side(cellstore, tie.rhs, rhs_row_start, rhs_row_end, file_name=rhs_file,
                       sheet_name=rhs_sheet, date_column=rhs_date_col)
    result = verify_tie(tie, lhs, rhs, tie_id=tie_id)

    divergent = [i for i in result.instances if i.status == "mismatch"]
    explained, residuals = [], []
    lookups_used = 0

    swap_hyp = next((h for h in active_hypotheses if h.get("id") == "hyp-card-swap-netting"), None)

    for i in divergent:
        sibling_diff = (sibling_diffs_by_day or {}).get(i.day)
        if swap_hyp is not None and sibling_diff is not None and abs(i.diff + sibling_diff) <= _ZERO_EPSILON:
            explained.append({"day": i.day, "diff": i.diff, "explained_by": "hyp-card-swap-netting"})
            continue
        if lookups_used >= reverse_lookup_budget:
            # Budget exhausted before every divergent day was examined —
            # forced non-success exit (EXIT 4), never a guess.
            raise BudgetExhausted(
                partial_call_log={
                    "explained_via_hypothesis": [e["day"] for e in explained],
                    "days_not_yet_examined": [j.day for j in divergent
                                              if j.day not in [e["day"] for e in explained]
                                              and j.day not in [r["day"] for r in residuals]],
                },
                recommendation="more reverse_lookup budget, or a hint/cross-reference once a "
                              "sibling family reports")
        raw_hits = cellstore.reverse_lookup(abs(i.diff))
        lookups_used += 1
        hits = [h for h in raw_hits if h[1] not in excluded_sheets]
        if len(hits) == 1:
            explained.append({"day": i.day, "diff": i.diff, "explained_by": f"reverse_lookup:{hits[0]}"})
        elif len(hits) == 0:
            residuals.append({"day": i.day, "diff": i.diff})  # genuine_variance, no cause found
        else:
            residuals.append({"day": i.day, "diff": i.diff})  # ambiguous — correctly refused, not guessed

    if not residuals and not explained:
        return Outcome(proposal_id=tie_id, attempt=1, verdict="MATCHED",
                       match=result.reconciled_str(),
                       lhs_sum=result.lhs_sum, rhs_sum=result.rhs_sum,
                       cell_refs=result.cell_refs(), day_grid=_day_grid_rows(result))

    verdict = "MATCHED_WITH_EXPLANATIONS" if explained else "GENUINE_VARIANCE"
    return Outcome(
        proposal_id=tie_id, attempt=1, verdict=verdict,
        match=f"{result.matched + len(explained)}/{result.checked}",
        lhs_sum=result.lhs_sum, rhs_sum=result.rhs_sum,
        explained=explained, residuals=residuals,
        narrative=(f"{result.matched}/{result.checked} exact; composite pre-diagnosis score "
                  f"{result.score} (bar {tie.composite_day_match_min}); "
                  f"{len(explained)} day(s) explained, {len(residuals)} residual."),
        cell_refs=result.cell_refs(), day_grid=_day_grid_rows(result),
    )


def discover_swap_netting_hypothesis(*, tie_id: str, own_diffs_by_day: dict[str, float],
                                     sibling_diffs_by_day: dict[str, float]) -> dict | None:
    """A subA reading its OWN divergent days can discover the swap-netting
    pattern directly (design.md: 'found the pattern first, not via
    reverse_lookup — it read MBB!L's cells directly for its own divergent
    days'). Only days where THIS side actually diverges are candidates —
    a day where both sides already tie exactly nets to zero trivially and
    is not evidence of a swap. Returns a hypothesis-proposal dict if >=2
    genuinely-divergent days net to zero against the sibling's own diffs,
    else None."""
    netting_days = [day for day, diff in own_diffs_by_day.items()
                    if abs(diff) > _ZERO_EPSILON and day in sibling_diffs_by_day
                    and abs(diff + sibling_diffs_by_day[day]) <= _ZERO_EPSILON]
    if len(netting_days) < 2:
        return None
    return {
        "id": "hyp-card-swap-netting",
        "statement": ("On days where the two card families diverge by equal-and-opposite amounts, "
                     "the POS tender type was mis-keyed at the terminal; the true settlement lands "
                     "in the other MBB column."),
        "test_spec": "for day d in pool: card_credit_diff(d) + card_debit_diff(d) == 0",
        "proposed_by": tie_id,
        "support": f"{len(netting_days)}/{len(netting_days)}",
        "days": sorted(netting_days),
    }


def diagnose_lag_tie(*, tie_id: str, cellstore, lhs_file: str, lhs_sheet: str, lhs_col: str,
                     lhs_row_start: int, lhs_row_end: int, date_col: str,
                     rhs_file: str, rhs_sheet: str, rhs_row_start: int, rhs_row_end: int,
                     lag_components: list[dict]) -> tuple[dict, dict]:
    """The Alipay-lag mechanism: `lag_components` is
    `[{"column": "F", "offset_days": 0}, {"column": "C", "offset_days": 1},
      {"column": "O", "offset_days": 0}]` — the rule under test is
    `lhs(d) == sum(rhs[col](d + offset) for col, offset in lag_components)`.
    LHS and RHS live in different files/sheets with independent row
    numbering (SS's day-9-through-36 vs. CCR's SINOPAY tab, whose Feb block
    starts far into a multi-year sheet) — the two row ranges are NOT the
    same numbers and must be tracked separately. Returns
    (naive_vs_lag_match_stats, hypothesis_proposal_dict).

    `date_col` is READ now. It was in this signature from the start and the
    body never touched it, so every row came back identified only by its
    sheet row number — which the one historical caller then turned into a
    day with `f"2026-02-{row - 8:02d}"`, a literal month, year and offset
    that is wrong for any other period. Resolving the real date here also
    makes these residuals nettable against another family's: cross-family
    correlation aligns on `day`, and a row number from a different sheet does
    not align with anything.

    Every classified day lands in exactly one of three buckets:

      matched    the naive comparison (lhs vs the first component alone)
                 already agreed — no lag needed to explain it
      explained  naive disagreed but the lag rule agrees — this IS the
                 hypothesis firing, and the day carries `explained_by`
      residual   the lag rule does not close it either — a real gap
    """
    lhs_col_cells = cellstore.read_column(lhs_file, lhs_sheet, lhs_col, lhs_row_start, lhs_row_end)
    date_cells = cellstore.read_column(lhs_file, lhs_sheet, date_col, lhs_row_start, lhs_row_end)
    n = lhs_row_end - lhs_row_start + 1

    # Read every component column across the RHS window plus enough
    # lookahead for the largest offset, so a d+1 lookup at the last row
    # is available.
    max_offset = max(c["offset_days"] for c in lag_components)
    comp_cols = {c["column"]: cellstore.read_column(rhs_file, rhs_sheet, c["column"],
                                                     rhs_row_start, rhs_row_end + max_offset)
                for c in lag_components}

    naive_matched = 0
    lag_matched = 0
    residuals: list[dict] = []
    explained: list[dict] = []
    lhs_sum = 0.0
    rhs_sum = 0.0
    for i in range(n):
        lhs_v = lhs_col_cells[i]["value"] or 0
        naive_v = comp_cols[lag_components[0]["column"]][i]["value"] or 0
        naive_ok = abs(round(lhs_v - naive_v, 2)) <= _ZERO_EPSILON
        if naive_ok:
            naive_matched += 1

        rhs_v = 0.0
        for comp in lag_components:
            idx = i + comp["offset_days"]
            cell = comp_cols[comp["column"]][idx] if idx < len(comp_cols[comp["column"]]) else None
            rhs_v += (cell["value"] or 0) if cell else 0
        diff = round(lhs_v - rhs_v, 2)
        day_row = lhs_row_start + i
        # None when the row carries no parseable date. Kept as None rather
        # than guessed: a residual with a wrong day would net against the
        # wrong family's residual downstream.
        day = normalize_date(date_cells[i]["value"]) if i < len(date_cells) else None
        lhs_sum += lhs_v
        rhs_sum += rhs_v

        if abs(diff) <= _ZERO_EPSILON:
            lag_matched += 1
            if not naive_ok:
                explained.append({"day": day, "row": day_row,
                                  "diff": round(lhs_v - naive_v, 2),
                                  "explained_by": "hyp-alipay-lag"})
        else:
            residuals.append({"day": day, "row": day_row, "diff": diff})

    hyp = {
        "id": "hyp-alipay-lag",
        "statement": ("POS sales rung under this tender on a given day settle partly same-day and "
                     "partly one day later in a related wallet column (processing lag); a smaller "
                     "residual settles same-day via a third wallet."),
        "test_spec": f"lhs(d) == sum(rhs[col](d+offset) for col,offset in {lag_components})",
        "proposed_by": tie_id,
        "support": f"{lag_matched}/{n}",
        "days": [e["day"] for e in explained if e["day"]],
    }
    outcome_stats = {"naive_matched": naive_matched, "lag_matched": lag_matched, "n": n,
                     "residuals": residuals, "explained": explained,
                     "lhs_sum": round(lhs_sum, 2), "rhs_sum": round(rhs_sum, 2)}
    return outcome_stats, hyp


def diagnose_cross_tie(*, tie_id: str, residual_days: list[dict], cellstore) -> Outcome:
    """The mandatory cross-tie stage (Phase 5's real job; wired here since
    Phase 3's acceptance fixture needs the escalation to actually run).
    Sweeps reverse_lookup on the combined day totals; zero in-scope
    unaccounted hits -> TAXONOMY_GAP with a scoped client question."""
    combined = {}
    for r in residual_days:
        combined.setdefault(r["day"], 0.0)
        combined[r["day"]] += r["diff"]

    hits_found = []
    for day, total in combined.items():
        hits = cellstore.reverse_lookup(abs(total))
        if hits:
            hits_found.append((day, hits))

    if hits_found:
        return Outcome(proposal_id=tie_id, attempt=1, verdict="GENUINE_VARIANCE",
                       residuals=[{"day": d, "diff": combined[d]} for d in combined],
                       narrative=f"reverse_lookup found candidate hits for {len(hits_found)} day(s); "
                                f"not auto-attributed without corroboration.")

    days_str = " / ".join(f"{d} (+{abs(v):,.2f})" for d, v in sorted(combined.items()))
    return Outcome(
        proposal_id=tie_id, attempt=1, verdict="TAXONOMY_GAP",
        residuals=[{"day": d, "diff": v} for d, v in combined.items()],
        scoped_question=(f"On {days_str}, merchant-terminal settlements exceed everything the POS "
                         f"itself recorded across every known tender. Were there takings on those "
                         f"days not rung through this POS?"),
    )
