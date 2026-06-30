"""Part 6 — Empty assignment map.

Pure code, no AI. Enumerates every leaf in the 4_clean data and produces
an empty assignment map ready for the p2b agent to fill in:

    { "mike-a.xlsx/Income.INCOME.RENTAL INCOME": {
        "position": null, "flag": null, "set_by": null,
        "confidence": null, "note": null } }

Key format:  <file_name>/<dotted.path.to.leaf>

The p2b agent fills position / flag / set_by / confidence / note per entry.
Entries where set_by == "human" survive agent re-runs unchanged.
"""

from __future__ import annotations

_EMPTY: dict = {
    "position": None,
    "flag": None,
    "set_by": None,
    "confidence": None,
    "note": None,
}


def build_assignment(clean_data: dict, file_name: str) -> dict:
    """Return empty assignment map keyed by '<file_name>/<leaf_path>'."""
    result: dict = {}
    _walk(clean_data, "", file_name, result)
    return result


def _walk(node, path: str, file_name: str, result: dict) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            child_path = f"{path}.{key}" if path else key
            _walk(value, child_path, file_name, result)
    else:
        result[f"{file_name}/{path}"] = dict(_EMPTY)
