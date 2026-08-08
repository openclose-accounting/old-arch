"""layout.py — the artifact registry. The single source of path/bucket truth.

One `ArtifactSpec` per artifact, transcribed from `notes/agent-task.md` ①.1,
which is itself `notes/database.md`'s bucket table made mechanical. Every other
module names an artifact from this table; nothing else composes a path.

`writable_by` is what turns "B1/B2 are not agent-writable" from a convention
into something the store catches. An entity outside the set raises
`BucketViolation` on write.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ArtifactSpec:
    name: str                    # what callers pass, e.g. "recon_data_results"
    bucket: int                  # 1..6
    kind: str                    # "singleton" | "record" | "log"
    path: str                    # template: {case_id} {session} {thread} {id}
    id_field: str | None         # the record's own id key, e.g. "id", "file_id"
    writable_by: frozenset[str]  # Entity values allowed to write; empty = none

    def __post_init__(self) -> None:
        if self.kind not in ("singleton", "record", "log"):
            raise ValueError(f"{self.name}: bad kind {self.kind!r}")
        if self.kind in ("record",) and "{id}" not in self.path:
            raise ValueError(f"{self.name}: record kind needs {{id}} in path")
        if self.kind == "singleton" and "{id}" in self.path:
            raise ValueError(f"{self.name}: singleton must not take an {{id}}")


def _spec(name, bucket, kind, path, id_field, writable_by) -> ArtifactSpec:
    return ArtifactSpec(name, bucket, kind, path, id_field, frozenset(writable_by))


# Paths are relative to <root>/cases/{case_id}/.
_ALL = [
    # --- Bucket 1 — raw. No entity may write; see JsonStore.ingest_raw. ---
    _spec("case_manifest", 1, "singleton", "b1-raw/case_manifest.json", None, ()),

    # --- Bucket 2 — derived. `system` (the projection) and the profiler. ---
    _spec("case_metadata", 2, "singleton", "b2-derived/case_metadata.json", None, ("system",)),
    _spec("client_metadata", 2, "singleton", "b2-derived/client_metadata.json", None, ("system",)),
    _spec("case_all_transactions", 2, "singleton", "b2-derived/case_all_transactions.json",
          "transaction_id", ("system",)),
    _spec("recon_data_report", 2, "singleton", "b2-derived/recon_data_report.json", None,
          ("system",)),
    _spec("file_profiles", 2, "record", "b2-derived/file_profiles/{id}.json", "file_id",
          ("system", "profiler")),
    _spec("recon_data_definition", 2, "record", "b2-derived/recon_data/{id}/definition.json", "id",
          ("system",)),
    _spec("recon_data_results", 2, "log", "b2-derived/recon_data/{id}/results.jsonl", None,
          ("subA-recon", "subA-crosstie", "system")),
    _spec("transaction_group", 2, "record", "b2-derived/transaction_group/{id}.json", "id",
          ("system",)),
    _spec("append_note_accrued", 2, "log", "b2-derived/append_note_accrued.jsonl",
          "append_note_id",
          ("profiler", "human", "orchestrator", "agent-recon", "system")),

    # --- Bucket 3 — case state. ---
    _spec("recon_plan", 3, "record", "b3-state/recon_plan/{id}.json", "id",
          ("orchestrator", "agent-recon")),
    # OPEN: `agent-task.md` ①.1 omits `intent-classifier` from this set, but
    # ⑩ gives it a question to write — when a free-text answer is ambiguous it
    # must ask WHICH question was answered, and ambiguity resolving to a guess
    # is the failure that corrupts a thread's evidence invisibly. It is a real
    # Entity in database.md with a legitimate reason to raise a question, so it
    # is added here and flagged rather than the write being attributed to the
    # orchestrator, which would be a lie about provenance.
    _spec("questions", 3, "record", "b3-state/questions/{id}.json", "id",
          ("orchestrator", "agent-recon", "profiler", "human", "intent-classifier")),
    _spec("case_state_working_notes", 3, "log", "b3-state/case_state_working_notes/{id}.jsonl",
          "id", ("agent-recon", "profiler", "orchestrator")),

    # --- Bucket 4 — session memory. ---
    _spec("turns", 4, "log", "b4-session/{session}/turns.jsonl", None,
          ("human", "orchestrator", "intent-classifier")),
    _spec("session_metadata", 4, "singleton", "b4-session/{session}/session_metadata.json", None,
          ("system",)),
    _spec("chat_compaction", 4, "singleton", "b4-session/{session}/chat_compaction.json", None,
          ("system",)),
    _spec("recon_agent_submitTo_orch", 4, "record",
          "b4-session/{session}/recon_agent_submitTo_orch/{id}.json", "task_id", ("agent-recon",)),
    _spec("orch_state", 4, "singleton",
          "b4-session/{session}/orch/threads/{thread}/orch_state.json", None,
          ("orchestrator", "system")),
    _spec("orch_state_accrued", 4, "log",
          "b4-session/{session}/orch/threads/{thread}/orch_state_accrued.jsonl", None, ("system",)),

    # --- Bucket 5 — audit. Any entity may write; that is the point of a log. ---
    _spec("llm_calls", 5, "log", "b5-audit/{session}/llm_calls.jsonl", None, ()),
    _spec("software_improvements", 5, "log", "b5-audit/{session}/software_improvements.jsonl",
          "id", ()),

    # --- Bucket 6 — deliverables. ---
    _spec("defects", 6, "record", "b6-deliverables/defects/{id}.json", "id",
          ("orchestrator", "system")),
    _spec("orch_submitTo_user", 6, "record", "b6-deliverables/orch_submitTo_user/{id}.json", "id",
          ("orchestrator",)),
    _spec("orch_submitTo_user_assembler_details", 6, "record",
          "b6-deliverables/orch_submitTo_user_assembler_details/{id}.json", "id", ("system",)),
]

ARTIFACTS: dict[str, ArtifactSpec] = {s.name: s for s in _ALL}

# Bucket 5 is *(any)* in the spec table, and bucket 1 is *(none)*. Both are the
# empty frozenset above, so they must be distinguished explicitly rather than by
# emptiness — see JsonStore._check_writable.
ANY_WRITER_BUCKETS = frozenset({5})
NO_WRITER_BUCKETS = frozenset({1})


def spec_for(artifact: str) -> ArtifactSpec:
    """Look up an artifact. A typo is a KeyError here, never a created file."""
    try:
        return ARTIFACTS[artifact]
    except KeyError:
        raise KeyError(
            f"unknown artifact {artifact!r} — "
            f"known: {', '.join(sorted(ARTIFACTS))}"
        ) from None
