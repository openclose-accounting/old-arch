"""§6 tools — the five read-only, deterministic, case-scoped lookups Sub-R
uses (p4-spec.md §6 step 2). This is the *only* way Sub-R sees values: scoped
pulls, never a bulk dump. Every call is mediated by the harness (arguments
validated against case scope before execution, logged into the transcript —
harness.py), not called directly by the agent backend.
"""

from __future__ import annotations

from typing import Optional

from . import ties as ties_mod
from .catalogue import Catalogue


class ToolError(Exception):
    """Invalid tool arguments — out of case scope, unknown id, bad spec."""


class ToolContext:
    """Everything a case's Sub-R sessions may read from, assembled once per
    case run and shared read-only across every R-n session."""

    def __init__(self, facts: list[dict], graphs: list[dict], tie_results: list[dict],
                 catalogue: Catalogue):
        self.facts_by_id = {f["transaction_id"]: f for f in facts}
        self.facts = facts
        self.graphs_by_source = {g["source_file_name"]: g for g in graphs}
        self.tie_results_by_id = {t["tie_id"]: t for t in tie_results}
        self.catalogue = catalogue


def get_tie_results(ctx: ToolContext, tie_id: str) -> dict:
    result = ctx.tie_results_by_id.get(tie_id)
    if result is None:
        raise ToolError(f"unknown tie_id {tie_id!r}")
    return result


def drill(ctx: ToolContext, transaction_id: str) -> dict:
    fact = ctx.facts_by_id.get(transaction_id)
    if fact is None:
        raise ToolError(f"transaction_id {transaction_id!r} not in this case")
    graph = ctx.graphs_by_source.get(fact["source_file_name"])
    children_ids: list[str] = []
    if graph is not None:
        for e in graph["edges"]:
            if e["parent"] == transaction_id:
                children_ids = e["children"]
                break
    children = [_fact_view(ctx.facts_by_id[c]) for c in children_ids if c in ctx.facts_by_id]
    return {"transaction_id": transaction_id, "children": children,
            "note": None if children else "leaf, no children in this file's derivation graph"}


def find_amount(ctx: ToolContext, amount: float, tolerance: float = 0.01,
                 dims_scope: Optional[dict] = None, limit: int = 20) -> dict:
    if amount is None:
        raise ToolError("amount is required")
    dims_scope = dims_scope or {}
    matches = []
    for f in ctx.facts:
        value = f.get("value")
        # `usable` is meant to already exclude non-numeric values, but the type
        # check upstream (facts.py's assemble_facts) can't fire in every case
        # (e.g. measure=null records) — check directly here too, since a bad
        # upstream fact must never crash every other fact's lookup.
        if not f.get("usable") or not isinstance(value, (int, float)) or isinstance(value, bool):
            continue
        if abs(abs(value) - abs(amount)) > tolerance:
            continue
        if any(f["dims"].get(k) != v for k, v in dims_scope.items()):
            continue
        matches.append(_fact_view(f))
        if len(matches) >= limit:
            break
    return {"amount": amount, "tolerance": tolerance, "matches": matches, "truncated": len(matches) >= limit}


def compare(ctx: ToolContext, lhs: dict, rhs: dict, align_on: list[str],
            tolerance_policy: str = "exact") -> dict:
    """Ad-hoc tie run — same executor §4 uses, one throwaway instance."""
    for side, name in ((lhs, "lhs"), (rhs, "rhs")):
        if "source_file_name" not in side or "measures" not in side:
            raise ToolError(f"{name} must include source_file_name and measures")
    try:
        ctx.catalogue.tolerance(tolerance_policy)
    except Exception as e:
        raise ToolError(str(e)) from e

    synthetic = {
        "tie_id": "adhoc", "tie_type": "adhoc",
        "lhs": {"source_file_name": lhs["source_file_name"], "measures": lhs["measures"],
                "agg": lhs.get("agg"), "period_shift_days": lhs.get("period_shift_days", 0)},
        "rhs": {"source_file_name": rhs["source_file_name"], "measures": rhs["measures"],
                "agg": rhs.get("agg"), "period_shift_days": rhs.get("period_shift_days", 0)},
        "align_on": align_on, "tolerance": {"policy": tolerance_policy}, "rationale": "ad-hoc Sub-R compare",
    }
    result = ties_mod.confirm_ties([synthetic], ctx.facts, ctx.catalogue)
    return result["ties"][0]


def get_fact(ctx: ToolContext, transaction_id: str) -> dict:
    fact = ctx.facts_by_id.get(transaction_id)
    if fact is None:
        raise ToolError(f"transaction_id {transaction_id!r} not in this case")
    return _fact_view(fact)


def _fact_view(fact: dict) -> dict:
    return {
        "transaction_id": fact["transaction_id"], "source_file_name": fact["source_file_name"],
        "source_infile_path": fact.get("source_infile_path"), "measure": fact.get("measure"),
        "dims": fact["dims"], "value": fact.get("value"), "usable": fact.get("usable"),
        "node_role": fact.get("node_role"),
    }


TOOLS = {
    "get_tie_results": get_tie_results,
    "drill": drill,
    "find_amount": find_amount,
    "compare": compare,
    "get_fact": get_fact,
}
