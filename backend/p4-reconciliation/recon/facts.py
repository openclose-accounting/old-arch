"""§1 — Fact Table Assembly (p4-spec.md §1, p4-design.md's three seam
realities). Pure code, a selection + tagging pass over p3's final
case_all_transactions.json — never a join, values never computed.

Policy for the two realities the spec doesn't name (p4-design.md):
  - `value: null` (present but empty — 1,513/4,961 on the real chua case) ->
    kept, `usable: false`, `unusable_reason: "null_value"`. Never fail-loud;
    fail-loud is reserved for non-null junk on a monetary measure.
  - out-of-period records (1,754/4,961 on chua — CC-recon's history columns)
    -> kept, `in_period` derived from case.json's period, tags read by §3/§4.
"""

from __future__ import annotations

from typing import Optional

from .models import Fact


class FactAssemblyError(Exception):
    """A non-null, non-numeric value on a monetary measure — fail loud, not a
    data-quality tag (p4-spec.md §1's rule)."""


def assemble_facts(case: dict, case_all_transactions: dict, *, registry=None) -> dict:
    """registry: optional duck-typed object with `.kind_of(measure) -> str|None`
    (p3's Registry satisfies this) — used only for the fail-loud check. None
    skips that check (facts.py has no hard dependency on p3's registry module)."""
    case_period = case.get("period") or {}
    facts: list[Fact] = []

    for r in case_all_transactions.get("records", []):
        value = r.get("value")
        flag_type = r.get("flag_type")
        measure = r.get("measure")
        dims = r.get("dims") or {}

        if value is not None and not isinstance(value, (int, float)):
            if registry is not None and measure is not None and registry.kind_of(measure) == "monetary":
                raise FactAssemblyError(
                    f"record {r.get('transaction_id')!r}: non-numeric value {value!r} "
                    f"on monetary measure {measure!r}"
                )

        usable = True
        unusable_reason = None
        if flag_type is not None:
            usable = False
            unusable_reason = f"p3_flag:{flag_type}"
        elif value is None:
            usable = False
            unusable_reason = "null_value"

        facts.append(Fact(
            transaction_id=r["transaction_id"],
            source_file_name=r["source_file_name"],
            source_tab=r.get("source_tab", ""),
            source_infile_path=r.get("source_infile_path", ""),
            measure=measure,
            dims=dims,
            pattern_id=r.get("pattern_id"),
            value=value,
            usable=usable,
            unusable_reason=unusable_reason,
            in_period=_in_period(dims, case_period),
            node_role=None,
        ))

    stats = _stats(facts)
    return {
        "case_id": case.get("case_id"),
        "facts": [f.as_dict() for f in facts],
        "stats": stats,
    }


def _in_period(dims: dict, case_period: dict) -> bool:
    period = dims.get("period")
    start, end = case_period.get("start"), case_period.get("end")
    if not period or not start or not end:
        return False
    if dims.get("grain") == "month":
        return start[:7] <= period[:7] <= end[:7]
    return start <= period <= end


def _stats(facts: list[Fact]) -> dict:
    unusable_by_reason: dict[str, int] = {}
    for f in facts:
        if not f.usable:
            unusable_by_reason[f.unusable_reason] = unusable_by_reason.get(f.unusable_reason, 0) + 1
    sources = sorted({f.source_file_name for f in facts})
    per_source_measure: dict[str, int] = {}
    for f in facts:
        if f.measure:
            key = f"{f.source_file_name}::{f.measure}"
            per_source_measure[key] = per_source_measure.get(key, 0) + 1
    return {
        "facts": len(facts),
        "unusable": sum(unusable_by_reason.values()),
        "unusable_by_reason": unusable_by_reason,
        "out_of_period": sum(1 for f in facts if not f.in_period),
        "sources": len(sources),
        "source_measure_counts": per_source_measure,
    }
