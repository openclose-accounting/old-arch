"""params.py — a relationship's Phase 0 block (`recon-crux.md`): read it,
check it, and turn one transaction row into the values the rules use.

`validate_params` re-validates against the SAME schema the database enforces
(`file_relationship_j_params`, pulled straight out of `001_init.sql` — never
hand-duplicated, for the same reason `store/layout.py` is the one registry
`JsonStore` and `PgStore` both dispatch on: two copies of a closed list is
exactly how they drift). That covers every allowed key and every enum value
(R-107 — closed, refused rather than coerced). What it cannot check from the
schema alone — a field actually named in `columns`, every file on both sides
mapped, a mapped header that exists on the file — is checked here, against
`files_by_side`.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import jsonschema

_INIT_SQL = (Path(__file__).resolve().parents[2] / "backend" / "store" / "migrations"
            / "organization" / "001_init.sql")

_DOMAIN_RE = re.compile(
    r"create domain (\w+) as jsonb check \(jsonb_matches_schema\(\$json\$(.*?)\$json\$",
    re.S,
)


def _load_params_schema() -> dict:
    text = _INIT_SQL.read_text()
    for name, body in _DOMAIN_RE.findall(text):
        if name == "file_relationship_j_params":
            return json.loads(body)
    raise RuntimeError(
        f"file_relationship_j_params not found in {_INIT_SQL} — has table2.md's "
        f"domain been renamed?"
    )


_PARAMS_SCHEMA = _load_params_schema()

# The fields a params block can name a `columns` entry through, besides
# `columns` itself. Each maps to how its own value names a field (or fields).
_FIELD_KEYS = ("sum-and-compare", "match-exactly", "match-within-delta",
              "match-by-name", "show-only", "sum-grouped-by")


def _referenced_fields(params: dict) -> set[str]:
    out: set[str] = set()
    sac = params.get("sum-and-compare")
    if sac:
        out.add(sac["field"])
    out.update(params.get("match-exactly") or [])
    out.update((params.get("match-within-delta") or {}).keys())
    mbn = params.get("match-by-name")
    if mbn:
        out.add(mbn["field"])
    out.update(params.get("show-only") or [])
    sgb = params.get("sum-grouped-by")
    if sgb:
        out.add(sgb["field"])
    return out


def validate_params(params: Any, files_by_side: dict[str, dict[str, list[str]]]) -> list[str]:
    """Every error found, empty when `params` is fine to build a relationship
    from. Never raises on bad input — a wrong shape is exactly what this
    reports.

    `files_by_side`: `{"lhs": {file_id: [header, ...]}, "rhs": {...}}` — one
    entry per file on that side, each holding the header names its own
    transactions actually carry (`case_all_transactions.columns` keys).
    """
    validator = jsonschema.Draft7Validator(_PARAMS_SCHEMA)
    schema_errors = sorted(validator.iter_errors(params), key=lambda e: list(map(str, e.path)))
    if schema_errors:
        # A structurally broken block can't be checked further — `columns`
        # might not even be a dict, `sum-and-compare` might have no `field`.
        # Report the schema failures and stop there, rather than raising KeyError
        # trying to inspect fields that may not exist.
        out = []
        for e in schema_errors:
            path = "/".join(str(p) for p in e.path)
            out.append(f"{path}: {e.message}" if path else e.message)
        return out

    errors: list[str] = []
    columns: dict[str, dict] = params.get("columns") or {}

    for field in sorted(_referenced_fields(params)):
        if field not in columns:
            errors.append(f"{field!r} is used in params but has no entry in columns")

    sides = {side: dict(files_by_side.get(side) or {}) for side in ("lhs", "rhs")}
    for field, mapping in columns.items():
        if not isinstance(mapping, dict):
            errors.append(f"columns[{field!r}] must map each file to a header")
            continue
        for side, files in sides.items():
            for file_id, headers in files.items():
                if file_id not in mapping:
                    errors.append(
                        f"columns[{field!r}] does not map {side} file {file_id!r}")
                    continue
                spec = mapping[file_id]
                names = spec if isinstance(spec, list) else [spec]
                available = set(headers or [])
                for h in names:
                    plain = h[1:] if isinstance(h, str) and h.startswith("-") else h
                    if plain not in available:
                        errors.append(
                            f"columns[{field!r}][{file_id!r}] names {h!r}, which is "
                            f"not a column {file_id} has")

    return errors


# ------------------------------------------------------------------ resolve --

def _to_decimal(value) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    s = str(value).strip().replace(",", "")
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def resolve(row: dict, field: str, params: dict):
    """The value `field` names on `row`, per `params["columns"][field]`.

    One header names a CELL — returned verbatim (a name field's raw text, an
    amount field's raw number, whatever the row's `columns` holds; empty is
    `None`). A list names a `Decimal` SUM: an amount split across several
    columns (`["Credit", "-Debit"]`), a leading `-` subtracting that column,
    a missing or empty entry counting as 0 rather than voiding the sum.
    """
    mapping = (params.get("columns") or {}).get(field)
    if mapping is None:
        raise KeyError(f"no columns mapping for field {field!r}")
    spec = mapping.get(row["file_id"])
    if spec is None:
        raise KeyError(f"{field!r} has no column mapping for file {row['file_id']!r}")

    # `canonical_columns` is the exact-value projection created by P1. The
    # legacy `columns` map remains for compatibility and source display, but
    # reconciliation must not make financial decisions from its float values.
    cells = row.get("canonical_columns") or row.get("columns") or {}
    if isinstance(spec, str):
        return cells.get(spec)

    total = Decimal(0)
    for header in spec:
        negative = header.startswith("-")
        name = header[1:] if negative else header
        v = _to_decimal(cells.get(name)) or Decimal(0)
        total += -v if negative else v
    return total


def amount(row: dict, params: dict) -> Decimal | None:
    """The relationship's amount field (`sum-and-compare.field`), as a
    `Decimal` regardless of whether its mapping is one header or a list."""
    field = params["sum-and-compare"]["field"]
    return _to_decimal(resolve(row, field, params))


def _date_field(params: dict) -> str | None:
    """The one `match-within-delta` field whose `delta-type` is `days` — the
    date field, per `notes/todo.md`'s TEMPORARY rule (there is at most one:
    "Phase 3 needs A date field"). `None` when the relationship has none."""
    for field, spec in (params.get("match-within-delta") or {}).items():
        if spec.get("delta-type") == "days":
            return field
    return None


def date(row: dict, params: dict) -> _dt.date | None:
    """The date field's value, parsed — an ISO string becomes a `date`,
    anything else (missing, not a date-shaped string) is `None`."""
    field = _date_field(params)
    if field is None:
        return None
    value = resolve(row, field, params)
    if not isinstance(value, str):
        return None
    try:
        return _dt.date.fromisoformat(value[:10])
    except ValueError:
        return None


# TEMPORARY(value-recon): name matching (cleaning, alias table, llm resolution
# — not designed). Until decided: a name is the mapped column's text,
# trimmed, inner whitespace collapsed, compared case-insensitively — so the
# value returned here is already lower-cased, and two names compare equal
# with a plain `==`.
def name(row: dict, params: dict) -> str | None:
    mbn = params.get("match-by-name")
    if not mbn:
        return None
    value = resolve(row, mbn["field"], params)
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value).strip())
    return text.lower() or None


def exact_key(row: dict, params: dict) -> tuple[str, ...]:
    """A tuple of `match-exactly`'s fields, each a trimmed string — the key
    two rows must share (verbatim, both sides) to be a with-duplicates
    candidate (Phase 1) or a Phase 2 candidate pair at all."""
    out = []
    for field in params.get("match-exactly") or []:
        value = resolve(row, field, params)
        out.append(str(value).strip() if value is not None else "")
    return tuple(out)


# -------------------------------------------------------------------- delta --

def within(lhs, rhs, delta_type: str, delta_range) -> bool:
    """Whether `lhs`/`rhs` are close enough under one `{delta-type,
    delta-range}` block (`file_relationship_j_params`).

    `"days"` — `lhs`/`rhs` are `date`s, `delta_range` a day count.
    `"absolute"` — `lhs`/`rhs` are `Decimal` amounts, `delta_range` the same
    unit.
    `"percent"` (D5) — `delta_range` a percentage of the LARGER absolute
    total: `|lhs - rhs| <= delta_range / 100 * max(|lhs|, |rhs|)`, not the
    smaller or either side alone.
    """
    if lhs is None or rhs is None:
        return False
    if delta_type == "days":
        return abs((lhs - rhs).days) <= delta_range
    diff = abs(lhs - rhs)
    if delta_type == "absolute":
        return diff <= Decimal(str(delta_range))
    if delta_type == "percent":
        base = max(abs(lhs), abs(rhs))
        return diff <= (Decimal(str(delta_range)) / Decimal(100)) * base
    raise ValueError(f"unknown delta-type: {delta_type!r}")


def space_bounds(params: dict, strike: int) -> tuple[int, int, int]:
    """`(nearest, days_before, days_after)` for this strike — strike 1, 2, 3
    index 0, 1, 2 of `space-nearest` / `max-days-before` / `max-days-after`
    (`reAct.md` § 9.5's `plusminus-range`)."""
    if strike not in (1, 2, 3):
        raise ValueError(f"strike must be 1, 2 or 3, got {strike!r}")
    i = strike - 1
    return (params["space-nearest"][i], params["max-days-before"][i],
            params["max-days-after"][i])
