"""recon_repo.py — the one place that reads and writes relationships, runs and
matches, atomically (D2).

The generic `Store.write()` writes one artifact at a time; a match is always a
`recon_data` row *plus* its `recon_data_members` rows, written together or not
at all, and a run is a sequence of appends (`file_relationship_runs`,
`file_relationship_run_rows`, `file_relationship_run_combinations`) that must
never leave the relationship half-updated. Neither adapter's generic `write`/
`append` can express that, so this module owns the tables `layout.py`
deliberately does not register (see its own comment on that): `recon_repo` is
their only writer.

Two implementations, one `ReconRepo` Protocol, so `value_recon/` code never
branches on which store it is running against:

- `PgReconRepo(pool)` — plain SQL, real transactions (`conn.transaction()`).
- `JsonReconRepo(root)` — **one JSON document per relationship**, at the path
  `layout.spec_for("file_relationship")` already names
  (`b2-derived/file_relationship/{id}.json`), holding the definition plus
  `runs`, `run_rows`, `combinations`, `matches` (each with its `members`),
  `rejected_pairs` and `ambiguous_flags`. It wraps a private `JsonStore` over
  the same root purely to reuse its file locking (`_lock_for`) and its atomic
  write (`_atomic_write`) — nothing else in the app touches these documents
  through that `JsonStore`, and it is never the one callers pass to `write()`.

  Locking is **case-wide**, not per-relationship-document. `recon-NNN` is
  minted next-after-the-max **on the case** (`recon_data` has no per-
  relationship sequence of its own — see `make_match`), which means minting
  one requires scanning every relationship's document in the case; a lock
  scoped to a single document cannot make that scan-then-write atomic against
  a sibling relationship's writer. One coarser lock, held for every mutating
  call here, is what `recon_repo` promises "atomically" instead.
"""

from __future__ import annotations

import datetime as _dt
import json as _json
import threading
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import psycopg
from psycopg.rows import dict_row

from .json_store import JsonStore
from .layout import spec_for
from .pg_store import PgStore, _jsonb, _now as _pg_now
from .port import NotFound, StoreError


class AlreadyMatched(StoreError):
    """A `make_match` named a transaction already in a live match on this
    relationship. Raised, never coerced — the caller (`batch_tools.undo-match`
    refusal, or a human) decides what to do about it."""

    def __init__(self, transaction_ids: list[str]):
        self.transaction_ids = list(transaction_ids)
        super().__init__(
            f"already in a live match on this relationship: "
            f"{', '.join(self.transaction_ids)}"
        )


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")


@runtime_checkable
class ReconRepo(Protocol):
    """The value pipeline's one door onto Bucket 2's relationship tables. See
    the T2 method table in `notes/todo.md` — this is its typed shape."""

    def create_relationship(self, case_id: str, rel: dict) -> str: ...

    def approve_plan(self, case_id: str, plan_id: str, rel: dict,
                     user_id: str | None = None) -> str: ...

    def get_relationship(self, case_id: str, id: str) -> dict: ...

    def list_relationships(self, case_id: str) -> list[dict]: ...

    def open_run(self, case_id: str, rel_id: str, *, session_id: str,
                 by_entity: str) -> int: ...

    def set_batches(self, case_id: str, rel_id: str, run: int, n: int) -> None: ...

    def close_run(self, case_id: str, rel_id: str, run: int,
                  gate: dict | None) -> None: ...

    def upsert_run_rows(self, case_id: str, rel_id: str, run: int,
                        rows: list[dict]) -> None: ...

    def get_run_rows(self, case_id: str, rel_id: str, run: int) -> list[dict]: ...

    def add_combinations(self, case_id: str, rel_id: str, run: int,
                         combos: list[dict]) -> None: ...

    def make_match(self, case_id: str, match: dict) -> str: ...

    def get_match(self, case_id: str, match_id: str) -> dict: ...

    def undo_match(self, case_id: str, match_id: str) -> None: ...

    def accept_match(self, case_id: str, match_id: str, user_id: str) -> None: ...

    def reject_match(self, case_id: str, match_id: str, user_id: str) -> None: ...

    def flag_ambiguous(self, case_id: str, rel_id: str, ids: list[str], note: str,
                       by_entity: str) -> int: ...

    def resolve_flag(self, case_id: str, rel_id: str, seq: int) -> None: ...

    def ambiguous_flags(self, case_id: str, rel_id: str) -> list[dict]: ...

    def live_matches(self, case_id: str, rel_id: str) -> list[dict]: ...

    def unmatched(self, case_id: str, rel_id: str) -> list[dict]: ...

    def rejected_pairs(self, case_id: str, rel_id: str) -> list[dict]: ...

    def report(self, case_id: str) -> dict: ...


# --------------------------------------------------------------- Postgres --


class PgReconRepo:
    """`ReconRepo` over one organization's Postgres project. Each method below
    runs in ONE `conn.transaction()` — see the module docstring."""

    def __init__(self, pool):
        self._pool = pool

    # ---- id minting --------------------------------------------------

    @staticmethod
    def _next_ref(conn, table: str, case_id: str, prefix: str) -> str:
        """`prefix-NNN`, next after the max on the case. Not an identity
        column: both `relationship-NNN` and `recon-NNN` are text refs matched
        by a domain regex (`table2.md`), so the numbering lives here, inside
        the same transaction as the row it names."""
        n = conn.execute(
            "select coalesce(max(substring(id from char_length(%s) + 1)::int), 0) + 1 "
            f"from {table} where case_id = %s",
            (prefix, case_id),
        ).fetchone()[0]
        return f"{prefix}{n:03d}"

    # ---- relationships -------------------------------------------------

    @staticmethod
    def _insert_relationship_row(conn, case_id: str, rel_id: str, rel: dict) -> None:
        conn.execute(
            "insert into file_relationship "
            "(case_id, id, relationship_type, lhs, rhs, params, "
            " created_at, by_entity, by_user_id) "
            "values (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (case_id, rel_id, rel["relationship_type"], _jsonb(rel["lhs"]),
             _jsonb(rel["rhs"]), _jsonb(rel["params"]), _pg_now(),
             rel.get("by_entity", "system"), rel.get("by_user_id")),
        )

    def create_relationship(self, case_id: str, rel: dict) -> str:
        with self._pool.connection() as conn:
            with conn.transaction():
                rel_id = self._next_ref(conn, "file_relationship", case_id, "relationship-")
                self._insert_relationship_row(conn, case_id, rel_id, rel)
        return rel_id

    def approve_plan(self, case_id: str, plan_id: str, rel: dict,
                     user_id: str | None = None) -> str:
        """T5's approval step, as ONE transaction: mint the relationship,
        insert it, and flip the `recon_plan` entry that proposed it over to
        `confirmed` in the same breath — never two separate writes an
        observer could catch half-done."""
        with self._pool.connection() as conn:
            with conn.transaction():
                rel_id = self._next_ref(conn, "file_relationship", case_id, "relationship-")
                self._insert_relationship_row(conn, case_id, rel_id, rel)
                cur = conn.execute(
                    "update recon_plan set file_relationship_id = %s, proposal = null, "
                    "  phase = 'confirmed' "
                    "where case_id = %s and id = %s",
                    (rel_id, case_id, plan_id),
                )
                if cur.rowcount == 0:
                    raise NotFound(f"recon_plan {plan_id} not found")
        return rel_id

    def get_relationship(self, case_id: str, id: str) -> dict:
        with self._pool.connection() as conn:
            row = conn.cursor(row_factory=dict_row).execute(
                "select * from file_relationship where case_id = %s and id = %s",
                (case_id, id),
            ).fetchone()
            if row is None:
                raise NotFound(f"file_relationship {id} not found")
            runs = conn.cursor(row_factory=dict_row).execute(
                "select run, created_at, session_id, by_entity, batches, gate, "
                "       partial_call_log "
                "from file_relationship_runs "
                "where case_id = %s and file_relationship_id = %s order by run",
                (case_id, id),
            ).fetchall()
        row["runs"] = runs
        return row

    def list_relationships(self, case_id: str) -> list[dict]:
        with self._pool.connection() as conn:
            rows = conn.cursor(row_factory=dict_row).execute(
                "select * from file_relationship where case_id = %s order by id",
                (case_id,),
            ).fetchall()
            runs = conn.cursor(row_factory=dict_row).execute(
                "select * from file_relationship_runs "
                "where case_id = %s order by file_relationship_id, run",
                (case_id,),
            ).fetchall()
        by_rel: dict[str, list[dict]] = {}
        for r in runs:
            by_rel.setdefault(r["file_relationship_id"], []).append({
                "run": r["run"], "created_at": r["created_at"],
                "session_id": r["session_id"], "by_entity": r["by_entity"],
                "batches": r["batches"], "gate": r["gate"],
                "partial_call_log": r["partial_call_log"],
            })
        for row in rows:
            row["runs"] = by_rel.get(row["id"], [])
        return rows

    # ---- runs ------------------------------------------------------------

    def open_run(self, case_id: str, rel_id: str, *, session_id: str,
                 by_entity: str) -> int:
        with self._pool.connection() as conn:
            with conn.transaction():
                run = conn.execute(
                    "select coalesce(max(run), 0) + 1 from file_relationship_runs "
                    "where case_id = %s and file_relationship_id = %s",
                    (case_id, rel_id),
                ).fetchone()[0]
                conn.execute(
                    "insert into file_relationship_runs "
                    "(case_id, file_relationship_id, run, created_at, session_id, "
                    " by_entity, batches, gate) "
                    "values (%s,%s,%s,%s,%s,%s,0,null)",
                    (case_id, rel_id, run, _pg_now(), session_id, by_entity),
                )
        return run

    def set_batches(self, case_id: str, rel_id: str, run: int, n: int) -> None:
        with self._pool.connection() as conn:
            cur = conn.execute(
                "update file_relationship_runs set batches = %s "
                "where case_id = %s and file_relationship_id = %s and run = %s",
                (n, case_id, rel_id, run),
            )
            if cur.rowcount == 0:
                raise NotFound(f"run {run} not found on {rel_id}")

    def close_run(self, case_id: str, rel_id: str, run: int, gate: dict | None) -> None:
        with self._pool.connection() as conn:
            cur = conn.execute(
                "update file_relationship_runs set gate = %s "
                "where case_id = %s and file_relationship_id = %s and run = %s",
                (_jsonb(gate) if gate is not None else None, case_id, rel_id, run),
            )
            if cur.rowcount == 0:
                raise NotFound(f"run {run} not found on {rel_id}")

    def upsert_run_rows(self, case_id: str, rel_id: str, run: int,
                        rows: list[dict]) -> None:
        with self._pool.connection() as conn:
            with conn.transaction():
                for r in rows:
                    conn.execute(
                        "insert into file_relationship_run_rows "
                        "(case_id, file_relationship_id, run, transaction_id, "
                        " strike, retired, dup_group, sum_group) "
                        "values (%s,%s,%s,%s,%s,%s,%s,%s) "
                        "on conflict (case_id, file_relationship_id, run, transaction_id) "
                        "do update set strike = excluded.strike, "
                        "  retired = excluded.retired, dup_group = excluded.dup_group, "
                        "  sum_group = excluded.sum_group",
                        (case_id, rel_id, run, r["transaction_id"], r.get("strike", 0),
                         r.get("retired", False), r.get("dup_group"), r.get("sum_group")),
                    )

    def get_run_rows(self, case_id: str, rel_id: str, run: int) -> list[dict]:
        with self._pool.connection() as conn:
            return conn.cursor(row_factory=dict_row).execute(
                "select transaction_id, strike, retired, dup_group, sum_group "
                "from file_relationship_run_rows "
                "where case_id = %s and file_relationship_id = %s and run = %s",
                (case_id, rel_id, run),
            ).fetchall()

    def add_combinations(self, case_id: str, rel_id: str, run: int,
                         combos: list[dict]) -> None:
        with self._pool.connection() as conn:
            with conn.transaction():
                start = conn.execute(
                    "select coalesce(max(combination_id), 0) "
                    "from file_relationship_run_combinations "
                    "where case_id = %s and file_relationship_id = %s and run = %s",
                    (case_id, rel_id, run),
                ).fetchone()[0]
                for i, c in enumerate(combos, start=1):
                    conn.execute(
                        "insert into file_relationship_run_combinations "
                        "(case_id, file_relationship_id, run, combination_id, "
                        " lhs, rhs, total) "
                        "values (%s,%s,%s,%s,%s,%s,%s)",
                        (case_id, rel_id, run, start + i, c["lhs"], c["rhs"], c["total"]),
                    )

    # ---- matches -----------------------------------------------------

    def make_match(self, case_id: str, match: dict) -> str:
        rel_id = match["file_relationship_id"]
        txn_ids = [m["transaction_id"] for m in match["members"]]
        with self._pool.connection() as conn:
            try:
                with conn.transaction():
                    already = conn.execute(
                        "select transaction_id from recon_data_members "
                        "where case_id = %s and file_relationship_id = %s "
                        "  and live and transaction_id = any(%s)",
                        (case_id, rel_id, txn_ids),
                    ).fetchall()
                    if already:
                        raise AlreadyMatched([r[0] for r in already])

                    match_id = self._next_ref(conn, "recon_data", case_id, "recon-")
                    runner_up = match.get("runner_up")
                    conn.execute(
                        "insert into recon_data "
                        "(case_id, id, file_relationship_id, status, reason, "
                        " arithmetic_done, evidence, confidence, runner_up, review, "
                        " run, created_at, by_entity, by_user_id) "
                        "values (%s,%s,%s,'live',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (case_id, match_id, rel_id, match["reason"],
                         _jsonb(match["arithmetic_done"]), match.get("evidence", []),
                         match.get("confidence"),
                         _jsonb(runner_up) if runner_up is not None else None,
                         match.get("review"), match.get("run"), _pg_now(),
                         match["by_entity"], match.get("by_user_id")),
                    )
                    for m in match["members"]:
                        conn.execute(
                            "insert into recon_data_members "
                            "(case_id, recon_id, file_relationship_id, transaction_id, "
                            " side, live) "
                            "values (%s,%s,%s,%s,%s,true)",
                            (case_id, match_id, rel_id, m["transaction_id"], m["side"]),
                        )
            except psycopg.errors.UniqueViolation:
                # The race the pre-check above cannot close: two writers pass
                # it and both try to insert. The partial unique index is the
                # actual guarantee; this is just translating its error.
                raise AlreadyMatched(txn_ids) from None
        return match_id

    def get_match(self, case_id: str, match_id: str) -> dict:
        with self._pool.connection() as conn:
            row = conn.cursor(row_factory=dict_row).execute(
                "select * from recon_data where case_id = %s and id = %s",
                (case_id, match_id),
            ).fetchone()
            if row is None:
                raise NotFound(f"recon_data {match_id} not found")
            row["members"] = conn.cursor(row_factory=dict_row).execute(
                "select transaction_id, side, live from recon_data_members "
                "where case_id = %s and recon_id = %s", (case_id, match_id),
            ).fetchall()
        return row

    def undo_match(self, case_id: str, match_id: str) -> None:
        with self._pool.connection() as conn:
            with conn.transaction():
                cur = conn.execute(
                    "update recon_data set status = 'undone' "
                    "where case_id = %s and id = %s", (case_id, match_id))
                if cur.rowcount == 0:
                    raise NotFound(f"recon_data {match_id} not found")
                conn.execute(
                    "update recon_data_members set live = false "
                    "where case_id = %s and recon_id = %s", (case_id, match_id))

    def accept_match(self, case_id: str, match_id: str, user_id: str) -> None:
        with self._pool.connection() as conn:
            cur = conn.execute(
                "update recon_data set review = 'accepted', reviewed_by_user_id = %s "
                "where case_id = %s and id = %s", (user_id, case_id, match_id))
            if cur.rowcount == 0:
                raise NotFound(f"recon_data {match_id} not found")

    def reject_match(self, case_id: str, match_id: str, user_id: str) -> None:
        with self._pool.connection() as conn:
            with conn.transaction():
                members = conn.cursor(row_factory=dict_row).execute(
                    "select file_relationship_id, transaction_id, side "
                    "from recon_data_members where case_id = %s and recon_id = %s",
                    (case_id, match_id),
                ).fetchall()
                if not members:
                    raise NotFound(f"recon_data {match_id} not found")
                rel_id = members[0]["file_relationship_id"]
                lhs = [m["transaction_id"] for m in members if m["side"] == "lhs"]
                rhs = [m["transaction_id"] for m in members if m["side"] == "rhs"]
                conn.execute(
                    "delete from recon_data where case_id = %s and id = %s",
                    (case_id, match_id))
                conn.execute(
                    "insert into rejected_pairs "
                    "(case_id, file_relationship_id, lhs, rhs, created_at, "
                    " by_entity, by_user_id) "
                    "values (%s,%s,%s,%s,%s,'human',%s)",
                    (case_id, rel_id, lhs, rhs, _pg_now(), user_id))

    def flag_ambiguous(self, case_id: str, rel_id: str, ids: list[str], note: str,
                       by_entity: str) -> int:
        with self._pool.connection() as conn:
            return conn.execute(
                "insert into ambiguous_flags "
                "(case_id, file_relationship_id, transaction_ids, note, created_at, "
                " by_entity, by_user_id) "
                "values (%s,%s,%s,%s,%s,%s,null) returning seq",
                (case_id, rel_id, ids, note, _pg_now(), by_entity),
            ).fetchone()[0]

    def resolve_flag(self, case_id: str, rel_id: str, seq: int) -> None:
        with self._pool.connection() as conn:
            cur = conn.execute(
                "delete from ambiguous_flags "
                "where case_id = %s and file_relationship_id = %s and seq = %s",
                (case_id, rel_id, seq))
            if cur.rowcount == 0:
                raise NotFound(f"ambiguous flag {seq} not found on {rel_id}")

    def ambiguous_flags(self, case_id: str, rel_id: str) -> list[dict]:
        with self._pool.connection() as conn:
            return conn.cursor(row_factory=dict_row).execute(
                "select * from ambiguous_flags "
                "where case_id = %s and file_relationship_id = %s order by seq",
                (case_id, rel_id),
            ).fetchall()

    # ---- reads used by the batch loop and the review UI --------------

    def live_matches(self, case_id: str, rel_id: str) -> list[dict]:
        with self._pool.connection() as conn:
            matches = conn.cursor(row_factory=dict_row).execute(
                "select * from recon_data "
                "where case_id = %s and file_relationship_id = %s and status = 'live' "
                "order by id",
                (case_id, rel_id),
            ).fetchall()
            members = conn.cursor(row_factory=dict_row).execute(
                "select recon_id, transaction_id, side from recon_data_members "
                "where case_id = %s and file_relationship_id = %s and live",
                (case_id, rel_id),
            ).fetchall()
        by_match: dict[str, list[dict]] = {}
        for m in members:
            by_match.setdefault(m["recon_id"], []).append(
                {"transaction_id": m["transaction_id"], "side": m["side"]})
        for match in matches:
            match["members"] = by_match.get(match["id"], [])
        return matches

    def unmatched(self, case_id: str, rel_id: str) -> list[dict]:
        with self._pool.connection() as conn:
            return conn.cursor(row_factory=dict_row).execute(
                "select side, transaction_id from file_relationship_unmatched "
                "where case_id = %s and file_relationship_id = %s "
                "order by side, transaction_id",
                (case_id, rel_id),
            ).fetchall()

    def rejected_pairs(self, case_id: str, rel_id: str) -> list[dict]:
        with self._pool.connection() as conn:
            return conn.cursor(row_factory=dict_row).execute(
                "select * from rejected_pairs "
                "where case_id = %s and file_relationship_id = %s order by seq",
                (case_id, rel_id),
            ).fetchall()

    def report(self, case_id: str) -> dict:
        with self._pool.connection() as conn:
            row = conn.cursor(row_factory=dict_row).execute(
                "select * from file_relationship_report where case_id = %s",
                (case_id,),
            ).fetchone()
        return row or {"case_id": case_id, "relationships": []}


# ------------------------------------------------------------------- JSON --


class JsonReconRepo:
    """`ReconRepo` over `JsonStore`'s file tree — one document per
    relationship. See the module docstring for the shape and the locking."""

    def __init__(self, root: Path | str):
        # Private to this repo: reused only for its path helpers, its file
        # lock registry (`_lock_for`) and its atomic write (`_atomic_write`).
        # Nothing else ever calls `.write()`/`.read()` on it for these paths.
        self._store = JsonStore(root)

    # ---- paths and the document ---------------------------------------

    def _dir(self, case_id: str) -> Path:
        head, _, _ = spec_for("file_relationship").path.partition("{id}")
        return self._store._case_root(case_id) / head

    def _doc_path(self, case_id: str, rel_id: str) -> Path:
        return self._dir(case_id) / f"{rel_id}.json"

    def _case_lock(self, case_id: str) -> threading.Lock:
        # A virtual path — no file is ever created here. It exists only as a
        # key into `JsonStore`'s lock registry; see the module docstring for
        # why this is case-wide rather than per-document.
        return self._store._lock_for(self._dir(case_id) / ".recon_repo.lock")

    @staticmethod
    def _read_doc(path: Path) -> dict:
        return _json.loads(path.read_text())

    def _write_doc(self, path: Path, doc: dict) -> None:
        self._store._atomic_write(path, _json.dumps(doc, indent=2, default=str))

    def _all_docs(self, case_id: str) -> list[Path]:
        d = self._dir(case_id)
        if not d.exists():
            return []
        return sorted(d.glob("*.json"))

    @staticmethod
    def _next_ref(existing_ids: list[str], prefix: str) -> str:
        nums = [int(i[len(prefix):]) for i in existing_ids if i.startswith(prefix)]
        return f"{prefix}{(max(nums) + 1) if nums else 1:03d}"

    def _load_match(self, case_id: str, match_id: str) -> tuple[Path, dict, dict]:
        for p in self._all_docs(case_id):
            doc = self._read_doc(p)
            for m in doc["matches"]:
                if m["id"] == match_id:
                    return p, doc, m
        raise NotFound(f"recon_data {match_id} not found")

    # ---- relationships -------------------------------------------------

    @staticmethod
    def _new_relationship_doc(case_id: str, rel_id: str, rel: dict) -> dict:
        return {
            "id": rel_id,
            "case_id": case_id,
            "relationship_type": rel["relationship_type"],
            "lhs": rel["lhs"],
            "rhs": rel["rhs"],
            "params": rel["params"],
            "created_at": _now_iso(),
            "by_entity": rel.get("by_entity", "system"),
            "by_user_id": rel.get("by_user_id"),
            "runs": [],
            "run_rows": [],
            "combinations": [],
            "matches": [],
            "rejected_pairs": [],
            "ambiguous_flags": [],
        }

    def create_relationship(self, case_id: str, rel: dict) -> str:
        with self._case_lock(case_id):
            existing = [p.stem for p in self._all_docs(case_id)]
            rel_id = self._next_ref(existing, "relationship-")
            self._write_doc(self._doc_path(case_id, rel_id),
                            self._new_relationship_doc(case_id, rel_id, rel))
        return rel_id

    def approve_plan(self, case_id: str, plan_id: str, rel: dict,
                     user_id: str | None = None) -> str:
        """T5's approval step. `recon_plan` is Bucket 3, not something
        `recon_repo` otherwise touches — reached here through the private
        `JsonStore` this class already wraps for its own locking, so the
        relationship document and the plan update land together under the
        same case-wide lock (best-effort atomicity; see the module docstring
        — a real cross-document transaction is Postgres-only)."""
        with self._case_lock(case_id):
            existing = [p.stem for p in self._all_docs(case_id)]
            rel_id = self._next_ref(existing, "relationship-")
            self._write_doc(self._doc_path(case_id, rel_id),
                            self._new_relationship_doc(case_id, rel_id, rel))

            plan = self._store.read("recon_plan", case_id=case_id, id=plan_id)
            plan = dict(plan)
            plan["file_relationship_id"] = rel_id
            plan["proposal"] = None
            plan["phase"] = "confirmed"
            self._store.write("recon_plan", plan, case_id=case_id, id=plan_id,
                              by_entity=plan.get("by_entity", "system"))
        return rel_id

    def get_relationship(self, case_id: str, id: str) -> dict:
        path = self._doc_path(case_id, id)
        if not path.exists():
            raise NotFound(f"file_relationship {id} not found")
        doc = self._read_doc(path)
        return {k: doc[k] for k in (
            "id", "case_id", "relationship_type", "lhs", "rhs", "params",
            "created_at", "by_entity", "by_user_id", "runs")}

    def list_relationships(self, case_id: str) -> list[dict]:
        return [self.get_relationship(case_id, p.stem) for p in self._all_docs(case_id)]

    # ---- runs --------------------------------------------------------

    def open_run(self, case_id: str, rel_id: str, *, session_id: str,
                 by_entity: str) -> int:
        with self._case_lock(case_id):
            path = self._doc_path(case_id, rel_id)
            doc = self._read_doc(path)
            run = max((r["run"] for r in doc["runs"]), default=0) + 1
            doc["runs"].append({
                "run": run, "created_at": _now_iso(), "session_id": session_id,
                "by_entity": by_entity, "batches": 0, "gate": None,
            })
            self._write_doc(path, doc)
        return run

    def set_batches(self, case_id: str, rel_id: str, run: int, n: int) -> None:
        with self._case_lock(case_id):
            path = self._doc_path(case_id, rel_id)
            doc = self._read_doc(path)
            for r in doc["runs"]:
                if r["run"] == run:
                    r["batches"] = n
                    break
            else:
                raise NotFound(f"run {run} not found on {rel_id}")
            self._write_doc(path, doc)

    def close_run(self, case_id: str, rel_id: str, run: int, gate: dict | None) -> None:
        with self._case_lock(case_id):
            path = self._doc_path(case_id, rel_id)
            doc = self._read_doc(path)
            for r in doc["runs"]:
                if r["run"] == run:
                    r["gate"] = gate
                    break
            else:
                raise NotFound(f"run {run} not found on {rel_id}")
            self._write_doc(path, doc)

    def upsert_run_rows(self, case_id: str, rel_id: str, run: int,
                        rows: list[dict]) -> None:
        with self._case_lock(case_id):
            path = self._doc_path(case_id, rel_id)
            doc = self._read_doc(path)
            by_key = {(r["run"], r["transaction_id"]): r for r in doc["run_rows"]}
            for row in rows:
                key = (run, row["transaction_id"])
                by_key[key] = {
                    "run": run, "transaction_id": row["transaction_id"],
                    "strike": row.get("strike", 0), "retired": row.get("retired", False),
                    "dup_group": row.get("dup_group"), "sum_group": row.get("sum_group"),
                }
            doc["run_rows"] = list(by_key.values())
            self._write_doc(path, doc)

    def get_run_rows(self, case_id: str, rel_id: str, run: int) -> list[dict]:
        doc = self._read_doc(self._doc_path(case_id, rel_id))
        return [dict(r) for r in doc["run_rows"] if r["run"] == run]

    def add_combinations(self, case_id: str, rel_id: str, run: int,
                         combos: list[dict]) -> None:
        with self._case_lock(case_id):
            path = self._doc_path(case_id, rel_id)
            doc = self._read_doc(path)
            existing = [c["combination_id"] for c in doc["combinations"] if c["run"] == run]
            start = max(existing) if existing else 0
            for i, c in enumerate(combos, start=1):
                doc["combinations"].append({
                    "run": run, "combination_id": start + i,
                    "lhs": c["lhs"], "rhs": c["rhs"], "total": c["total"],
                })
            self._write_doc(path, doc)

    # ---- matches -----------------------------------------------------

    def make_match(self, case_id: str, match: dict) -> str:
        with self._case_lock(case_id):
            rel_id = match["file_relationship_id"]
            path = self._doc_path(case_id, rel_id)
            doc = self._read_doc(path)

            requested = {m["transaction_id"] for m in match["members"]}
            already = set()
            for existing in doc["matches"]:
                if existing["status"] != "live":
                    continue
                for m in existing["members"]:
                    if m["transaction_id"] in requested:
                        already.add(m["transaction_id"])
            if already:
                raise AlreadyMatched(sorted(already))

            # `recon-NNN` is next-after-the-max ON THE CASE — scan every
            # relationship's document, not just this one (see the module
            # docstring on why the lock above is case-wide, not per-doc).
            max_n = 0
            for p in self._all_docs(case_id):
                other = doc if p == path else self._read_doc(p)
                for m in other["matches"]:
                    if m["id"].startswith("recon-"):
                        max_n = max(max_n, int(m["id"][len("recon-"):]))
            match_id = f"recon-{max_n + 1:03d}"

            doc["matches"].append({
                "id": match_id,
                "file_relationship_id": rel_id,
                "status": "live",
                "reason": match["reason"],
                "arithmetic_done": match["arithmetic_done"],
                "evidence": match.get("evidence", []),
                "confidence": match.get("confidence"),
                "runner_up": match.get("runner_up"),
                "review": match.get("review"),
                "run": match.get("run"),
                "created_at": _now_iso(),
                "by_entity": match["by_entity"],
                "by_user_id": match.get("by_user_id"),
                "reviewed_by_user_id": None,
                "members": [
                    {"transaction_id": m["transaction_id"], "side": m["side"], "live": True}
                    for m in match["members"]
                ],
            })
            self._write_doc(path, doc)
        return match_id

    def get_match(self, case_id: str, match_id: str) -> dict:
        _path, _doc, m = self._load_match(case_id, match_id)
        return dict(m)

    def undo_match(self, case_id: str, match_id: str) -> None:
        with self._case_lock(case_id):
            path, doc, m = self._load_match(case_id, match_id)
            m["status"] = "undone"
            for mem in m["members"]:
                mem["live"] = False
            self._write_doc(path, doc)

    def accept_match(self, case_id: str, match_id: str, user_id: str) -> None:
        with self._case_lock(case_id):
            path, doc, m = self._load_match(case_id, match_id)
            m["review"] = "accepted"
            m["reviewed_by_user_id"] = user_id
            self._write_doc(path, doc)

    def reject_match(self, case_id: str, match_id: str, user_id: str) -> None:
        with self._case_lock(case_id):
            path, doc, m = self._load_match(case_id, match_id)
            lhs = [mem["transaction_id"] for mem in m["members"] if mem["side"] == "lhs"]
            rhs = [mem["transaction_id"] for mem in m["members"] if mem["side"] == "rhs"]
            doc["matches"] = [x for x in doc["matches"] if x["id"] != match_id]
            doc["rejected_pairs"].append({
                "file_relationship_id": m["file_relationship_id"],
                "lhs": lhs, "rhs": rhs, "created_at": _now_iso(),
                "by_entity": "human", "by_user_id": user_id,
            })
            self._write_doc(path, doc)

    def flag_ambiguous(self, case_id: str, rel_id: str, ids: list[str], note: str,
                       by_entity: str) -> int:
        with self._case_lock(case_id):
            path = self._doc_path(case_id, rel_id)
            doc = self._read_doc(path)
            seq = max((f["seq"] for f in doc["ambiguous_flags"]), default=0) + 1
            doc["ambiguous_flags"].append({
                "seq": seq, "transaction_ids": ids, "note": note,
                "created_at": _now_iso(), "by_entity": by_entity, "by_user_id": None,
            })
            self._write_doc(path, doc)
        return seq

    def resolve_flag(self, case_id: str, rel_id: str, seq: int) -> None:
        with self._case_lock(case_id):
            path = self._doc_path(case_id, rel_id)
            doc = self._read_doc(path)
            before = len(doc["ambiguous_flags"])
            doc["ambiguous_flags"] = [f for f in doc["ambiguous_flags"] if f["seq"] != seq]
            if len(doc["ambiguous_flags"]) == before:
                raise NotFound(f"ambiguous flag {seq} not found on {rel_id}")
            self._write_doc(path, doc)

    def ambiguous_flags(self, case_id: str, rel_id: str) -> list[dict]:
        doc = self._read_doc(self._doc_path(case_id, rel_id))
        return [dict(f) for f in doc["ambiguous_flags"]]

    # ---- reads used by the batch loop and the review UI --------------

    def live_matches(self, case_id: str, rel_id: str) -> list[dict]:
        doc = self._read_doc(self._doc_path(case_id, rel_id))
        out = []
        for m in doc["matches"]:
            if m["status"] != "live":
                continue
            entry = dict(m)
            entry["members"] = [
                {"transaction_id": mem["transaction_id"], "side": mem["side"]}
                for mem in m["members"]
            ]
            out.append(entry)
        return out

    def unmatched(self, case_id: str, rel_id: str) -> list[dict]:
        doc = self._read_doc(self._doc_path(case_id, rel_id))
        try:
            txns = self._store.read("case_all_transactions", case_id=case_id)["records"]
        except NotFound:
            txns = []
        live_ids = {
            mem["transaction_id"]
            for m in doc["matches"] if m["status"] == "live"
            for mem in m["members"]
        }
        out = []
        for side, files in (("lhs", doc["lhs"]), ("rhs", doc["rhs"])):
            wanted = {(f["file_id"], sheet) for f in files for sheet in f["sheets"]}
            for t in txns:
                if (t["file_id"], t["sheet"]) in wanted and t["transaction_id"] not in live_ids:
                    out.append({"side": side, "transaction_id": t["transaction_id"]})
        return out

    def rejected_pairs(self, case_id: str, rel_id: str) -> list[dict]:
        return list(self._read_doc(self._doc_path(case_id, rel_id))["rejected_pairs"])

    def report(self, case_id: str) -> dict:
        rels = self.list_relationships(case_id)
        plans_by_rel: dict[str, dict] = {}
        try:
            for pid in self._store.list_ids("recon_plan", case_id=case_id):
                plan = self._store.read("recon_plan", case_id=case_id, id=pid)
                if plan.get("file_relationship_id"):
                    plans_by_rel[plan["file_relationship_id"]] = plan
        except NotFound:
            pass

        out = []
        for rel in rels:
            doc = self._read_doc(self._doc_path(case_id, rel["id"]))
            live = [m for m in doc["matches"] if m["status"] == "live"]
            unmatched = self.unmatched(case_id, rel["id"])
            plan = plans_by_rel.get(rel["id"], {})
            out.append({
                "id": rel["id"],
                "relationship_type": rel["relationship_type"],
                "about": plan.get("about"),
                "lhs": [f["file_id"] for f in rel["lhs"]],
                "rhs": [f["file_id"] for f in rel["rhs"]],
                "phase": plan.get("phase"),
                "runs": len(rel["runs"]),
                "matched": len(live),
                "unmatched": {
                    "lhs": sum(1 for u in unmatched if u["side"] == "lhs"),
                    "rhs": sum(1 for u in unmatched if u["side"] == "rhs"),
                },
                "pending_review": sum(1 for m in live if m.get("review") == "pending"),
            })
        return {"case_id": case_id, "relationships": out}


def repo_for(store) -> ReconRepo:
    """`PgReconRepo(store._pool)` for a `PgStore`, `JsonReconRepo(store.root)`
    for a `JsonStore` — the value pipeline never branches on adapter type
    itself; this is the one place that does."""
    if isinstance(store, PgStore):
        return PgReconRepo(store._pool)
    if isinstance(store, JsonStore):
        return JsonReconRepo(store.root)
    raise TypeError(f"no ReconRepo for {type(store).__name__}")
