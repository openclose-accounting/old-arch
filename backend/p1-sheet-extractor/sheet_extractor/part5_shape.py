"""Part 5 — Shape extraction.

Pure code, no AI. Derives a flat shape index from the 4_clean data:

    { "Income.INCOME": ["SOCIAL SECURITY", "REAL ESTATE 1099", "RENTAL INCOME", "TOTAL"],
      "Expenses.RENTAL PROPERTY EXPENSES": ["Repairs, tools and parts", ...] }

Each key is a dotted path to a non-leaf node; the value lists its direct children.
Leaf nodes (non-dict values) appear only as list items, never as keys.

This is what the p2b agent reads to reason about structure without touching values.
"""

from __future__ import annotations


def extract_shape(clean_data: dict) -> dict:
    """Return flat { dotted_path: [child_keys] } for every non-leaf node."""
    result: dict = {}
    _walk(clean_data, "", result)
    return result


def _walk(node, path: str, result: dict) -> None:
    if not isinstance(node, dict):
        return
    children = list(node.keys())
    if path:
        result[path] = children
    for key in children:
        child_path = f"{path}.{key}" if path else key
        _walk(node[key], child_path, result)
