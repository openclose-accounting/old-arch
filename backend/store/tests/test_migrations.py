"""test_migrations.py — the migrations' embedded JSON Schemas are JSON.

Every `jsonb_matches_schema($json$ … $json$, value)` domain carries its schema
as a dollar-quoted string, and Postgres parses that string as JSON when the
domain is created. Anything that isn't JSON in there — a `--` comment dropped
beside a property, which reads like SQL but is inside the quotes — fails
`001_init.sql` for every NEW organization, while every existing one (migrated
by an adhoc file instead) keeps working. That is exactly how it shipped once:
provisioning failed at step 2 for weeks with nothing else noticing.

No database needed: this is the one property of the file that can be checked
without Postgres, and the one that cost the most when it broke.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
FILES = sorted(MIGRATIONS.glob("organization/*.sql")) + sorted(MIGRATIONS.glob("adhoc/*.sql"))

_SCHEMA = re.compile(r"\$json\$(.*?)\$json\$", re.S)


def _schemas(path: Path):
    text = path.read_text()
    for m in _SCHEMA.finditer(text):
        yield text[: m.start()].count("\n") + 1, m.group(1)


@pytest.mark.parametrize("path", FILES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_every_embedded_json_schema_parses(path):
    for line, body in _schemas(path):
        try:
            json.loads(body)
        except json.JSONDecodeError as e:
            pytest.fail(f"{path.name}:{line + e.lineno - 1}: $json$ block is not JSON ({e.msg})")


def test_the_init_migration_has_schemas_to_check():
    """Guard the guard: if the pattern stops matching, the test above passes
    vacuously."""
    assert sum(1 for _ in _schemas(MIGRATIONS / "organization" / "001_init.sql")) > 10
