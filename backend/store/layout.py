"""layout.py — the artifact registry. The single source of path/bucket truth.

One `ArtifactSpec` per artifact, transcribed from `notes/agent-task.md` ①.1,
which is itself `notes/database.md`'s bucket table made mechanical. Every other
module names an artifact from this table; nothing else composes a path.

`writable_by` is what turns "B1/B2 are not agent-writable" from a convention
into something the store catches. An entity outside the set raises
`BucketViolation` on write.

Postgres columns (`table`, `id_column`, `seq_column`, `scope`)
-------------------------------------------------------------
`PgStore` dispatches on the same table this file already owned for `JsonStore`,
so the two adapters cannot disagree about what an artifact *is*. Adding the DB
mapping here rather than in a parallel module is deliberate — a second registry
is exactly the drift `client-api/resolve.py` already demonstrates.

`table = None` means the artifact has no row form and lives only on disk
(`case_manifest`); `PgStore` refuses it rather than inventing a table.
"""

from __future__ import annotations

from dataclasses import dataclass

# Scope tuples — which keyword arguments an artifact requires, and which
# columns they map to. `()` is a database-wide singleton: one organization per
# project (`routing.md` T-02), so it needs no scoping column at all.
CASE = ("case_id",)
SESSION = ("case_id", "session_id")
THREAD = ("case_id", "session_id", "thread")
GLOBAL: tuple[str, ...] = ()


@dataclass(frozen=True)
class ArtifactSpec:
    name: str                    # what callers pass, e.g. "recon_data_results"
    bucket: int                  # 1..6
    kind: str                    # "singleton" | "record" | "log"
    path: str                    # template: {case_id} {session} {thread} {id}
    id_field: str | None         # the record's own id key, e.g. "id", "file_id"
    writable_by: frozenset[str]  # Entity values allowed to write; empty = none
    table: str | None = None     # Postgres relation; None = disk-only
    id_column: str | None = None # DB column the `id` kwarg maps to
    seq_column: str | None = None  # logs: integer cursor column; None = derived
    scope: tuple[str, ...] = CASE  # required scoping columns
    read_only: bool = False      # a view — queryable, never written
    explode_key: str | None = None  # singleton doc <-> N rows; see below

    def __post_init__(self) -> None:
        if self.kind not in ("singleton", "record", "log"):
            raise ValueError(f"{self.name}: bad kind {self.kind!r}")
        if self.kind in ("record",) and "{id}" not in self.path:
            raise ValueError(f"{self.name}: record kind needs {{id}} in path")
        if self.kind == "singleton" and "{id}" in self.path:
            raise ValueError(f"{self.name}: singleton must not take an {{id}}")
        if self.kind == "record" and self.table and not self.id_column:
            raise ValueError(f"{self.name}: record in Postgres needs an id_column")


def _spec(name, bucket, kind, path, id_field, writable_by, **db) -> ArtifactSpec:
    return ArtifactSpec(name, bucket, kind, path, id_field, frozenset(writable_by), **db)


# Paths are relative to <root>/cases/{case_id}/.
_ALL = [
    # --- Bucket 1 — raw. No entity may write; see JsonStore.ingest_raw. ---
    #
    # `table=None`: `table2.md` B1 is explicit that the manifest is "an ingest
    # input on disk, not a row" — every field it carries is already projected
    # into B2, and storing it again would be a second copy of facts B2 owns.
    _spec("case_manifest", 1, "singleton", "b1-raw/case_manifest.json", None, ()),

    # --- Bucket 2 — derived. `system` (the projection) and the profiler. ---
    # RENAMED from `client_metadata`, by way of a `scope=GLOBAL` singleton
    # `organization_metadata` that briefly existed here and no longer does.
    # `table2.md` § "One identity table, not two — resolved reversed": a
    # tenant database holds many cases across many clients, so `entity_type` /
    # `country` / `client_notes` moved back to being scoped by case, on this
    # same `case_metadata` row.
    _spec("case_metadata", 2, "singleton", "b2-derived/case_metadata.json", None, ("system",),
          table="case_metadata", scope=CASE),
    # SHAPE BRIDGE. On disk this is ONE document — `{case_id, records: [...]}`
    # — and `tools_read.py` reads it that way at three call sites. In Postgres it is one row per transaction, because a
    # transactions table that cannot be queried per-row answers nothing
    # (`table2.md` divergence #18). `explode_key` is how `PgStore` bridges the
    # two without either side changing: it writes `records[]` as N rows and
    # reads them back into the same envelope. The artifact stays a singleton.
    _spec("case_all_transactions", 2, "singleton", "b2-derived/case_all_transactions.json",
          "transaction_id", ("system",),
          table="case_all_transactions", id_column="transaction_id", scope=CASE,
          explode_key="records"),
    _spec("file_profiles", 2, "record", "b2-derived/file_profiles/{id}.json", "file_id",
          ("system", "profiler"),
          table="file_profiles", id_column="file_id", scope=CASE),
    # NEW — `table2.md` Bucket 2. One relationship between files on two sides,
    # with its params. `recon_repo.py` is the only writer of its runs, rows,
    # combinations and matches; the generic store only ever sees the
    # definition (this spec) and the read-only report view below.
    _spec("file_relationship", 2, "record", "b2-derived/file_relationship/{id}.json", "id",
          ("system",),
          table="file_relationship", id_column="id", scope=CASE),
    # RENAMED from `recon_data_definition`, then REPURPOSED — `table2.md` now
    # calls this table the MATCH row (recon-crux § 6), not a definition.
    # `recon_repo.py` is the only writer (`make_match` / `undo_match` /
    # `accept_match` / `reject_match`); it is registered here so the bucket
    # guardrails and `REF_TYPE_OF` still apply to it.
    _spec("recon_data", 2, "record", "b2-derived/recon_data/{id}/definition.json", "id",
          ("system", "agent-recon"),
          table="recon_data", id_column="id", scope=CASE),
    # Keyed by `append_note_id`, not an integer — seq is derived. See PgStore.
    _spec("append_note_accrued", 2, "log", "b2-derived/append_note_accrued.jsonl",
          "append_note_id",
          ("profiler", "human", "orchestrator", "agent-recon", "system"),
          table="append_note_accrued", id_column="append_note_id", scope=CASE),

    # --- Bucket 3 — case state. ---
    _spec("recon_plan", 3, "record", "b3-state/recon_plan/{id}.json", "id",
          ("orchestrator", "agent-recon"),
          table="recon_plan", id_column="id", scope=CASE),
    # OPEN: `agent-task.md` ①.1 omits `intent-classifier` from this set, but
    # ⑩ gives it a question to write — when a free-text answer is ambiguous it
    # must ask WHICH question was answered, and ambiguity resolving to a guess
    # is the failure that corrupts a thread's evidence invisibly. It is a real
    # Entity in database.md with a legitimate reason to raise a question, so it
    # is added here and flagged rather than the write being attributed to the
    # orchestrator, which would be a lie about provenance.
    _spec("questions", 3, "record", "b3-state/questions/{id}.json", "id",
          ("orchestrator", "agent-recon", "profiler", "human", "intent-classifier"),
          table="questions", id_column="id", scope=CASE),
    _spec("case_state_working_notes", 3, "log", "b3-state/case_state_working_notes/{id}.jsonl",
          "id", ("agent-recon", "profiler", "orchestrator"),
          table="case_state_working_notes", id_column="id", scope=CASE),

    # --- Bucket 4 — session memory. ---
    _spec("turns", 4, "log", "b4-session/{session}/turns.jsonl", None,
          ("human", "orchestrator", "intent-classifier"),
          table="turns", id_column="turn_id", scope=SESSION),
    _spec("session_metadata", 4, "singleton", "b4-session/{session}/session_metadata.json", None,
          ("system",),
          table="session_metadata", scope=SESSION),
    _spec("chat_compaction", 4, "singleton", "b4-session/{session}/chat_compaction.json", None,
          ("system",),
          table="chat_compaction", scope=SESSION),
    _spec("recon_agent_submitTo_orch", 4, "record",
          "b4-session/{session}/recon_agent_submitTo_orch/{id}.json", "task_id", ("agent-recon",),
          table="recon_agent_submitto_orch", id_column="task_id", scope=SESSION),
    _spec("orch_state", 4, "singleton",
          "b4-session/{session}/orch/threads/{thread}/orch_state.json", None,
          ("orchestrator", "system"),
          table="orch_state", scope=THREAD),
    # `round` is the cursor — one row per orchestrator round on this thread.
    _spec("orch_state_accrued", 4, "log",
          "b4-session/{session}/orch/threads/{thread}/orch_state_accrued.jsonl", None, ("system",),
          table="orch_state_accrued", seq_column="round", scope=THREAD),
    # The live feed — ONE document per thread holding the whole feed so far,
    # overwritten on every tool call by `activity.py`'s `ActivityFeed`. A
    # singleton like `orch_state`, not a log like the artifact above it: there
    # is nothing to fold, just a running list kept in memory and rewritten
    # whole, far more often than once a round commits.
    _spec("orch_activity", 4, "singleton",
          "b4-session/{session}/orch/threads/{thread}/orch_activity.json", None, ("system",),
          table="orch_activity", scope=THREAD),
    _spec("session_stop_requests", 4, "singleton",
          "b4-session/{session}/session_stop_requests.json", None,
          ("system", "orchestrator"),
          table="session_stop_requests", scope=SESSION),

    # --- Bucket 5 — audit. Any entity may write; that is the point of a log. ---
    # The one artifact whose SQL table has a real `seq bigint identity`.
    _spec("llm_calls", 5, "log", "b5-audit/{session}/llm_calls.jsonl", None, (),
          table="llm_calls", seq_column="seq", scope=SESSION),
    # The harness's own control-flow trace — `orch/trace.py` is the only writer.
    # `seq_column="id"`, not `"seq"`: same real-identity mechanism as `llm_calls`
    # above, named `id` because this log is read back through by id (`make audit`),
    # not only joined on by a debugging session.
    _spec("orch_trace", 5, "log", "b5-audit/{session}/orch_trace.jsonl", None, (),
          table="orch_trace", seq_column="id", scope=SESSION),
    _spec("software_improvements", 5, "log", "b5-audit/{session}/software_improvements.jsonl",
          "id", (),
          table="software_improvements", id_column="improvement_id", scope=SESSION),
    _spec("orch_trace", 5, "log", "b5-audit/{session}/orch_trace.jsonl", None, (),
          table="orch_trace", seq_column="id", scope=SESSION),

    # --- Bucket 6 — deliverables. ---
    # RENAMED from `defects` — `table2.md` B6 calls the table `software_defects`,
    # matching `software_improvements` beside it.
    _spec("software_defects", 6, "record", "b6-deliverables/software_defects/{id}.json", "id",
          ("orchestrator", "system"),
          table="software_defects", id_column="id", scope=CASE),
    # `id_field="reply_id"`, matching `id_column`. These two carried BOTH an
    # `id` key and a `reply_id` key holding the same string; `id` is not a
    # column and Postgres rejected the write outright.
    _spec("orch_submitTo_user", 6, "record", "b6-deliverables/orch_submitTo_user/{id}.json",
          "reply_id", ("orchestrator",),
          table="orch_submitto_user", id_column="reply_id", scope=CASE),
    _spec("orch_submitTo_user_assembler_details", 6, "record",
          "b6-deliverables/orch_submitTo_user_assembler_details/{id}.json", "reply_id",
          ("system",),
          table="orch_submitto_user_assembler_details", id_column="reply_id", scope=CASE),
    # NEW — `table2.md` divergence #20 normalised `reply_chunks[]` out of the
    # reply record: at ~200 appends per reply an array column means 200
    # rewrites. Chunks are the source, `reply` the projection.
    _spec("orch_submitTo_user_streamingchunks", 6, "log",
          "b6-deliverables/orch_submitTo_user/{id}.chunks.jsonl", None, ("orchestrator",),
          table="orch_submitto_user_streamingchunks", id_column="reply_id", seq_column="seq",
          scope=CASE),

    # --- Identity — not case-scoped, not a bucket artifact. ---
    # `table2.md` B1 `users`: a PROJECTION OF CLERK, never an auth table.
    #
    # Bucket 1 with `writable_by=()` is not an oversight, and it resolves
    # `table2.md`'s own ⚠️ #1 ("it sits in Bucket 1 by request, and Bucket 1's
    # own rule rejects it"). The rule is that no *entity* may write B1 — and no
    # entity does: rows arrive from Clerk, which is an external source exactly
    # like a raw workbook. The Clerk sync therefore writes it through the
    # ingest path (`JsonStore.ingest_raw` / `PgStore.ingest_raw`), never
    # `write()`, which keeps the entity ban absolute and still lets the
    # webhook do its job. That is the same seam `case_manifest` already uses.
    _spec("users", 1, "record", "b1-raw/users/{id}.json", "user_id", (),
          table="users", id_column="user_id", scope=GLOBAL),

    # --- Bucket 7 — pipeline stage output (`table2.md` § Bucket 7). ---
    #
    # What the program EMITTED, as opposed to what the system CONCLUDED (B2).
    # Stored verbatim: a payload round-trips byte-equivalent, and a projection
    # that disagrees with one is a bug to find, not a fact to smooth over.
    #
    # `writable_by=("system",)` throughout — a stage is run by the harness, not
    # authored by an agent. The p1 four are per-workbook and keyed by their own
    # id (`fid-NNN`), because four workbooks make a bare file reference
    # ambiguous; the p2a2 nine are per-CASE, because p2a2 assembles every
    # workbook into one document and `case_id` already names it uniquely.
    _spec("p1_1_fidelity", 7, "record", "p1/{id}/1_fidelity.json", "id", ("system",),
          table="p1_1_fidelity", id_column="id", scope=CASE),
    _spec("p1_2_schema", 7, "record", "p1/{id}/2_schema.json", "id", ("system",),
          table="p1_2_schema", id_column="id", scope=CASE),
    _spec("p1_3_result", 7, "record", "p1/{id}/3_result.json", "id", ("system",),
          table="p1_3_result", id_column="id", scope=CASE),
    _spec("p1_4_clean", 7, "record", "p1/{id}/4_clean.json", "id", ("system",),
          table="p1_4_clean", id_column="id", scope=CASE),

    _spec("p2a2_0_case", 7, "singleton", "p2a2/0_case.json", None, ("system",),
          table="p2a2_0_case", scope=CASE),
    _spec("p2a2_1_records", 7, "singleton", "p2a2/1_records.json", None, ("system",),
          table="p2a2_1_records", scope=CASE),
    _spec("p2a2_2_records_dims", 7, "singleton", "p2a2/2_records_dims.json", None,
          ("system",), table="p2a2_2_records_dims", scope=CASE),
    _spec("p2a2_3_records_values", 7, "singleton", "p2a2/3_records_values.json", None,
          ("system",), table="p2a2_3_records_values", scope=CASE),
    _spec("p2a2_3_formula_edges", 7, "singleton", "p2a2/3_formula_edges.json", None,
          ("system",), table="p2a2_3_formula_edges", scope=CASE),
    _spec("p2a2_4_folded_shape", 7, "singleton", "p2a2/4_folded_shape.json", None,
          ("system",), table="p2a2_4_folded_shape", scope=CASE),
    _spec("p2a2_5_folded_shape", 7, "singleton", "p2a2/5_folded_shape.json", None,
          ("system",), table="p2a2_5_folded_shape", scope=CASE),
    _spec("p2a2_5_formula_edges", 7, "singleton", "p2a2/5_formula_edges.json", None,
          ("system",), table="p2a2_5_formula_edges", scope=CASE),
    _spec("p2a2_5_case_shape", 7, "singleton", "p2a2/5_case_shape.json", None,
          ("system",), table="p2a2_5_case_shape", scope=CASE),

    # The workbook itself. Bucket 1 and `writable_by=()` for the same reason
    # `case_manifest` and `users` are: the source is outside the system, so it
    # arrives through `ingest_raw`, never through an entity's `write()`.
    _spec("case_workbooks", 1, "record", "b1-raw/input/{id}", "file_id", (),
          table="case_workbooks", id_column="file_id", scope=CASE),
    # PDF/document source bytes use a separate raw artifact.  Keeping them out
    # of `case_workbooks` preserves the historical workbook contract while
    # giving Stackifier an immutable, case-scoped source of its own.
    _spec("case_documents", 1, "record", "b1-raw/documents/{id}", "document_id", (),
          table="case_documents", id_column="document_id", scope=CASE),

    # --- Canonical evidence boundary ---
    _spec("evidence_documents", 2, "record", "b2-derived/evidence_documents/{id}.json",
          "document_id", ("system",), table="evidence_documents", id_column="document_id", scope=CASE),
    _spec("evidence_items", 2, "record", "b2-derived/evidence_items/{id}.json",
          "evidence_id", ("system", "human"), table="evidence_items", id_column="evidence_id", scope=CASE),
    _spec("canonical_rows", 2, "record", "b2-derived/canonical_rows/{id}.json",
          "row_id", ("system", "human"), table="canonical_rows", id_column="row_id", scope=CASE),

    # --- Durable workflow runtime ---
    _spec("workflow_jobs", 4, "record", "b4-session/workflow_jobs/{id}.json",
          "job_id", ("system", "orchestrator"), table="workflow_jobs", id_column="job_id", scope=CASE),

    # --- Durable case deliverable ---
    _spec("signoff_reports", 6, "record", "b6-deliverables/signoff_reports/{id}.json",
          "report_id", ("system", "orchestrator", "human"), table="signoff_reports", id_column="report_id", scope=CASE),
]

# Read-only views. Registered separately from `_ALL` because they are not
# artifacts anyone writes — they are queries `table2.md` chose to name.
_VIEWS = [
    _spec("audit_trail", 5, "singleton", "", None, (),
          table="audit_trail", scope=CASE, read_only=True),
    _spec("case_overview", 2, "singleton", "", None, (),
          table="case_overview", scope=CASE, read_only=True),
    _spec("orch_findings_log", 4, "singleton", "", None, (),
          table="orch_findings_log", scope=CASE, read_only=True),
    _spec("assembler_closure_violations", 6, "singleton", "", None, (),
          table="assembler_closure_violations", scope=CASE, read_only=True),
    _spec("file_relationship_report", 2, "singleton", "", None, (),
          table="file_relationship_report", scope=CASE, read_only=True),
]

ARTIFACTS: dict[str, ArtifactSpec] = {s.name: s for s in _ALL + _VIEWS}

# Bucket 5 is *(any)* in the spec table, and bucket 1 is *(none)*. Both are the
# empty frozenset above, so they must be distinguished explicitly rather than by
# emptiness — see JsonStore._check_writable.
ANY_WRITER_BUCKETS = frozenset({5})
NO_WRITER_BUCKETS = frozenset({1})

# `reset --level X` clears these buckets. Three levels, each strictly wider
# than the last, and NONE of them includes Bucket 1 — the raw workbooks and the
# manifest are the only things in the system that cannot be regenerated.
#
# Expressed in BUCKETS rather than directory names because `PgStore` has no
# directories. `JsonStore` derives `b4-session/` &c. back out of the specs, so
# the two adapters cannot drift on what a level means.
RESET_LEVELS: dict[str, frozenset[int]] = {
    "session": frozenset({4, 5}),
    "state": frozenset({4, 5, 3}),
    "derived": frozenset({4, 5, 3, 2}),
}


def buckets_for_level(level: str) -> frozenset[int]:
    try:
        return RESET_LEVELS[level]
    except KeyError:
        raise ValueError(
            f"unknown reset level {level!r} — known: {', '.join(sorted(RESET_LEVELS))}"
        ) from None


# Pre-`table2.md` artifact names, kept resolvable so the ~40 existing call
# sites in `orch/`, `agents/` and `client-api/` keep working while they are
# migrated. These are NOT in `ARTIFACTS`: the canonical registry matches the
# database exactly, and this map is the one-way ramp off the old names.
#
# Delete an entry once its call sites are gone. `test_no_new_aliases` is what
# stops this growing into a permanent second vocabulary.
DEPRECATED_ALIASES: dict[str, str] = {
    "client_metadata": "case_metadata",      # merged, then un-merged; see the spec above
    "defects": "software_defects",           # renamed to match improvements
}


# artifact -> the ref_type a write to it produces, keyed by CANONICAL name.
# Lives here rather than in an adapter so `JsonStore` and `PgStore` cannot mint
# different References for the same write. Artifacts with no Reference form
# (logs, singletons nothing points at) are absent and produce None.
REF_TYPE_OF: dict[str, str] = {
    "recon_data": "recon",
    "file_profiles": "file",
    "file_relationship": "file-relationship",
    "recon_plan": "recon-plan",
    "questions": "question",
    "software_defects": "defect",
    "orch_submitTo_user": "reply",
    "software_improvements": "software-improvement",
    "case_metadata": "case",
}


def spec_for(artifact: str) -> ArtifactSpec:
    """Look up an artifact. A typo is a KeyError here, never a created file."""
    canonical = DEPRECATED_ALIASES.get(artifact, artifact)
    try:
        return ARTIFACTS[canonical]
    except KeyError:
        raise KeyError(
            f"unknown artifact {artifact!r} — "
            f"known: {', '.join(sorted(ARTIFACTS))}"
        ) from None
