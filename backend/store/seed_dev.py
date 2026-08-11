"""seed_dev.py — the authored dev dataset, written straight into a tenant database.

**Only what a human authored.** One user, the organization row, two cases, and the
workbook bytes. Nothing derived: no p1 output, no p2a2 output, no transactions.
Derived data is what running the pipeline *produces*, and seeding it would let the
database disagree with the code that claims to generate it — a fixture that drifts
from its generator is worse than no fixture. To get derived rows, run the pipeline:

    python3 -c "import sys; sys.path.insert(0,'backend'); ..."   # or pipeline.db_runner

The case manifests are literals here rather than reads of `cases/<id>/case.json`.
That is the point of the seed: `cases/` is archived, and a dev fixture that depends
on the tree it replaces has not replaced it. The workbook *bytes* still come from
`input/`, which is upstream source material, not case output.

    python3 backend/store/seed_dev.py --organization organization-dev
    python3 backend/store/seed_dev.py --organization organization-dev --dry-run

Idempotent: every write is an upsert keyed by the same ids, so re-running restates
the same rows rather than duplicating them.

ONE MODELLING NOTE, deliberately not papered over
-------------------------------------------------
`organization_metadata` is a single-row table (`only_row boolean primary key`), and
`case_metadata` drops `client_id` because — per 001_init.sql — "there is one
organization per project and organization_metadata holds it". The two source
manifests disagree about the entity: chua-a is `sdn_bhd`/Malaysia, mike-a is
`individual`/United States. One tenant database can hold exactly one of those.

This seeds chua-a's values and records mike-a's in ORG_MISMATCH below rather than
inventing a blend. Faithfully modelling both means two organizations (two Neon
projects), which is what the schema is actually telling you.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[2]
sys.path.insert(0, str(REPO / "backend"))

from contracts.config import case_metadata_config  # noqa: E402
from store.provision_organization import control_dsn  # noqa: E402
from store.routing import Router  # noqa: E402

# Workbooks only. The versioned registry and tie catalogue moved to
# `backend/contracts/` — they are shipped config, not test input, and
# `contracts.config` is now the single reader of both.
INPUT = REPO / "tests" / "fixtures" / "input"
USER_ID = "usr-001"

# The demo human. `user_id` is ours and must match the `user_ref` domain
# (`usr-[0-9]{3}`), so "demo-user" is the Clerk identity, not the primary key —
# exactly the T-04 split the users table exists to preserve.
DEMO_USER = {
    "clerk_user_id": "demo-user",
    "email": "demo@example.com",
    "first_name": "Demo",
    "last_name": "User",
}

# Verbatim from the two case manifests, which are authored input, not derived output.
CASES = [
    {
        "case_id": "chua-a-2026-02",
        # `name` is its own column now (2026-08-11 adhoc migration). These two ids are
        # hand-typed slugs from before the split, when the id doubled as the label —
        # authored here rather than backfilled from `case_id` so the seed shows the shape
        # a case created through `POST /cases` has.
        "name": "Chua A — February 2026",
        "client_id": "chua-a",
        "entity_type": "sdn_bhd",
        "country": "Malaysia",
        "period": {"start": "2026-02-01", "end": "2026-02-28"},
        "mode": "accounting",
        "registry_version": "acct-1.0",
        "files": [
            "chua-a-Sales-Summary-Feb'26.xlsx",
            "chua-a-Sales-Payment-Analysis-Feb'26.xlsx",
            "chua-a-CASH-IN-HAND-REPORT-(PAV)-022026.xlsx",
            "chua-a-CREDIT-CARD-RECONCILITION-2026-CBSB.xlsx",
        ],
    },
    {
        "case_id": "mike-a-2024",
        "name": "Mike A — 2024",
        "client_id": "mike-a",
        "entity_type": "individual",
        "country": "United States",
        "period": {"start": "2024-01-01", "end": "2024-12-31"},
        "mode": "tax",
        "registry_version": "tax-1.0",
        "files": ["mike-a.xlsx"],
    },
]

# Which case's entity the single organization_metadata row represents, and what that
# costs. Read the module docstring before changing this.
ORG_SOURCE_CASE = "chua-a-2026-02"
ORG_MISMATCH = "mike-a-2024 is individual/United States — not representable alongside chua-a"

CATALOGUE_VERSION = "1.0"


def _load_env() -> None:
    """Export .env into the process. `routing.env_secret_resolver` reads os.environ,
    and the org password lives there — a seed that skips this fails on SecretMissing."""
    path = REPO / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text())


def build_case_metadata(case: dict) -> dict:
    """Manifest + registry + catalogue -> the flat `case_metadata` row.

    `measures`/`tolerance_policies`/`tie_types` are NOT in the manifest — they are
    snapshotted from the versioned config the manifest names, the same join
    `store/project.py::_project_metadata` makes. Nothing here is invented: every
    value traces to a file under `input/`.

    Note the shape difference from project.py: that writes the JsonStore *document*
    (nested `period`, a `files` list). PgStore maps keys straight to columns and
    rejects unknown ones, so this is the flat column shape — `period_start`/
    `period_end`, and no `files` (the file list is a query against `case_workbooks`,
    which is why the table dropped the column).
    """
    return {
        "case_id": case["case_id"],
        # `not null`, and deliberately no fallback to `case_id`: a seed that invents a
        # label hides the fact that a case row needs one.
        "name": case["name"],
        "mode": case["mode"],
        # The five config-derived columns, from the one loader `POST /cases` also uses.
        # Two code paths assembling the same five fields is how the shapes drift.
        **case_metadata_config(
            mode=case["mode"],
            registry_version=case["registry_version"],
            catalogue_version=CATALOGUE_VERSION,
        ),
        # Optional since the 2026-08-11 migration, and both-or-neither by constraint. The
        # authored cases below both carry one; a case that does not seeds without.
        "period_start": (case.get("period") or {}).get("start"),
        "period_end": (case.get("period") or {}).get("end"),
    }


def seed(organization_id: str, *, dry_run: bool = False) -> dict:
    _load_env()
    from pipeline.db_runner import put_workbook  # noqa: PLC0415 — needs sys.path above

    missing = [f for c in CASES for f in c["files"] if not (INPUT / f).exists()]
    if missing:
        raise FileNotFoundError(f"workbooks absent from {INPUT}: {missing}")

    report: dict = {"organization": organization_id, "user": None, "cases": {}, "dry_run": dry_run}

    if dry_run:
        for case in CASES:
            meta = build_case_metadata(case)
            report["cases"][case["case_id"]] = {
                "measures": len(meta["measures"]),
                "tie_types": len(meta["tie_types"]),
                "workbooks": [
                    {"file_id": f"file-{i:03d}", "filename": f,
                     "bytes": (INPUT / f).stat().st_size}
                    for i, f in enumerate(case["files"], start=1)
                ],
            }
        report["user"] = USER_ID
        return report

    store = Router(control_dsn()).store_for(organization_id)

    # users is Bucket 1 — a projection of an external source (Clerk), so it arrives
    # through ingest_raw and no by_entity touches it.
    store.ingest_raw("users", dict(DEMO_USER), id=USER_ID)
    report["user"] = USER_ID

    # by_entity='system', by_user_id null: organization_metadata.writable_by is
    # ('system',) and the table's constraint ties by_user_id to by_entity='human'.
    src = next(c for c in CASES if c["case_id"] == ORG_SOURCE_CASE)
    store.write("organization_metadata", {
        "organization_id": organization_id,
        "entity_type": src["entity_type"],
        "country": src["country"],
        "client_notes": [],
    }, by_entity="system")
    report["organization_metadata"] = {"from": ORG_SOURCE_CASE, "not_represented": ORG_MISMATCH}

    for case in CASES:
        cid = case["case_id"]
        # case_metadata first: case_workbooks.case_id is an FK into it.
        store.write("case_metadata", build_case_metadata(case), case_id=cid, by_entity="system")
        books = []
        for i, filename in enumerate(case["files"], start=1):
            res = put_workbook(store, INPUT / filename, case_id=cid, file_id=f"file-{i:03d}")
            books.append(res)
        report["cases"][cid] = {"workbooks": books}

    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Seed a tenant database with the authored dev dataset.")
    ap.add_argument("--organization", default="organization-dev")
    ap.add_argument("--dry-run", action="store_true",
                    help="resolve and report what would be written; touches no database")
    args = ap.parse_args(argv)

    report = seed(args.organization, dry_run=args.dry_run)
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
