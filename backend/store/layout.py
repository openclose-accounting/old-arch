"""Registry of stored records, their scope, permissions, and database mapping.

Each artifact is declared once here. Both storage adapters use this registry,
so file-backed and database-backed records share the same names and scope.
"""

from __future__ import annotations

from dataclasses import dataclass

# Scope tuples list the keys required to address each artifact. An empty scope
# identifies a database-wide record.
CASE = ("case_id",)
SESSION = ("case_id", "session_id")
THREAD = ("case_id", "session_id", "thread")
GLOBAL: tuple[str, ...] = ()


@dataclass(frozen=True)
class ArtifactSpec:
    """Storage, scope, and write-permission contract for one record type."""

    name: str                    # what callers pass, e.g. "recon_data_results"
    bucket: int                  # Internal storage group; not a workflow stage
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


# Paths are relative to <root>/cases/{case_id}/ for the file-backed adapter.
_ALL = [
    # Uploaded source records enter through the dedicated ingest path.
    _spec("case_manifest", 1, "singleton", "b1-raw/case_manifest.json", None, ()),

    # Case metadata and extracted source rows are system-managed projections.
    _spec("case_metadata", 2, "singleton", "b2-derived/case_metadata.json", None, ("system",),
          table="case_metadata", scope=CASE),
    # The file adapter stores all transactions in one document; Postgres stores
    # one row per transaction. `explode_key` keeps the public record shape alike.
    _spec("case_all_transactions", 2, "singleton", "b2-derived/case_all_transactions.json",
          "transaction_id", ("system",),
          table="case_all_transactions", id_column="transaction_id", scope=CASE,
          explode_key="records"),
    _spec("file_profiles", 2, "record", "b2-derived/file_profiles/{id}.json", "file_id",
          ("system", "profiler"),
          table="file_profiles", id_column="file_id", scope=CASE),
    # A relationship defines which source files are compared and how.
    _spec("file_relationship", 2, "record", "b2-derived/file_relationship/{id}.json", "id",
          ("system",),
          table="file_relationship", id_column="id", scope=CASE),
    # Reconciliation results are written through the reconciliation repository.
    _spec("recon_data", 2, "record", "b2-derived/recon_data/{id}/definition.json", "id",
          ("system", "agent-recon"),
          table="recon_data", id_column="id", scope=CASE),
    # Keyed by `append_note_id`, not an integer — seq is derived. See PgStore.
    _spec("append_note_accrued", 2, "log", "b2-derived/append_note_accrued.jsonl",
          "append_note_id",
          ("profiler", "human", "orchestrator", "agent-recon", "system"),
          table="append_note_accrued", id_column="append_note_id", scope=CASE),

    # Case-level workflow state.
    _spec("recon_plan", 3, "record", "b3-state/recon_plan/{id}.json", "id",
          ("orchestrator", "agent-recon"),
          table="recon_plan", id_column="id", scope=CASE),
    # The intent classifier may create a question when a user's answer needs
    # clarification; recording its true writer preserves provenance.
    _spec("questions", 3, "record", "b3-state/questions/{id}.json", "id",
          ("orchestrator", "agent-recon", "profiler", "human", "intent-classifier"),
          table="questions", id_column="id", scope=CASE),
    _spec("case_state_working_notes", 3, "log", "b3-state/case_state_working_notes/{id}.jsonl",
          "id", ("agent-recon", "profiler", "orchestrator"),
          table="case_state_working_notes", id_column="id", scope=CASE),

    # Conversation and agent-session state.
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

    # Audit records and model-call history.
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

    # Reports and other user-facing deliverables.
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
    # Streamed reply chunks are stored separately to avoid rewriting the reply
    # record as each chunk arrives.
    _spec("orch_submitTo_user_streamingchunks", 6, "log",
          "b6-deliverables/orch_submitTo_user/{id}.chunks.jsonl", None, ("orchestrator",),
          table="orch_submitto_user_streamingchunks", id_column="reply_id", seq_column="seq",
          scope=CASE),

    # User identity is synchronized from the authentication provider. It is
    # not an application credential or authentication source of truth.
    _spec("users", 1, "record", "b1-raw/users/{id}.json", "user_id", (),
          table="users", id_column="user_id", scope=GLOBAL),

    # Spreadsheet extraction outputs are stored verbatim for review and replay.
    # Extraction results are per workbook. Preparation results cover the whole
    # case because they combine all workbooks.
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

    # The workbook itself. Source records have no entity writer for the same reason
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

    # Append-only human review history. The current row projection may be
    # corrected, but this event record is never edited or deleted independently.
    _spec("document_review_events", 5, "record", "b5-audit/document_review_events/{id}.json",
          "event_id", ("system", "human"), table="document_review_events",
          id_column="event_id", scope=CASE),

    # --- Durable workflow runtime ---
    _spec("workflow_jobs", 4, "record", "b4-session/workflow_jobs/{id}.json",
          "job_id", ("system", "orchestrator"), table="workflow_jobs", id_column="job_id", scope=CASE),

    # --- Durable case deliverable ---
    _spec("signoff_reports", 6, "record", "b6-deliverables/signoff_reports/{id}.json",
          "report_id", ("system", "orchestrator", "human"), table="signoff_reports", id_column="report_id", scope=CASE),
]

# Read-only views are queries, not writable artifacts.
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

# These storage groups distinguish unrestricted writers from source records,
# which no application actor may write directly.
ANY_WRITER_BUCKETS = frozenset({5})
NO_WRITER_BUCKETS = frozenset({1})

# Reset levels remove progressively broader sets of derived state. Uploaded
# source records are never included because they cannot be regenerated.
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


# Old artifact names remain aliases for callers that have not been migrated.
# They do not define new records or database tables.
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
