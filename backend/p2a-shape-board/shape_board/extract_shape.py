"""① extract_shape — walk p1's 4_clean.json data tree, collect leaf paths, build
the label-only tree. Values are read only to know a leaf exists; they are never
carried into the returned tree.

p1's `data` tree has a fixed shape p2a must walk (p2a-design.md §Seam A):

    data[tab][table_title][row_key]            -> scalar          (bare-number leaf)
    data[tab][row_key]                          -> scalar          (promoted titleless leaf)
    data[tab][table_title][row_key][devar_name] -> scalar          (multi-de-var leaf, deferred shape)
"""

from __future__ import annotations

from typing import Optional

from .normalize import normalize_label


def extract_shape(p1_clean: dict) -> tuple[dict, list[tuple[Optional[str], str]]]:
    """Returns (tree, leaves).

    tree   — {tab: {table_title: [leaf_label, ...]}} with a bare `None` value for
             a promoted titleless leaf (the key itself is the leaf, no children).
    leaves — ordered list of (source_tab, source_infile_path) tuples, normalized.
    """
    data = p1_clean.get("data") or {}
    tree: dict = {}
    leaves: list[tuple[Optional[str], str]] = []

    for tab, tab_body in data.items():
        norm_tab = normalize_label(tab)
        tab_tree: dict = {}
        for key, val in (tab_body or {}).items():
            label = normalize_label(key)
            if isinstance(val, dict):
                tab_tree[label] = _walk_table(val, norm_tab, label, leaves)
            else:
                tab_tree[label] = None
                leaves.append((norm_tab, label))
        tree[norm_tab] = tab_tree

    return tree, leaves


def _walk_table(table: dict, norm_tab: str, table_label: str,
                 leaves: list[tuple[Optional[str], str]]) -> list[str]:
    row_labels: list[str] = []
    for row_key, leaf_val in table.items():
        row_label = normalize_label(row_key)
        if isinstance(leaf_val, dict):
            for devar_key in leaf_val:
                devar_label = normalize_label(devar_key)
                row_labels.append(f"{row_label}.{devar_label}")
                leaves.append((norm_tab, f"{table_label}.{row_label}.{devar_label}"))
        else:
            row_labels.append(row_label)
            leaves.append((norm_tab, f"{table_label}.{row_label}"))
    return row_labels
