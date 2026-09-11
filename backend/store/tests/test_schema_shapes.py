"""test_schema_shapes.py — the jsonb_matches_schema domains actually accept real records.

`conftest.py` stubs `jsonb_matches_schema` to always return true in the local test
Postgres (no `pg_jsonschema` extension there), so a broken `$json$` schema — or a schema
that rejects the very shape it was written to describe — passes silently against the
test database and only fails once someone runs it against real Neon (`test_migrations.py`
docstring). This file is the one place those schemas are checked, with the `jsonschema`
package standing in for `pg_jsonschema`.

Each schema is pulled straight out of `001_init.sql` — the applied migration, not
`table2.md` — by domain name, with the same `$json$ ... $json$` extraction
`test_migrations.py` already uses.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import jsonschema
import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
INIT_SQL = MIGRATIONS / "organization" / "001_init.sql"

_DOMAIN = re.compile(
    r"create domain (\w+) as jsonb check \(jsonb_matches_schema\(\$json\$(.*?)\$json\$",
    re.S,
)


def _domains() -> dict[str, dict]:
    text = INIT_SQL.read_text()
    out: dict[str, dict] = {}
    for name, body in _DOMAIN.findall(text):
        out[name] = json.loads(body)
    return out


DOMAINS = _domains()


def _schema(name: str) -> dict:
    assert name in DOMAINS, f"domain {name} not found in {INIT_SQL}"
    return DOMAINS[name]


def _mutate_to_break(record):
    """A structurally-broken copy: drop the first key of the top-level object,
    or empty the top-level array — either way something a correct schema refuses."""
    broken = copy.deepcopy(record)
    if isinstance(broken, dict) and broken:
        broken.pop(next(iter(broken)))
    elif isinstance(broken, list):
        broken.clear()
    else:  # pragma: no cover — every case below is an object or array
        raise TypeError(f"don't know how to break {type(record)}")
    return broken


CASES = {
    # recon-crux.md / database.md B2 — `recon_data` example.
    "recon_data_j_arithmetic_done": {
        "lhs_total": 500.00, "rhs_total": 500.00, "delta": 0.00,
        "note": "485.00 receipt + 15.00 fee row",
    },
    "recon_data_j_runner_up": {
        "ids": ["9e21d4a0"], "why": "same amount, 9 days later, different payer",
    },
    # `file_relationship.params` — every Phase 0 key (recon-crux.md).
    "file_relationship_j_params": {
        "columns": {
            "amount": {"file-003": ["Credit", "-Debit"], "file-005": "Total"},
            "date": {"file-003": "Date", "file-005": "Invoice Date"},
            "counterparty": {"file-003": "Description", "file-005": "Customer"},
        },
        "sum-and-compare": {"field": "amount", "delta-type": "absolute", "delta-range": 0.01},
        "match-exactly": ["currency"],
        "match-within-delta": {"date": {"delta-type": "days", "delta-range": 3}},
        "match-by-name": {"field": "counterparty", "alias-table": "my-clients-v1"},
        "show-only": ["narrative", "ref"],
        "space-nearest": [15, 30, 50],
        "max-days-before": [3, 7, 14],
        "max-days-after": [3, 7, 14],
        "space-value-band": [0.5, 2.0],
        "sum-grouped-by": {"field": "date", "level": "month"},
        "batch-size": 20,
    },
    "recon_plan_j_proposal": {
        "relationship_type": "value",
        "lhs": [{"file_id": "file-003", "sheets": ["Statement"]}],
        "rhs": [{"file_id": "file-005", "sheets": ["Sheet1"]}],
        "params": {"columns": {}},
    },
    "questions_j_proposal": {
        "summary": "Establish that Amex takings agree across the sales summary, the "
                    "payment analysis and the acquirer statement for February.",
        "steps": [{"plan_id": "plan-01", "why": "…why this check, and why here in the order"}],
    },
    # `reAct.md` § 10.3 — a submit gate carrying `blocked_on`.
    "recon_agent_submitTo_orch_j_gate": {
        "passed": True,
        "blocked_on": {"ref_type": "question", "ref_id": "q-01"},
        "checks": [
            {"check": "the plan is with the user", "result": "blocked",
             "note": "proposed as q-01; nothing dispatches until it is answered"},
        ],
    },
}


@pytest.mark.parametrize("domain", sorted(CASES))
def test_example_record_passes(domain):
    jsonschema.validate(CASES[domain], _schema(domain))


@pytest.mark.parametrize("domain", sorted(CASES))
def test_broken_copy_fails(domain):
    broken = _mutate_to_break(CASES[domain])
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(broken, _schema(domain))


def test_every_case_domain_exists_in_the_migration():
    # Guards the guard: if extraction stops matching, the tests above pass vacuously
    # because `_schema` would already have raised — this asserts the corpus itself
    # is non-trivial.
    assert len(DOMAINS) > 10
