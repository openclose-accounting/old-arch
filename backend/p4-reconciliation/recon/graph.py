"""§2 — Derivation Graph Builder (p4-spec.md §2, p4-design.md's commentary on
the verification gate as the whole design). Per source file: discover what
adds up to what *inside* that file. Three edge sources of descending trust —
formula (exact by definition, never gated), heuristic (label patterns +
row adjacency, gated), LLM proposer (labels only, gated, not yet wired) — all
converge on one verification gate: an edge PATTERN survives only if
arithmetic confirms it across *every* dim instance the pattern covers — one
bad day drops the whole pattern (p4-spec.md §2 step 4: "Any instance fails ->
the edge is dropped"). On success, one `Edge` is still emitted *per instance*
(each carrying its own real parent/children transaction_ids and its own
residual) rather than one edge per pattern — §5's descent needs to look up
"this specific day's parent+children", not a pattern template; the spec's own
example shows a single concrete parent id (`t-total-0201`), which only makes
sense at instance grain.

Two heuristic shapes are detected:
  - row-total: a null-measure ("clean skip") fact whose final path segment
    matches a total/balance keyword, verified against Σ(other facts in the
    same file/tab/dims row), across every day the column covers.
  - balance_roll: same-day identity cf = bf + receipts - deposits - petty
    (measure-name driven, generic to any "<family>.balance_cf" /
    "<family>.balance_bf" pair sharing a family prefix), plus the day-link
    bf[d+1] = cf[d] within the same family.

The LLM proposer (only for what these two heuristics leave `unplaced`) is
deferred — the seam (`llm=` parameter) is wired so adding it later changes no
contract (p4-design.md's build-order note: real cases have zero formulas, so
the heuristic pass is load-bearing from day one; the proposer is likely
needed sooner than "if ever").
"""

from __future__ import annotations

import datetime as _dt
from typing import Optional

from .models import Edge

_TOTAL_KEYWORDS = (
    "total", "subtotal", "grand total", "difference", "bal c/f", "bal b/f",
    "balance_cf", "balance_bf",
)
# Count-kind measures (transaction/guest counts) never belong in a monetary
# row-sum — excluded from row-total children regardless of registry access
# (graph.py has no registry dependency; this is a name-prefix heuristic, not
# a kind lookup).
_NON_MONETARY_MEASURE_PREFIXES = ("stats.",)
DEFAULT_TOLERANCE = 0.01

# One instance is (parent_fact, children_facts, signs) — signs parallels
# children_facts, +1/-1, so both "sum" (all +1) and signed roll-forward
# identities (cf = +bf +receipts -deposits -petty) share one verifier.
Instance = tuple[dict, list[dict], list[int]]


def build_graph(source_file_name: str, facts: list[dict], formula_edges: dict, *, llm=None) -> dict:
    source_facts = [f for f in facts if f["source_file_name"] == source_file_name]
    facts_by_id = {f["transaction_id"]: f for f in facts}  # cross-source, for formula parent lookup

    edges: list[Edge] = []
    rejected_edges: list[dict] = []
    candidate_ids: set[str] = set()  # every transaction_id ever considered as a parent

    # ---- 1. Formula pass — ground truth, never gated -----------------------
    for fe in formula_edges.get("edges", []):
        parent = facts_by_id.get(fe["parent"])
        if parent is None or parent["source_file_name"] != source_file_name:
            continue
        children_ids = [c for c in fe["children"] if c in facts_by_id]
        residual = 0.0
        if fe.get("op") == "sum" and children_ids:
            r = _signed_residual(parent, [facts_by_id[c] for c in children_ids], [1] * len(children_ids))
            residual = 0.0 if r == float("inf") else r
        edges.append(Edge(
            parent=fe["parent"], children=children_ids, op=fe.get("op", "other"),
            origin="formula", verified=True, residual=round(residual, 6),
        ))
        candidate_ids.add(fe["parent"])

    # ---- 2. + 3. Heuristic passes: row-total groups, balance-roll families --
    for pattern_id, instances, op in (*_row_total_patterns(source_facts),
                                       *_balance_roll_patterns(source_facts)):
        candidate_ids.update(p["transaction_id"] for p, _, _ in instances)
        _verify_pattern(instances, op=op, origin="verified_inference",
                         edges=edges, rejected_edges=rejected_edges, pattern_id=pattern_id)

    # ---- 4. LLM proposer — deferred -----------------------------------------
    if llm is not None:  # pragma: no cover - not wired yet (p4-task.md build order step 8)
        raise NotImplementedError("§2 LLM proposer not yet implemented")

    # ---- 5. Roles & roots -----------------------------------------------------
    verified_parent_ids = {e.parent for e in edges}
    child_ids: set[str] = set()
    for e in edges:
        child_ids.update(e.children)
    roots = sorted(verified_parent_ids - child_ids)

    unplaced = [
        {"transaction_id": pid, "reason": "candidate pattern never verified"}
        for pid in sorted(candidate_ids - verified_parent_ids)
    ]

    return {
        "source_file_name": source_file_name,
        "edges": [e.as_dict() for e in edges],
        "roots": roots,
        "unplaced": unplaced,
        "rejected_edges": rejected_edges,
        "node_roles": {pid: "aggregate" for pid in verified_parent_ids},
    }


def apply_node_roles(facts: list[dict], graphs: list[dict]) -> None:
    """Writes `node_role` back onto fact dicts in place — the one field §2 owns
    (p4-spec.md §1's gel check). Every fact defaults to 'leaf'; edge parents
    become 'aggregate'."""
    aggregate_ids: set[str] = set()
    for g in graphs:
        aggregate_ids.update(g.get("node_roles", {}).keys())
    for f in facts:
        f["node_role"] = "aggregate" if f["transaction_id"] in aggregate_ids else "leaf"


# ---------------------------------------------------------------------------
# Verification gate — atomic per pattern, one edge emitted per instance
# ---------------------------------------------------------------------------

def _verify_pattern(instances: list[Instance], *, op: str, origin: str, pattern_id: str,
                     edges: list[Edge], rejected_edges: list[dict]) -> None:
    checked = [(p, c, s) for p, c, s in instances if p.get("usable") and all(x.get("usable") for x in c)]
    if not checked:
        return  # every parent stays a bare candidate -> unplaced

    residuals = [(_signed_residual(p, c, s), p, c) for p, c, s in checked]
    max_residual = max(r for r, _, _ in residuals)

    if max_residual <= DEFAULT_TOLERANCE:
        for residual, parent, children in residuals:
            edges.append(Edge(
                parent=parent["transaction_id"], children=[c["transaction_id"] for c in children],
                op=op, origin=origin, verified=True, residual=round(residual, 6),
            ))
    else:
        rejected_edges.append({
            "pattern_id": pattern_id, "origin": origin, "op": op,
            "max_residual": round(max_residual, 6),
            "instances_checked": len(checked),
            "parent_ids": sorted({p["transaction_id"] for p, _, _ in checked}),
        })


def _signed_residual(parent: dict, children: list[dict], signs: list[int]) -> float:
    parent_value = parent.get("value")
    if parent_value is None:
        return float("inf")
    total = 0.0
    for child, sign in zip(children, signs):
        v = child.get("value")
        if v is None:
            return float("inf")
        total += sign * v
    return abs(total - parent_value)


# ---------------------------------------------------------------------------
# Row-total grouping
# ---------------------------------------------------------------------------

def _row_key(f: dict) -> tuple:
    dims = f["dims"]
    return (f["source_file_name"], f.get("source_tab"), dims.get("period"), dims.get("grain"), dims.get("outlet"))


def _last_segment(f: dict) -> str:
    path = f.get("source_infile_path") or ""
    return path.rsplit(".", 1)[-1]


def _is_total_label(f: dict) -> bool:
    norm = _last_segment(f).lower()
    return any(kw in norm for kw in _TOTAL_KEYWORDS)


def _is_non_monetary(f: dict) -> bool:
    measure = f.get("measure") or ""
    return any(measure.startswith(p) for p in _NON_MONETARY_MEASURE_PREFIXES)


def _pattern_key(f: dict) -> str:
    """Everything but the row's period identifies 'the same column across
    days' — the unit a verification pattern is atomic over."""
    dims = f["dims"]
    return f"{f['source_file_name']}::{f.get('source_tab')}::{dims.get('outlet')}::{_last_segment(f)}"


def _row_total_patterns(source_facts: list[dict]):
    """Yields (pattern_id, [Instance, ...], op) — one entry per distinct
    aggregate column (e.g. 'Total' across all 28 days is one pattern with 28
    instances, verified atomically)."""
    row_groups: dict[tuple, list[dict]] = {}
    for f in source_facts:
        row_groups.setdefault(_row_key(f), []).append(f)

    patterns: dict[str, list[Instance]] = {}
    for row_facts in row_groups.values():
        aggregate = next((f for f in row_facts if f.get("measure") is None and _is_total_label(f)), None)
        if aggregate is None:
            continue
        children = [f for f in row_facts
                    if f["transaction_id"] != aggregate["transaction_id"] and not _is_total_label(f)
                    and not _is_non_monetary(f)]
        if not children:
            continue
        pattern = _pattern_key(aggregate)
        patterns.setdefault(pattern, []).append((aggregate, children, [1] * len(children)))

    for pattern, instances in patterns.items():
        yield pattern, instances, "sum"


# ---------------------------------------------------------------------------
# Balance-roll families — measure-name driven, generic to any "<family>."
# prefix that carries both a "balance_cf" and "balance_bf" leaf.
# ---------------------------------------------------------------------------

def _balance_roll_patterns(source_facts: list[dict]):
    families: dict[str, dict[str, list[dict]]] = {}
    for f in source_facts:
        measure = f.get("measure")
        if not measure or "." not in measure:
            continue
        prefix, leaf = measure.rsplit(".", 1)
        families.setdefault(prefix, {}).setdefault(leaf, []).append(f)

    for prefix, leaves in families.items():
        cf_facts = leaves.get("balance_cf")
        bf_facts = leaves.get("balance_bf")
        if not cf_facts or not bf_facts:
            continue

        def key_of(f: dict) -> tuple:
            return (f["dims"].get("outlet"), f["dims"].get("period"))

        by_cf = {key_of(f): f for f in cf_facts}
        by_bf = {key_of(f): f for f in bf_facts}
        positive_leaves = [l for l in ("receipts",) if l in leaves]
        negative_leaves = [l for l in ("deposits_to_bank", "petty_cash_out") if l in leaves]
        leaf_maps = {l: {key_of(f): f for f in leaves[l]} for l in positive_leaves + negative_leaves}

        # same-day identity: cf = bf + receipts - deposits - petty_cash_out
        if positive_leaves or negative_leaves:
            same_day: list[Instance] = []
            for key, cf in by_cf.items():
                bf = by_bf.get(key)
                if bf is None:
                    continue
                children, signs, missing = [bf], [1], False
                for leaf in positive_leaves:
                    fv = leaf_maps[leaf].get(key)
                    if fv is None:
                        missing = True
                        break
                    children.append(fv)
                    signs.append(1)
                for leaf in negative_leaves:
                    if missing:
                        break
                    fv = leaf_maps[leaf].get(key)
                    if fv is None:
                        missing = True
                        break
                    children.append(fv)
                    signs.append(-1)
                if not missing:
                    same_day.append((cf, children, signs))
            if same_day:
                yield f"{prefix}::balance_roll", same_day, "balance_roll"

        # day link: bf[d+1] = cf[d]
        links: list[Instance] = []
        for key, cf in by_cf.items():
            outlet, period = key
            next_period = _next_day(period)
            if next_period is None:
                continue
            bf_next = by_bf.get((outlet, next_period))
            if bf_next is not None:
                links.append((bf_next, [cf], [1]))
        if links:
            yield f"{prefix}::balance_roll_link", links, "balance_roll_link"


def _next_day(period: Optional[str]) -> Optional[str]:
    if not period:
        return None
    try:
        d = _dt.date.fromisoformat(period)
    except ValueError:
        return None
    return (d + _dt.timedelta(days=1)).isoformat()
