"""pg_store.py — the Postgres adapter over one organization's project.

The engine is Postgres; the schema is `backend/store/schema/organization.sql`, applied by
`migrations/organization/`. `JsonStore` is the sibling adapter over files, and
`layout.py` is the registry both dispatch on, so the two cannot disagree about
what an artifact *is*.

Four things here are load-bearing:

1. **The pool is a constructor argument**, exactly as `JsonStore`'s root is.
   No DSN, no `os.environ`, no module-level connection anywhere in this file —
   `routing.py` owns which organization a pool points at, and this class never
   learns. It is why one process can serve N organizations at once.
2. **Columns are introspected, not hardcoded.** A 24-table hand-written column
   map is a second registry that drifts from the migration the first time
   anyone adds a column. The catalog is the source of truth; unknown keys in a
   record are rejected loudly rather than silently dropped.
3. **`append()` allocates the cursor inside a transaction**, holding the row
   lock across read-max → insert. This is the same collision `JsonStore`
   fixes with a mutex, and it is why `seq` is the store's to assign.
4. **`seq` is per-artifact, because the schema did not give every log one.**
   See `_next_seq`.

`by_user_id` and the `human` constraint
---------------------------------------
`organization.sql` divergence #23 put `check ((by_entity = 'human') = (by_user_id is
not null))` on 16 tables. This adapter does **not** invent a `by_user_id`: a
write with `by_entity='human'` and no user id fails at the database, which is
the intended behaviour — the alternative is attributing a human's action to
nobody. Callers pass `by_user_id` in the record.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
from typing import Any, Callable, Sequence

import psycopg
from psycopg import sql
from psycopg.rows import dict_row, tuple_row
from psycopg.types.json import Jsonb

from .layout import (
    ANY_WRITER_BUCKETS,
    ARTIFACTS,
    NO_WRITER_BUCKETS,
    REF_TYPE_OF,
    ArtifactSpec,
    buckets_for_level,
    spec_for,
)
from .port import (
    BucketViolation,
    FileDeletionConflict,
    NotFound,
    StoreError,
    UnknownArtifact,
)
from .refs import Reference


def _now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def _parse_timestamp(value: Any) -> _dt.datetime | None:
    if value is None:
        return None
    if isinstance(value, _dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=_dt.timezone.utc)
    try:
        parsed = _dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)


def _expired(value: Any) -> bool:
    parsed = _parse_timestamp(value)
    return parsed is None or parsed <= _now()


def _due(value: Any) -> bool:
    parsed = _parse_timestamp(value)
    return parsed is None or parsed <= _now()


def _jsonb(value: Any) -> Jsonb:
    """`default=str`, exactly as `JsonStore` serialises.

    Not a detail: a jsonb payload that contains a timestamp is ordinary here —
    a question's `answer`, a working note, anything read back out of Postgres
    (where `created_at` returns as a `datetime`) and written into a nested
    structure. psycopg's stock dumper raises `TypeError` on it, so the file
    store accepted those documents and this one did not.
    """
    return Jsonb(value, dumps=lambda v: json.dumps(v, default=str))


class _ColumnInfo:
    """One relation's columns, resolved through domains to their base type."""

    __slots__ = ("names", "json", "arrays", "pk", "generated")

    def __init__(self, names, json_cols, arrays, pk, generated):
        self.names: tuple[str, ...] = names
        self.json: frozenset[str] = json_cols
        self.arrays: frozenset[str] = arrays
        self.pk: tuple[str, ...] = pk
        self.generated: frozenset[str] = generated


class PgStore:
    """A `Store` over one organization's Postgres project."""

    def __init__(self, pool, ref=None):
        self._pool = pool
        self.ref = ref              # OrganizationRef, for diagnostics only
        self._cols: dict[str, _ColumnInfo] = {}
        self._cols_guard = threading.Lock()
        self._subs: list[tuple[Callable, dict]] = []

    # ------------------------------------------------------------ catalogue --

    def _columns(self, table: str) -> _ColumnInfo:
        with self._cols_guard:
            if table in self._cols:
                return self._cols[table]
        with self._pool.connection() as conn:
            # `regclass` resolves through search_path rather than assuming
            # `public`, so the adapter is indifferent to which schema the
            # migration landed in — production uses `public`, the test fixture
            # gives each test its own.
            cur = conn.cursor(row_factory=tuple_row)
            if cur.execute("select to_regclass(%s)", (table,)).fetchone()[0] is None:
                raise StoreError(
                    f"relation {table!r} does not exist in this organization's database "
                    f"— is the migration applied? (schema_version on the control plane)"
                )
            rows = cur.execute(
                """
                select a.attname,
                       -- resolve a domain to whatever it wraps
                       coalesce(bt.typname, t.typname) as base,
                       (coalesce(bt.typcategory, t.typcategory) = 'A') as is_array,
                       a.attidentity <> '' or a.attgenerated <> '' as generated
                  from pg_attribute a
                  join pg_type t       on t.oid = a.atttypid
                  left join pg_type bt on bt.oid = t.typbasetype
                 where a.attrelid = %s::regclass
                   and a.attnum > 0 and not a.attisdropped
                 order by a.attnum
                """,
                (table,),
            ).fetchall()
            pk = cur.execute(
                """
                select a.attname
                  from pg_index i
                  join pg_attribute a on a.attrelid = i.indrelid
                                     and a.attnum = any(i.indkey)
                 where i.indrelid = %s::regclass and i.indisprimary
                """,
                (table,),
            ).fetchall()

        info = _ColumnInfo(
            names=tuple(r[0] for r in rows),
            json_cols=frozenset(r[0] for r in rows if r[1] in ("json", "jsonb")),
            arrays=frozenset(r[0] for r in rows if r[2]),
            pk=tuple(r[0] for r in pk),
            generated=frozenset(r[0] for r in rows if r[3]),
        )
        with self._cols_guard:
            self._cols[table] = info
        return info

    # ------------------------------------------------------------ guardrails --

    @staticmethod
    def _spec(artifact: str) -> ArtifactSpec:
        try:
            return spec_for(artifact)
        except KeyError as e:
            raise UnknownArtifact(str(e)) from None

    @staticmethod
    def _table(spec: ArtifactSpec) -> str:
        if spec.table is None:
            raise StoreError(
                f"{spec.name!r} has no table — `organization.sql` keeps it on disk as an "
                f"ingest input, not a row. Read it from the case directory."
            )
        return spec.table

    @staticmethod
    def _check_writable(spec: ArtifactSpec, by_entity: str) -> None:
        if spec.read_only:
            raise BucketViolation(f"{spec.name} is a view — it is derived, never written")
        if spec.bucket in ANY_WRITER_BUCKETS:
            return
        if spec.bucket in NO_WRITER_BUCKETS:
            raise BucketViolation(
                f"{spec.name} is Bucket {spec.bucket} (raw) — no entity may write it. "
                f"Use PgStore.ingest_raw() from the projection."
            )
        if by_entity not in spec.writable_by:
            raise BucketViolation(
                f"{by_entity!r} may not write {spec.name!r} "
                f"(Bucket {spec.bucket}; allowed: {', '.join(sorted(spec.writable_by))})"
            )

    def _scope(self, spec: ArtifactSpec, *, case_id: str | None,
               session: str | None, thread: str | None) -> dict[str, Any]:
        """The scoping columns this artifact requires, as column -> value.

        A missing one is a ValueError, never a silently unscoped query — an
        unscoped read here would cross cases, which is the one thing the
        case_id in every primary key exists to prevent.
        """
        supplied = {"case_id": case_id, "session_id": session, "thread": thread}
        out: dict[str, Any] = {}
        for col in spec.scope:
            val = supplied[col]
            if val is None:
                kwarg = {"case_id": "case_id", "session_id": "session",
                         "thread": "thread"}[col]
                raise ValueError(f"{spec.name} needs a {kwarg}")
            out[col] = val
        return out

    @staticmethod
    def _where(scope: dict[str, Any]) -> tuple[sql.Composable, list]:
        if not scope:
            return sql.SQL("true"), []
        parts = [sql.SQL("{} = %s").format(sql.Identifier(c)) for c in scope]
        return sql.SQL(" and ").join(parts), list(scope.values())

    # ------------------------------------------------------------------ read --

    def read(self, artifact: str, *, case_id: str | None = None, id: str | None = None,
             session: str | None = None, thread: str | None = None,
             since: int = 0) -> Any:
        spec = self._spec(artifact)
        table = self._table(spec)
        scope = self._scope(spec, case_id=case_id, session=session, thread=thread)

        if spec.kind == "log":
            return self._read_log(spec, table, scope, id=id, since=since)

        where, params = self._where(scope)
        if spec.kind == "record":
            if not id:
                raise ValueError(f"{spec.name} needs an id")
            where = sql.SQL("{} and {} = %s").format(where, sql.Identifier(spec.id_column))
            params = params + [id]

        q = sql.SQL("select * from {} where {}").format(sql.Identifier(table), where)
        with self._pool.connection() as conn:
            rows = conn.cursor(row_factory=dict_row).execute(q, params).fetchall()

        # A view is a query, not a document: it returns however many rows match.
        if spec.read_only:
            return rows
        # The shape bridge — N rows back into the one envelope callers expect.
        if spec.explode_key:
            if not rows:
                raise NotFound(f"{artifact} not found for case {case_id!r}")
            return {"case_id": case_id, spec.explode_key: rows}
        if not rows:
            raise NotFound(f"{artifact} {id or ''} not found".rstrip())
        return rows[0]

    def _read_log(self, spec, table, scope, *, id, since) -> list[dict]:
        where, params = self._where(scope)
        if spec.id_column and id:
            where = sql.SQL("{} and {} = %s").format(where, sql.Identifier(spec.id_column))
            params = params + [id]

        if spec.seq_column:
            q = sql.SQL(
                "select *, {seq} as seq from {t} where {w} and {seq} > %s order by {seq}"
            ).format(seq=sql.Identifier(spec.seq_column), t=sql.Identifier(table), w=where)
            params = params + [since]
        else:
            # No integer cursor in the schema for this log — derive a stable one
            # from insertion order. Sound only because these tables are
            # append-only: no row is ever deleted, so a row's position never
            # shifts once assigned. See the module docstring, point 4.
            order = sql.SQL(", ").join(
                sql.Identifier(c) for c in ("created_at", *self._columns(table).pk)
            )
            q = sql.SQL(
                "select * from (select *, row_number() over (partition by {part} "
                "order by {order}) as seq from {t}) z where {w} and seq > %s order by seq"
            ).format(
                part=sql.SQL(", ").join(sql.Identifier(c) for c in scope) or sql.SQL("1"),
                order=order, t=sql.Identifier(table), w=where,
            )
            params = params + [since]

        with self._pool.connection() as conn:
            return conn.cursor(row_factory=dict_row).execute(q, params).fetchall()

    def exists(self, artifact: str, *, case_id: str | None = None, id: str | None = None,
               session: str | None = None, thread: str | None = None) -> bool:
        try:
            self.read(artifact, case_id=case_id, id=id, session=session, thread=thread)
            return True
        except NotFound:
            return False

    def list_ids(self, artifact: str, *, case_id: str | None = None,
                 session: str | None = None, thread: str | None = None) -> list[str]:
        spec = self._spec(artifact)
        if not spec.id_column:
            return []
        table = self._table(spec)
        scope = self._scope(spec, case_id=case_id, session=session, thread=thread)
        where, params = self._where(scope)
        q = sql.SQL("select distinct {c} from {t} where {w} order by {c}").format(
            c=sql.Identifier(spec.id_column), t=sql.Identifier(table), w=where)
        with self._pool.connection() as conn:
            cur = conn.cursor(row_factory=tuple_row)
            return [r[0] for r in cur.execute(q, params).fetchall()]

    def read_many(self, artifact: str, ids: Sequence[str], *, case_id: str | None = None,
                  session: str | None = None, thread: str | None = None) -> list[Any]:
        spec = self._spec(artifact)
        if spec.kind != "record":
            raise ValueError(f"read_many only supports record artifacts: {artifact}")
        if not spec.id_column:
            raise ValueError(f"record artifact has no id column: {artifact}")
        requested_ids = list(dict.fromkeys(ids))
        if not requested_ids:
            return []
        table = self._table(spec)
        scope = self._scope(spec, case_id=case_id, session=session, thread=thread)
        where, params = self._where(scope)
        where = sql.SQL("{} and {} = ANY(%s)").format(where, sql.Identifier(spec.id_column))
        q = sql.SQL("select * from {} where {}").format(sql.Identifier(table), where)
        with self._pool.connection() as conn:
            rows = conn.cursor(row_factory=dict_row).execute(
                q, params + [requested_ids]
            ).fetchall()
        by_id = {str(row[spec.id_column]): row for row in rows}
        return [by_id[record_id] for record_id in requested_ids if record_id in by_id]

    def list_threads(self, *, case_id: str, session: str) -> list[str]:
        """`select distinct thread` — the scope column, which is why this is not
        `list_ids`. See `port.Store.list_threads`."""
        spec = self._spec("orch_state")
        table = self._table(spec)
        col = spec.scope[-1]      # "thread"; taken from the scope, never typed twice
        q = sql.SQL("select distinct {c} from {t} where case_id = %s and session_id = %s "
                    "order by {c}").format(c=sql.Identifier(col), t=sql.Identifier(table))
        with self._pool.connection() as conn:
            cur = conn.cursor(row_factory=tuple_row)
            return [r[0] for r in cur.execute(q, (case_id, session)).fetchall()]

    # ----------------------------------------------------------------- write --

    def _adapt(self, table: str, record: dict) -> dict:
        """Filter a record to real columns and wrap jsonb values.

        An unknown key is an error, not a silent drop: a typo'd field that
        vanishes is precisely the invisible-corruption failure the bucket
        guardrails exist to prevent.
        """
        info = self._columns(table)
        unknown = set(record) - set(info.names)
        if unknown:
            raise StoreError(
                f"{table}: no such column(s) {', '.join(sorted(unknown))} — "
                f"known: {', '.join(info.names)}"
            )
        out = {}
        for k, v in record.items():
            if k in info.generated:
                continue  # e.g. llm_calls.seq — the database allocates it
            # `None` stays SQL NULL. Wrapping it produced `'null'::jsonb`, which is a
            # PRESENT jsonb value, not an absent one — so the column's domain check ran
            # against it and failed, because `null` is not an object.
            #
            # Every nullable jsonb column with a domain hit this. `questions.answer` is
            # the one that mattered: an open question has no answer, `propose_recon_plan`
            # correctly wrote `"answer": None`, and the write came back
            # `value for domain questions_j_answer violates check constraint`. The tool
            # reported the failure honestly, the model retried it nine times, and the
            # user was never shown the approval card the whole plan flow waits on.
            #
            # A domain CHECK is skipped for SQL NULL by definition, which is exactly the
            # "there is no value here" the caller meant.
            if v is None:
                out[k] = None
            elif k in info.json and not isinstance(v, Jsonb):
                out[k] = _jsonb(v)
            else:
                out[k] = v
        return out

    def write(self, artifact: str, record: dict, *, case_id: str | None = None,
              by_entity: str = "system", id: str | None = None,
              session: str | None = None, thread: str | None = None) -> Reference | None:
        spec = self._spec(artifact)
        if spec.kind == "log":
            raise ValueError(f"{artifact} is a log — use append()")
        self._check_writable(spec, by_entity)
        table = self._table(spec)
        scope = self._scope(spec, case_id=case_id, session=session, thread=thread)

        if spec.kind == "record" and id is None and spec.id_field:
            id = record.get(spec.id_field) or record.get(spec.id_column)

        if spec.explode_key:
            self._write_exploded(spec, table, scope, record, by_entity)
        else:
            row = dict(record)
            row.update(scope)
            if spec.kind == "record":
                if not id:
                    raise ValueError(f"{spec.name} needs an id")
                row[spec.id_column] = id
            self._upsert(table, self._stamp(table, row, spec, by_entity))

        ref = None
        rt = REF_TYPE_OF.get(spec.name)
        if rt and id:
            ref = Reference(rt, id)
        self._notify(spec.name, ref, case_id=case_id, thread=thread)
        return ref

    def replace_file_transactions(self, *, case_id: str, file_id: str,
                                  records: list[dict],
                                  by_entity: str = "system") -> None:
        """Replace one file's rows without deleting other files' rows.

        The generic exploded-document writer intentionally has replace-all
        semantics.  That is unsafe for transactions because reconciliation
        rows hold foreign keys to them.  This narrower operation is the only
        path used by per-file extraction and refuses to remove rows that are
        already referenced by reconciliation history.
        """
        spec = self._spec("case_all_transactions")
        self._check_writable(spec, by_entity)
        table = self._table(spec)
        scope = self._scope(spec, case_id=case_id, session=None, thread=None)
        prepared = []
        for record in records:
            row = dict(record)
            row.update(scope)
            prepared.append(self._adapt(table, self._stamp(table, row, spec, by_entity)))

        with self._pool.connection() as conn:
            with conn.transaction():
                referenced = conn.execute(
                    sql.SQL(
                        "select t.transaction_id "
                        "from {transactions} t "
                        "where t.case_id = %s and t.file_id = %s "
                        "and (exists (select 1 from file_relationship_run_rows r "
                        "             where r.case_id = t.case_id "
                        "               and r.transaction_id = t.transaction_id) "
                        "     or exists (select 1 from recon_data_members m "
                        "             where m.case_id = t.case_id "
                        "               and m.transaction_id = t.transaction_id))"
                    ).format(transactions=sql.Identifier(table)),
                    (case_id, file_id),
                ).fetchall()
                if referenced:
                    raise FileDeletionConflict(
                        f"cannot replace transactions for {file_id!r}; "
                        "existing rows are referenced by reconciliation history"
                    )

                conn.execute(
                    sql.SQL("delete from {table} where case_id = %s and file_id = %s")
                    .format(table=sql.Identifier(table)),
                    (case_id, file_id),
                )
                if not prepared:
                    return
                columns = sorted({column for row in prepared for column in row})
                query = sql.SQL(
                    "insert into {table} ({columns}) values ({values})"
                ).format(
                    table=sql.Identifier(table),
                    columns=sql.SQL(", ").join(sql.Identifier(column) for column in columns),
                    values=sql.SQL(", ").join(sql.Placeholder() for _ in columns),
                )
                conn.cursor().executemany(
                    query, [[row.get(column) for column in columns] for row in prepared]
                )
        self._notify("case_all_transactions", None, case_id=case_id, thread=None)

    def _stamp(self, table: str, row: dict, spec: ArtifactSpec, by_entity: str) -> dict:
        info = self._columns(table)
        if "created_at" in info.names:
            row.setdefault("created_at", _now())
        if "updated_at" in info.names:
            row["updated_at"] = _now()
        if spec.bucket != 1 and "by_entity" in info.names:
            row.setdefault("by_entity", by_entity)
        return row

    def _write_exploded(self, spec, table, scope, record, by_entity) -> None:
        """Replace-all semantics, matching the file this artifact used to be:
        writing the document overwrote it whole, so writing it here does too.

        Batched, and that is not an optimisation detail. `case_all_transactions`
        is 4993 rows for one real case; inserting them one statement at a time
        against a remote Postgres is 4993 round trips, which took longer than
        ten minutes against Neon and completed in seconds locally — the kind of
        gap that only shows up once the database is not on localhost.
        `executemany` pipelines them into one round trip per batch.

        A single column list is computed across ALL rows and missing keys are
        filled with None, because one statement needs one shape. A row that is
        merely absent a key is not the same as a row with a wrong key: the
        latter still raises through `_adapt`.
        """
        rows = record.get(spec.explode_key) or []
        where, params = self._where(scope)
        prepared: list[dict] = []
        for r in rows:
            row = dict(r)
            row.update(scope)
            prepared.append(self._adapt(table, self._stamp(table, row, spec, by_entity)))

        with self._pool.connection() as conn:
            with conn.transaction():
                conn.execute(
                    sql.SQL("delete from {} where {}").format(sql.Identifier(table), where),
                    params,
                )
                if not prepared:
                    return
                cols = sorted({c for row in prepared for c in row})
                q = sql.SQL("insert into {t} ({c}) values ({v})").format(
                    t=sql.Identifier(table),
                    c=sql.SQL(", ").join(sql.Identifier(c) for c in cols),
                    v=sql.SQL(", ").join(sql.Placeholder() for _ in cols),
                )
                conn.cursor().executemany(
                    q, [[row.get(c) for c in cols] for row in prepared])

    def _upsert(self, table: str, row: dict) -> None:
        info = self._columns(table)
        vals = self._adapt(table, row)
        cols = list(vals)
        updatable = [c for c in cols if c not in info.pk]
        conflict = (
            sql.SQL("do update set {}").format(
                sql.SQL(", ").join(
                    sql.SQL("{c} = excluded.{c}").format(c=sql.Identifier(c))
                    for c in updatable))
            if updatable else sql.SQL("do nothing")
        )
        q = sql.SQL("insert into {t} ({c}) values ({v}) on conflict ({pk}) {u}").format(
            t=sql.Identifier(table),
            c=sql.SQL(", ").join(sql.Identifier(c) for c in cols),
            v=sql.SQL(", ").join(sql.Placeholder() for _ in cols),
            pk=sql.SQL(", ").join(sql.Identifier(c) for c in info.pk),
            u=conflict,
        )
        with self._pool.connection() as conn:
            conn.execute(q, list(vals.values()))

    def _insert(self, conn, table: str, row: dict, returning: str | None = None):
        vals = self._adapt(table, row)
        cols = list(vals)
        q = sql.SQL("insert into {t} ({c}) values ({v})").format(
            t=sql.Identifier(table),
            c=sql.SQL(", ").join(sql.Identifier(c) for c in cols),
            v=sql.SQL(", ").join(sql.Placeholder() for _ in cols),
        )
        if returning:
            q = sql.SQL("{} returning {}").format(q, sql.Identifier(returning))
        cur = conn.cursor(row_factory=tuple_row).execute(q, list(vals.values()))
        return cur.fetchone()[0] if returning else None

    def ingest_raw(self, artifact: str, record: dict, *, case_id: str | None = None,
                   id: str | None = None) -> None:
        """Bucket 1 ingestion — the projection loading an external source.

        The entity ban stays absolute (no `by_entity` reaches B1); this is the
        seam a loader uses instead. `users` arrives here from the Clerk sync,
        for the same reason a workbook does: the source is outside the system.
        """
        spec = self._spec(artifact)
        if spec.bucket != 1:
            raise ValueError(f"ingest_raw is Bucket 1 only; {artifact} is Bucket {spec.bucket}")
        table = self._table(spec)
        scope = self._scope(spec, case_id=case_id, session=None, thread=None)
        row = dict(record)
        row.update(scope)
        if spec.kind == "record":
            rid = id or record.get(spec.id_field)
            if not rid:
                raise ValueError(f"{spec.name} needs an id")
            row[spec.id_column] = rid
        self._upsert(table, self._stamp(table, row, spec, by_entity="system"))
        self._notify(spec.name, None, case_id=case_id, thread=None)

    # ---------------------------------------------------------- legal evidence --

    def record_legal_terms_acceptance(self, user_id: str, *, terms_version: str,
                                      terms_sha256: str,
                                      acceptance_method: str) -> dict:
        """Insert an immutable acceptance record and return the stored row.

        The timestamp is generated by Postgres. Repeating the same acceptance
        is idempotent, while a different document hash creates a separate
        historical record rather than overwriting evidence.
        """
        with self._pool.connection() as conn:
            with conn.transaction():
                row = conn.cursor(row_factory=dict_row).execute(
                    """
                    insert into legal_terms_acceptances
                        (user_id, terms_version, terms_sha256, acceptance_method)
                    values (%s, %s, %s, %s)
                    on conflict (user_id, terms_version, terms_sha256)
                    do nothing
                    returning acceptance_id, user_id, terms_version, terms_sha256,
                              accepted_at, acceptance_method
                    """,
                    (user_id, terms_version, terms_sha256, acceptance_method),
                ).fetchone()
                if row is not None:
                    return row
                existing = conn.cursor(row_factory=dict_row).execute(
                    """
                    select acceptance_id, user_id, terms_version, terms_sha256,
                           accepted_at, acceptance_method
                      from legal_terms_acceptances
                     where user_id = %s and terms_version = %s and terms_sha256 = %s
                     order by accepted_at desc, acceptance_id desc
                     limit 1
                    """,
                    (user_id, terms_version, terms_sha256),
                ).fetchone()
                if existing is None:  # pragma: no cover - defensive race guard
                    raise RuntimeError("legal terms acceptance was not persisted")
                return existing

    # ---------------------------------------------------------------- append --

    def append(self, artifact: str, entry: dict, *, case_id: str | None = None,
               by_entity: str = "system", id: str | None = None,
               session: str | None = None, thread: str | None = None) -> int:
        spec = self._spec(artifact)
        if spec.kind != "log":
            raise ValueError(f"{artifact} is a {spec.kind} — use write()")
        self._check_writable(spec, by_entity)
        table = self._table(spec)
        scope = self._scope(spec, case_id=case_id, session=session, thread=thread)

        row = dict(entry)
        row.update(scope)
        if spec.id_column and id:
            row[spec.id_column] = id
        row = self._stamp(table, row, spec, by_entity)

        info = self._columns(table)
        with self._pool.connection() as conn:
            # One transaction across allocate -> insert. This is: two
            # appends that each read the same max and then both write it is
            # exactly the collision `findings_log.py` has, and a transaction
            # is what makes it impossible here.
            with conn.transaction():
                seq = self._next_seq(conn, spec, table, scope, row, info)
                if spec.seq_column and spec.seq_column not in info.generated:
                    row[spec.seq_column] = seq
                allocated = self._insert(
                    conn, table, row,
                    returning=spec.seq_column if spec.seq_column in info.generated else None,
                )
                if allocated is not None:
                    seq = allocated

        self._notify(spec.name, None, case_id=case_id, thread=thread)
        return int(seq)

    def _next_seq(self, conn, spec, table, scope, row, info) -> int:
        """The cursor this log orders by — which is per-artifact, because the
        schema did not give every log the same one.

        - `llm_calls.seq` is a real identity column: the database allocates it.
        - `orch_state_accrued.round` / `recon_data_results.attempt` /
          `…streamingchunks.seq` are domain integers in the primary key: max+1
          within this log's partition, unless the caller supplied one.
        - the rest (`turns`, `append_note_accrued`,
          `case_state_working_notes`, `software_improvements`) are keyed by a
          domain ref with no integer at all: the cursor is derived from row
          count, matching `_read_log`'s `row_number()`.
        """
        col = spec.seq_column
        if col and col in info.generated:
            return 0  # allocated by the database on insert; RETURNING gives it
        where, params = self._where(scope)
        # A partitioned log (attempts per recon, chunks per reply) counts within
        # its own partition, not across the table — but ONLY those. `seq_column`
        # is what distinguishes the two cases: when it is set, `id_column` names
        # the partition (`recon_id`, `reply_id`) and many rows share one value.
        # When it is not, `id_column` is the row's OWN identity (`wn-001`,
        # `note-001`, `turn-001`) and every row has a different one — partition
        # by it and every append lands alone in its partition, numbered 1.
        if spec.seq_column and spec.id_column and spec.id_column in row \
                and spec.id_column not in scope:
            where = sql.SQL("{} and {} = %s").format(where, sql.Identifier(spec.id_column))
            params = params + [row[spec.id_column]]
        if col:
            if row.get(col) is not None:
                return int(row[col])
            q = sql.SQL("select coalesce(max({c}), 0) + 1 from {t} where {w}").format(
                c=sql.Identifier(col), t=sql.Identifier(table), w=where)
        else:
            q = sql.SQL("select count(*) + 1 from {t} where {w}").format(
                t=sql.Identifier(table), w=where)
        return int(conn.cursor(row_factory=tuple_row).execute(q, params).fetchone()[0])

    # ------------------------------------------------------------ claim/reset --

    def claim_turn(self, *, case_id: str, session: str, turn_id: str,
                   by_thread: str, lease_seconds: int = 300) -> bool:
        """One conditional UPDATE. See `port.Store.claim_turn`.

        `where handled_by is null` IS the compare-and-set: the loser's update
        matches zero rows and it learns that from `rowcount`, without a read
        first and without a lock the caller has to remember to take.
        """
        spec = self._spec("turns")
        table = self._table(spec)
        idc = sql.Identifier(spec.id_column)
        with self._pool.connection() as conn:
            now = _now()
            cutoff = now - _dt.timedelta(seconds=max(0, lease_seconds))
            cur = conn.execute(
                sql.SQL("update {t} set handled_by = %s, handled_at = %s "
                        "where case_id = %s and session_id = %s and {id} = %s "
                        "and (handled_by is null or handled_at < %s)").format(
                            t=sql.Identifier(table), id=idc),
                (by_thread, now, case_id, session, turn_id, cutoff),
            )
            if cur.rowcount:
                return True
            # Zero rows is ambiguous — already claimed, or no such turn. Only
            # the second is a bug, so they must not collapse into one answer.
            present = conn.execute(
                sql.SQL("select 1 from {t} where case_id = %s and session_id = %s "
                        "and {id} = %s").format(t=sql.Identifier(table), id=idc),
                (case_id, session, turn_id),
            ).fetchone()
        if present is None:
            raise NotFound(f"turn {turn_id!r} not found in {session} of case {case_id!r}")
        return False

    def request_stop(self, *, case_id: str, session: str, turn_id: str,
                     requested_by: str) -> None:
        self.write(
            "session_stop_requests",
            {"turn_id": turn_id, "requested_at": _now(),
             "requested_by": requested_by, "cleared_at": None},
            case_id=case_id, by_entity="system", session=session,
        )

    def is_stop_requested(self, *, case_id: str, session: str,
                          turn_id: str) -> bool:
        try:
            request = self.read("session_stop_requests", case_id=case_id,
                                session=session)
        except NotFound:
            return False
        return request.get("turn_id") == turn_id and request.get("cleared_at") is None

    def clear_stop_request(self, *, case_id: str, session: str,
                           turn_id: str) -> None:
        try:
            request = self.read("session_stop_requests", case_id=case_id,
                                session=session)
        except NotFound:
            return
        if request.get("turn_id") != turn_id or request.get("cleared_at") is not None:
            return
        self.write(
            "session_stop_requests",
            {**request, "cleared_at": _now()},
            case_id=case_id, by_entity="system", session=session,
        )

    def create_workflow_job(self, *, case_id: str, record: dict,
                            by_entity: str = "system") -> bool:
        """Insert a job once; the database owns the idempotency race."""
        spec = self._spec("workflow_jobs")
        self._check_writable(spec, by_entity)
        job_id = str(record.get("job_id") or "")
        idem = str(record.get("idempotency_key") or "")
        if not job_id or not idem:
            raise ValueError("workflow jobs require job_id and idempotency_key")
        scope = self._scope(spec, case_id=case_id, session=None, thread=None)
        row = dict(record)
        row.update(scope)
        row[spec.id_column] = job_id
        row.setdefault("by_entity", by_entity)
        row = self._stamp(self._table(spec), row, spec, by_entity)
        values = self._adapt(self._table(spec), row)
        cols = list(values)
        q = sql.SQL("insert into {t} ({c}) values ({v}) on conflict (case_id, idempotency_key) do nothing").format(
            t=sql.Identifier(self._table(spec)),
            c=sql.SQL(", ").join(sql.Identifier(c) for c in cols),
            v=sql.SQL(", ").join(sql.Placeholder() for _ in cols),
        )
        with self._pool.connection() as conn:
            cur = conn.execute(q, list(values.values()))
            created = bool(cur.rowcount)
        if created:
            self._notify("workflow_jobs", None, case_id=case_id, thread=None)
        return created

    def claim_workflow_job(self, *, case_id: str, job_id: str,
                           lease_owner: str, lease_seconds: int = 300) -> bool:
        """Lock, inspect, and claim a queued or expired job in one transaction."""
        table = self._table(self._spec("workflow_jobs"))
        with self._pool.connection() as conn:
            with conn.transaction():
                row = conn.cursor(row_factory=dict_row).execute(
                    sql.SQL("select status, next_retry_at, lease_expires_at, attempt_count "
                            "from {t} where case_id = %s and job_id = %s for update").format(
                        t=sql.Identifier(table)),
                    (case_id, job_id),
                ).fetchone()
                if row is None:
                    raise NotFound(f"workflow job {job_id!r} not found")
                status = row["status"]
                eligible = status in {"queued", "retryable_failure"}
                expired = status in {"claimed", "running"} and _expired(row["lease_expires_at"])
                if not (eligible or expired):
                    return False
                if status == "retryable_failure" and not _due(row["next_retry_at"]):
                    return False
                now = _now()
                conn.execute(
                    sql.SQL("update {t} set status = %s, lease_owner = %s, "
                            "lease_expires_at = %s, attempt_count = %s, updated_at = %s "
                            "where case_id = %s and job_id = %s").format(t=sql.Identifier(table)),
                    ("claimed", lease_owner,
                     (now + _dt.timedelta(seconds=max(1, lease_seconds))).isoformat(),
                     int(row["attempt_count"] or 0) + 1, now,
                     case_id, job_id),
                )
                return True

    def update_workflow_job(self, *, case_id: str, job_id: str,
                            patch: dict, lease_owner: str | None = None) -> bool:
        allowed = {"status", "phase", "lease_owner", "lease_expires_at", "next_retry_at",
                   "error_code", "result_reference", "parameters"}
        unknown = set(patch) - allowed
        if unknown:
            raise ValueError(f"unknown workflow job fields: {', '.join(sorted(unknown))}")
        if not patch:
            return True
        table = self._table(self._spec("workflow_jobs"))
        values = self._adapt(table, dict(patch))
        assignments = [sql.SQL("{} = %s").format(sql.Identifier(k)) for k in values]
        where = "case_id = %s and job_id = %s"
        params = list(values.values()) + [case_id, job_id]
        if lease_owner is not None:
            where += " and lease_owner = %s"
            params.append(lease_owner)
        with self._pool.connection() as conn:
            cur = conn.execute(
                sql.SQL("update {t} set {a}, updated_at = %s where {w}").format(
                    t=sql.Identifier(table), a=sql.SQL(", ").join(assignments), w=sql.SQL(where)),
                params[:-2] + [_now(), *params[-2:]] if lease_owner is None
                else params[:-3] + [_now(), *params[-3:]],
            )
            if cur.rowcount == 0:
                present = conn.execute(
                    sql.SQL("select 1 from {t} where case_id = %s and job_id = %s").format(
                        t=sql.Identifier(table)), (case_id, job_id)).fetchone()
                if present is None:
                    raise NotFound(f"workflow job {job_id!r} not found")
                return False
            return True

    def create_document_review_event(self, *, case_id: str, record: dict,
                                    by_entity: str = "human") -> bool:
        """Insert one append-only review event with database-owned idempotency."""
        spec = self._spec("document_review_events")
        self._check_writable(spec, by_entity)
        event_id = str(record.get("event_id") or "")
        idempotency_key = str(record.get("idempotency_key") or "")
        if not event_id or not idempotency_key:
            raise ValueError("document review events require event_id and idempotency_key")
        table = self._table(spec)
        row = dict(record)
        row.update(self._scope(spec, case_id=case_id, session=None, thread=None))
        row.setdefault("by_entity", by_entity)
        row = self._stamp(table, row, spec, by_entity)
        values = self._adapt(table, row)
        columns = list(values)
        query = sql.SQL(
            "insert into {table} ({columns}) values ({values}) "
            "on conflict (case_id, idempotency_key) do nothing"
        ).format(
            table=sql.Identifier(table),
            columns=sql.SQL(", ").join(sql.Identifier(column) for column in columns),
            values=sql.SQL(", ").join(sql.Placeholder() for _ in columns),
        )
        with self._pool.connection() as conn:
            created = bool(conn.execute(query, list(values.values())).rowcount)
        if created:
            self._notify(spec.name, None, case_id=case_id, thread=None)
        return created

    def _reset_tables(self, buckets: frozenset[int]) -> set[str]:
        """The case-scoped tables those buckets own.

        Two deliberate exclusions, both places where the row model and the
        directory model genuinely differ rather than places this is incomplete:

        - **`case_metadata`**, even though it is Bucket 2 and `b2-derived/` on
          disk contains it. In Postgres it is the case's identity row and every
          Bucket 1 table hangs off it by `on delete cascade` — deleting it
          would take `case_workbooks` with it, and no level of reset may reach
          Bucket 1. The row stays and the next projection overwrites it.
        - **`scope=GLOBAL` artifacts** (`users`). They have no `case_id` to
          scope a delete by; on disk they sit under a case's `b2-derived/`
          only because a file needs somewhere to live.
        """
        out = set()
        for spec in ARTIFACTS.values():
            if spec.bucket not in buckets or spec.read_only or spec.table is None:
                continue
            if "case_id" not in spec.scope or spec.name == "case_metadata":
                continue
            out.add(spec.table)
        return out

    @staticmethod
    def _children_first(conn, tables: set[str]) -> list[str]:
        """Order `tables` so a referencing table is deleted before the table it
        references. Read off `pg_constraint` rather than assumed from the
        migration's line order, so a new foreign key cannot silently reorder
        this into a violation."""
        oids: dict[int, str] = {}
        for t in sorted(tables):
            row = conn.execute("select to_regclass(%s)::oid", (t,)).fetchone()
            if row and row[0]:
                oids[row[0]] = t
        edges = conn.execute(
            "select conrelid, confrelid from pg_constraint "
            " where contype = 'f' and conrelid = any(%s) and confrelid = any(%s) "
            "   and conrelid <> confrelid",
            (list(oids), list(oids)),
        ).fetchall()

        indeg = {t: 0 for t in oids.values()}
        children: dict[str, list[str]] = {t: [] for t in oids.values()}
        for child_oid, parent_oid in edges:
            child, parent = oids[child_oid], oids[parent_oid]
            children[child].append(parent)
            indeg[parent] += 1

        ready = sorted(t for t, d in indeg.items() if d == 0)
        order: list[str] = []
        while ready:
            t = ready.pop(0)
            order.append(t)
            for parent in children[t]:
                indeg[parent] -= 1
                if indeg[parent] == 0:
                    ready.append(parent)
            ready.sort()
        # A cycle would leave rows unvisited. Emit them anyway — `on delete
        # cascade` covers the real graph — rather than silently skipping.
        order.extend(sorted(set(oids.values()) - set(order)))
        return order

    def reset(self, *, case_id: str, level: str) -> None:
        buckets = buckets_for_level(level)
        assert not (buckets & NO_WRITER_BUCKETS), "reset must never include Bucket 1"
        tables = self._reset_tables(buckets)
        if not tables:
            return
        with self._pool.connection() as conn:
            with conn.transaction():
                for t in self._children_first(conn, tables):
                    conn.execute(
                        sql.SQL("delete from {} where case_id = %s").format(
                            sql.Identifier(t)),
                        (case_id,),
                    )

    def delete_case(self, case_id: str) -> bool:
        """Delete the case outright — `case_metadata` and everything under it.

        Not part of the `Store` protocol: every other method assumes the case
        it is scoped to exists, and this is the one operation about the case
        container itself rather than an artifact inside it. PgStore-only —
        JsonStore has no caller that needs to delete a whole case (the harness
        resets derived state via `reset()`; it never removes the case row).

        A single statement, not `reset()`'s per-table loop: 001_init.sql gives
        every case-scoped table (Bucket 1 included — unlike `reset`, which
        must never touch it) `on delete cascade` back to `case_metadata`, so
        one delete on the case's own row is the whole operation. Irreversible;
        the caller (`routers/cases.py`, gated on `deps.require_admin`) is
        trusted to mean it.

        Returns whether a row existed to delete, so the route can 404 rather
        than report success for a case that was never there.
        """
        with self._pool.connection() as conn:
            cur = conn.execute("delete from case_metadata where case_id = %s", (case_id,))
            conn.commit()
            return cur.rowcount > 0

    def rename_case(self, case_id: str, name: str) -> bool:
        """Change `case_metadata.name` — the label, never `case_id` itself.

        PgStore-only, alongside `delete_case`, for the same reason: this is
        about the case row's own identity column, not an artifact written
        through it. A plain `UPDATE`, not `Store.write()`'s upsert — `write()`
        replaces the WHOLE row, and `case_metadata` carries columns (`measures`,
        `registry_version`, the p2a2 pointers, …) that a rename has no business
        touching or re-supplying just to change one field.

        Returns whether a row existed to rename, so the route can 404 rather
        than report success for a case that isn't there.
        """
        with self._pool.connection() as conn:
            cur = conn.execute(
                "update case_metadata set name = %s where case_id = %s",
                (name, case_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def rename_session(self, case_id: str, session_id: str, title: str) -> bool:
        """Change `session_metadata.title` — the same targeted-`UPDATE` shape
        as `rename_case` above, and for the same reason: `write()` replaces
        the whole row, and this table carries `phase`/`user_id`/`created_at`
        that a title change has no business touching or re-supplying.

        PgStore-only, alongside `rename_case`/`delete_case` — a title rename
        is about the session row's own identity column, not an artifact
        written through it.

        Returns whether a row existed to rename, so the route can 404 rather
        than report success for a session that isn't there.
        """
        with self._pool.connection() as conn:
            cur = conn.execute(
                "update session_metadata set title = %s where case_id = %s and session_id = %s",
                (title, case_id, session_id),
            )
            conn.commit()
            return cur.rowcount > 0

    # Derived rows and evidence are removed before the source profile. `organization.sql`'s
    # `file_profiles_p1_*_fk`s run `file_profiles(case_id, file_id, p1_N_id) ->
    # p1_N(case_id, file_id, id)` with no `on delete` clause — the default `no
    # action` — so a p1 row is removed after its profile pointer is gone.
    _FILE_DELETE_TABLES = (
        "file_profiles", "p1_1_fidelity", "p1_2_schema", "p1_3_result",
        "p1_4_clean", "case_workbooks",
    )

    def delete_file(self, case_id: str, file_id: str) -> bool:
        """Delete one unreferenced source and all of its derived projections.

        Not part of the `Store` protocol, same reasoning as `delete_case`: this
        is about the source container and its derived projections, not a single
        artifact write.

        A source that participates in an approved or proposed relationship, or
        has a sign-off report, is rejected with `FileDeletionConflict`. That
        preserves durable reconciliation history instead of cascading away
        transaction rows and making an existing report lie. For an unreferenced
        source, all transaction, evidence, canonical-row, raw-document,,
        profile, and workbook rows are removed in one transaction. Workflow-job
        rows remain as audit history; the route cancels an in-flight import first.

        Returns whether `file_profiles` had a row for this file, so the route
        can 404 a file that never existed or was already deleted rather than
        report success for a delete that deleted nothing.
        """
        with self._pool.connection() as conn:
            with conn.transaction():
                profile = conn.cursor(row_factory=tuple_row).execute(
                    """
                    select source_type, canonical_document_id
                      from file_profiles
                     where case_id = %s and file_id = %s
                     for update
                    """,
                    (case_id, file_id),
                ).fetchone()
                if profile is None:
                    return False

                # Check durable source references at the destructive boundary,
                # not from a read-model snapshot. Array containment matches a
                # file object even when the relationship stores extra fields.
                file_ref = json.dumps([{"file_id": file_id}])
                relationship = conn.execute(
                    """
                    select 1
                      from file_relationship
                     where case_id = %s
                       and (lhs @> %s::jsonb or rhs @> %s::jsonb)
                     limit 1
                    """,
                    (case_id, file_ref, file_ref),
                ).fetchone()
                if relationship is not None:
                    raise FileDeletionConflict(
                        f"file {file_id!r} is used by an approved reconciliation relationship"
                    )

                proposed = conn.execute(
                    """
                    select 1
                      from recon_plan
                     where case_id = %s
                       and proposal is not null
                       and ((proposal -> 'lhs') @> %s::jsonb
                            or (proposal -> 'rhs') @> %s::jsonb)
                     limit 1
                    """,
                    (case_id, file_ref, file_ref),
                ).fetchone()
                if proposed is not None:
                    raise FileDeletionConflict(
                        f"file {file_id!r} is used by a pending reconciliation proposal"
                    )

                signoff = conn.execute(
                    """
                    select 1
                      from signoff_reports
                     where case_id = %s
                     limit 1
                    """,
                    (case_id,),
                ).fetchone()
                if signoff is not None:
                    raise FileDeletionConflict(
                        "the case has a sign-off report; regenerate or delete the case before removing a file"
                    )

                # case_all_transactions has a foreign key to file_profiles.
                # Remove those projections before removing the source profile.
                conn.execute(
                    "delete from case_all_transactions where case_id = %s and file_id = %s",
                    (case_id, file_id),
                )

                document_ids = {file_id}
                canonical_document_id = profile[1]
                if canonical_document_id:
                    document_ids.add(str(canonical_document_id))
                for document_id in document_ids:
                    conn.execute(
                        "delete from document_review_events where case_id = %s and document_id = %s",
                        (case_id, document_id),
                    )
                    conn.execute(
                        "delete from evidence_items where case_id = %s and document_id = %s",
                        (case_id, document_id),
                    )
                    conn.execute(
                        "delete from canonical_rows where case_id = %s and document_id = %s",
                        (case_id, document_id),
                    )
                    conn.execute(
                        "delete from evidence_documents where case_id = %s and document_id = %s",
                        (case_id, document_id),
                    )
                    conn.execute(
                        "delete from case_documents where case_id = %s and document_id = %s",
                        (case_id, document_id),
                    )

                # The profile owns pointers to the rows, so remove it before
                # those rows. All transaction references are gone above.
                conn.execute(
                    "delete from file_profiles where case_id = %s and file_id = %s",
                    (case_id, file_id),
                )
                for t in self._FILE_DELETE_TABLES[1:]:
                    conn.execute(
                        sql.SQL("delete from {} where case_id = %s and file_id = %s").format(
                            sql.Identifier(t)),
                        (case_id, file_id),
                    )
                return True

    # ------------------------------------------------------------- subscribe --

    def subscribe(self, fn: Callable[[str, "Reference | None"], None], *,
                  artifact: str | None = None, case_id: str | None = None,
                  thread: str | None = None) -> None:
        self._subs.append((fn, {"artifact": artifact, "case_id": case_id, "thread": thread}))

    def _notify(self, artifact: str, ref: Reference | None, *,
                case_id: str | None, thread: str | None) -> None:
        """Synchronous, in-process, fired after the write commits.

        This is why this is not `LISTEN`/`NOTIFY`: Neon's
        scale-to-zero terminates listeners, so the wake signal is
        write-then-enqueue. This is the in-process half of that.
        """
        first_error: BaseException | None = None
        for fn, filt in self._subs:
            if filt["artifact"] and filt["artifact"] != artifact:
                continue
            if filt["case_id"] and filt["case_id"] != case_id:
                continue
            if filt["thread"] and filt["thread"] != thread:
                continue
            try:
                fn(artifact, ref)
            except BaseException as e:  # noqa: BLE001 — see JsonStore._notify
                first_error = first_error or e
        if first_error is not None:
            raise first_error


def pg_store_factory(pool, ref) -> PgStore:
    """The `store_factory` `Router.store_for()` expects."""
    return PgStore(pool, ref)
