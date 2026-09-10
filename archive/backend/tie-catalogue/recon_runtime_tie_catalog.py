"""The deleted `recon_runtime.TIE_CATALOG` / `CROSS_TIE_CATALOG`.

Seven hand-mapped ties for one case, compiled into the application. Removed
because it was both the plan and the only executable description of it: no
case could reconcile anything the constant did not already name, and every
case got the same seven. The coordinates now ride on `recon_data.spec`,
seeded per case from a spec pack (`pipeline/recon_specs.py`).

Kept for reference only. Nothing imports this.
"""

from contracts.dispatch import Anchor, Selector, SideSpec, Tie, Transform


# ---------------------------------------------------------------- tie catalogue
# The one piece the design docs don't specify: a lookup from tie_id to its
# real Tie/TargetSpec, extracted verbatim from the old _Battery script so the
# acceptance numbers don't change. This is what makes subA_tie generic.

def _build_tie_catalog() -> dict:
    tie1 = Tie(relationship_type="cash<->cash_book",
               lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"),
                           Selector(["T"], row_start=9, row_end=36, date_column="B")),
               rhs=SideSpec(Anchor("h", "CASH COLLECTION", file_name="CIH"),
                           Selector(["E"], row_start=8, row_end=35, date_column="A")))
    tie3 = Tie(relationship_type="amex<->acquirer",
               lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"),
                           Selector(["R"], row_start=9, row_end=36, date_column="B")),
               rhs=SideSpec(Anchor("h", "MBB MERCHANT STATEMENT", file_name="CCR"),
                            Selector(["C"], row_start=675, row_end=702, date_column="A")))
    tie4 = Tie(relationship_type="card-credit",
               lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"),
                           Selector(["AL", "Z"], row_start=9, row_end=36, date_column="B"),
                           Transform(combine=["AL", "Z"])),
               rhs=SideSpec(Anchor("h", "MBB MERCHANT STATEMENT", file_name="CCR"),
                            Selector(["L"], row_start=675, row_end=702, date_column="A")),
               composite_day_match_min=0.9)
    tie5 = Tie(relationship_type="card-debit",
               lhs=SideSpec(Anchor("h", "Sheet1", file_name="SS"),
                           Selector(["AA"], row_start=9, row_end=36, date_column="B")),
               rhs=SideSpec(Anchor("h", "MBB MERCHANT STATEMENT", file_name="CCR"),
                            Selector(["F", "I"], row_start=675, row_end=702, date_column="A"),
                            Transform(combine=["F", "I"])),
               composite_day_match_min=0.9)
    return {
        "tie-001": {"kind": "ai_simple", "family": "cash <-> cash book", "tie": tie1,
                    "sheets": ["SS!Sheet1", "CIH!CASH COLLECTION"]},
        # `per_tender` carries no `Tie` for the same reason `lag` does not: it is
        # EIGHT independent day-level comparisons (one per tender column),
        # never one combined sum — `Transform(combine=[...])` would net an
        # AMEX overstatement against a CASH understatement and report a
        # tie that never happened. `recon_adapter._dispatch_per_tender`
        # reads `per_tender` directly, same as `lag` reads `lag`.
        "tie-002": {"kind": "per_tender", "family": "SS <-> SPA cross-check",
                    "sheets": ["SS!Sheet1", "SPA!Sheet1"],
                    "per_tender": {
                        "lhs": {"file": "SS", "sheet": "Sheet1",
                                "row_start": 9, "row_end": 36, "date_column": "B"},
                        "rhs": {"file": "SPA", "sheet": "Sheet1",
                                "row_start": 10, "row_end": 37, "date_column": "B"},
                        "tenders": {"AMEX": ("R", "D"), "CASH": ("T", "F"), "MASTER": ("Z", "H"),
                                    "MYDEBIT": ("AA", "J"), "ONLINETRANSFER": ("AC", "L"),
                                    "TNG": ("AH", "N"), "VISA": ("AL", "P"), "CV50": ("V", "R")},
                    }},
        "tie-003": {"kind": "ai_simple", "family": "AMEX <-> acquirer", "tie": tie3,
                    "sheets": ["SS!Sheet1", "CCR!MBB MERCHANT STATEMENT"],
                    "guidance_hint": (" Note: MBB!C703 (dated 2026-03-01) holds Feb's total, "
                                     "corroborated by SUMMARY!J16 + SPA!C38=20 — a label/date "
                                     "shift, not a real mismatch, once you find it via "
                                     "reverse_lookup or by noting the sums already agree.")},
        "tie-004": {"kind": "ai_composite_paired", "family": "card-credit <-> acquirer", "tie": tie4,
                    "pair": "tie-005", "sheets": ["SS!Sheet1", "CCR!MBB MERCHANT STATEMENT"],
                    "family_group": "card_wallet"},
        "tie-005": {"kind": "ai_composite_paired", "family": "card-debit <-> acquirer", "tie": tie5,
                    "pair": "tie-004", "sheets": ["SS!Sheet1", "CCR!MBB MERCHANT STATEMENT"],
                    "family_group": "card_wallet"},
        # `lag` carries no `Tie` because a Tie compares one aligned day to one
        # aligned day, and this rule does not: the RHS is a SUM over three
        # wallet columns at DIFFERENT day offsets. The offsets are the whole
        # mechanism, and a Selector has nowhere to put them — so the spec is
        # its own shape, read by `recon_adapter._dispatch_lag`.
        "tie-006": {"kind": "lag", "family": "TNG / wallet (SS <-> SINOPAY)",
                    "sheets": ["SS!Sheet1", "CCR!SINOPAY MERCHANT STATEMENT"],
                    "family_group": "card_wallet",
                    "lag": {
                        "lhs": {"file": "SS", "sheet": "Sheet1", "column": "AH",
                                "row_start": 9, "row_end": 36, "date_column": "B"},
                        "rhs": {"file": "CCR", "sheet": "SINOPAY MERCHANT STATEMENT",
                                "row_start": 675, "row_end": 702},
                        "components": [{"column": "F", "offset_days": 0},
                                       {"column": "C", "offset_days": 1},
                                       {"column": "O", "offset_days": 0}],
                    }},
        "tie-007": {"kind": "internal_consistency", "family": "SUMMARY internal consistency",
                    "sheets": ["CCR!SUMMARY "],
                    "targets": [("E22", "D5-D21", "SUMMARY "), ("E13", "D5-D12", "SUMMARY ")]},
    }


TIE_CATALOG = _build_tie_catalog()


# ------------------------------------------------------------- cross-tie catalogue
# `xtie-001` compares OUTCOMES of other recons, not cells — it has no `Tie`, no
# `targets`, no `lag` spec. Its members are the three families whose residuals
# can genuinely correlate (`suba_crosstie.escalation_candidates`' own
# `min_families=3` docstring: two families alone is the swap-netting
# hypothesis's job, not an escalation). Kept separate from TIE_CATALOG rather
# than merged into it — its keys are legacy TIE ids consumed by
# `db_runner.run_p3_for_case`'s `for legacy, cat in TIE_CATALOG.items()` loop,
# and an `xtie-*` entry there would be seeded as if it were a tie.

CROSS_TIE_CATALOG: dict = {
    "xtie-001": {
        "family": "cross-tie escalation (card-credit / card-debit / wallet)",
        "members": ["tie-004", "tie-005", "tie-006"],
        "min_families": 3,
    },
}
