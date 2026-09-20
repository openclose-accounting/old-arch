"""Regenerate the per-organization migrations from `notes/add-orch/database-sql.md`.

`database-sql.md` is the source of truth for the per-organization schema; this script is the
only thing that turns it into applied SQL, so the two cannot drift by hand-editing.

    python3 backend/store/migrations/generate_from_table2.py

Why TWO output files and not one
--------------------------------
`create extension pg_jsonschema` must be in a **separate file** from the DDL that calls
`json_matches_schema()`. Postgres parses every statement in a multi-statement string
*before* executing any of them, so with both in one file the `create domain ... check
(json_matches_schema(...))` statements fail to parse against a catalog where the
extension does not exist yet — even though the `create extension` line sits above them.
Splitting means the runner issues two `execute()` calls, and the second one parses
against a catalog that already has the function.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
SOURCE = REPO_ROOT / "notes" / "add-orch" / "database-sql.md"
OUT_DIR = HERE / "organization"

HEADER = ("-- GENERATED from notes/add-orch/database-sql.md by "
          "backend/store/migrations/generate_from_table2.py — do not edit by hand.\n"
          "-- Edit database-sql.md and regenerate; it is the source of truth.\n\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    source, out_dir = args.source, args.out

    # The source contains Unicode punctuation in its durable comments. Use an
    # explicit encoding so regeneration behaves the same on Windows (cp1252)
    # and Unix instead of failing before it can update the generated migration.
    source_text = source.read_text(encoding="utf-8")
    blocks = re.findall(r"```sql\n(.*?)```", source_text, re.DOTALL)
    if not blocks:
        raise SystemExit(f"no ```sql blocks found in {source}")

    body = "\n\n".join(b.rstrip() for b in blocks) + "\n"

    # Pull every `create extension` line out into its own migration (see docstring).
    ext_lines, rest_lines = [], []
    for line in body.splitlines():
        (ext_lines if line.strip().lower().startswith("create extension") else rest_lines).append(line)
    if not ext_lines:
        raise SystemExit("expected at least one `create extension` line in database-sql.md")

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "000_extensions.sql").write_text(
        HEADER + "\n".join(ext_lines) + "\n", encoding="utf-8"
    )
    (out_dir / "001_init.sql").write_text(
        HEADER + "\n".join(rest_lines).lstrip("\n") + "\n", encoding="utf-8"
    )

    print(f"{len(blocks)} sql blocks from {source.name}")
    print(f"  000_extensions.sql  {len(ext_lines)} statement(s)")
    print(f"  001_init.sql        {len(rest_lines)} lines")


if __name__ == "__main__":
    main()
