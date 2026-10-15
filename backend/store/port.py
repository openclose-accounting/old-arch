"""port.py — the Store protocol.

No paths, cursors, file handles or `Path` objects appear in any signature.
`since` is a **seq**, not a byte offset, which is what keeps this
implementable by a SQL-backed adapter.
"""

from __future__ import annotations

from typing import Any, Callable, Protocol, Sequence, runtime_checkable

from .refs import Reference


class StoreError(Exception):
    """Base for every store-level failure."""


class FileDeletionConflict(StoreError):
    """A file cannot be deleted without invalidating durable case history."""


class NotFound(StoreError):
    """A record or singleton that was asked for does not exist.

    Deliberately not `None`: a `None` meaning "absent" gets confused with a
    `None` meaning "this field is null" inside one call site.
    """


class BucketViolation(StoreError):
    """An entity tried to write an artifact its bucket does not allow.

    This is the quarantine as code — the orchestrator writing case data is a
    bug, and this is where it surfaces.
    """


class UnknownArtifact(KeyError):
    """A typo'd artifact name. Never results in a created file."""


@runtime_checkable
class Store(Protocol):
    """Storage operations shared by the JSON and Postgres adapters."""

    def read(self, artifact: str, *, case_id: str, id: str | None = None,
             session: str | None = None, thread: str | None = None,
             since: int = 0) -> Any:
        """Logs return entries with `seq > since`; records and singletons
        return the parsed object. A missing record raises `NotFound`."""
        ...

    def exists(self, artifact: str, *, case_id: str, id: str | None = None,
               session: str | None = None, thread: str | None = None) -> bool:
        """Presence without the payload. Both adapters already had this; it was
        missing from the protocol, which is how call sites ended up testing for
        a *file* instead (`recon_bridge`'s manifest check)."""
        ...

    def list_ids(self, artifact: str, *, case_id: str,
                 session: str | None = None, thread: str | None = None) -> list[str]:
        """List record IDs within the artifact's case/session/thread scope."""
        ...

    def read_many(self, artifact: str, ids: Sequence[str], *, case_id: str,
                  session: str | None = None, thread: str | None = None) -> list[Any]:
        """Read multiple records in one store operation, preserving id order.

        Missing records are omitted. This is intentionally a batch primitive:
        callers that need strict completeness can compare the returned ids.
        """
        ...

    def list_threads(self, *, case_id: str, session: str) -> list[str]:
        """Which orchestrator threads exist on this case+session.

        Not expressible through `list_ids`: `thread` is a SCOPE, not an id —
        it appears in the path/primary key of `orch_state`, never as a record
        id. Two call sites walked the threads directory to answer this, which
        is the only reason they needed a filesystem."""
        ...

    def write(self, artifact: str, record: dict, *, case_id: str, by_entity: str,
              id: str | None = None, session: str | None = None,
              thread: str | None = None) -> Reference:
        """Validate and persist one record, returning its typed reference."""
        ...

    def replace_file_transactions(self, *, case_id: str, file_id: str,
                                   records: list[dict],
                                   by_entity: str = "system") -> None:
        """Replace one source file's transaction rows without touching others.

        `case_all_transactions` is exposed as one logical case document but is
        exploded into rows in Postgres.  A normal singleton write therefore
        cannot be used when another file's rows already participate in a
        reconciliation foreign key.
        """
        ...

    def append(self, artifact: str, entry: dict, *, case_id: str, by_entity: str,
               id: str | None = None, session: str | None = None,
               thread: str | None = None) -> int:
        """Returns the seq the store allocated."""
        ...

    def claim_turn(self, *, case_id: str, session: str, turn_id: str,
                   by_thread: str, lease_seconds: int = 300) -> bool:
        """Mark a turn handled, and say whether THIS caller is the one that did.

        A compare-and-set, not a flag write. The disk original was a
        read-modify-write of the whole log with a plain boolean — two workers
        both read `false` and both proceed, which is exactly the race
        `turns.handled_by` (a claiming *thread* id, not a bool) was put in the
        schema to prevent. Returns False when someone else already holds it.

        The one mutation in an otherwise append-only log, and it is deliberate:
        the claim is state about a turn, not another event in the stream. A
        stale claim may be recovered after `lease_seconds` so a worker crash
        does not strand the turn forever.
        """
        ...

    def request_stop(self, *, case_id: str, session: str, turn_id: str,
                     requested_by: str) -> None:
        """Request cancellation of one in-flight user turn.

        The request is durable and scoped to the exact turn so a late worker
        cannot accidentally stop a newer message in the same session.
        """
        ...

    def is_stop_requested(self, *, case_id: str, session: str,
                          turn_id: str) -> bool:
        """Return whether cancellation was requested for this exact turn."""
        ...

    def clear_stop_request(self, *, case_id: str, session: str,
                           turn_id: str) -> None:
        """Mark a stop request handled without deleting its audit state."""
        ...

    def create_workflow_job(self, *, case_id: str, record: dict,
                            by_entity: str = "system") -> bool:
        """Insert one workflow job if its idempotent identity is new."""
        ...

    def claim_workflow_job(self, *, case_id: str, job_id: str,
                           lease_owner: str, lease_seconds: int = 300) -> bool:
        """Atomically claim queued/retryable or expired work."""
        ...

    def update_workflow_job(self, *, case_id: str, job_id: str,
                            patch: dict, lease_owner: str | None = None) -> bool:
        """Update a job, optionally only while owned by the lease holder."""
        ...

    def create_document_review_event(self, *, case_id: str, record: dict,
                                    by_entity: str = "human") -> bool:
        """Insert one review event, ignoring an already-used idempotency key."""
        ...

    def reset(self, *, case_id: str, level: str) -> None:
        """Discard this case's work down to `level` (see layout.RESET_LEVELS).

        Never touches Bucket 1: the raw workbooks and the manifest are the one
        thing that cannot be regenerated, so every level stops above them.
        """
        ...

    def subscribe(self, fn: Callable[[str, "Reference | None"], None], *,
                  artifact: str | None = None, case_id: str | None = None,
                  thread: str | None = None) -> None:
        """Register a callback for matching record changes in this Store."""
        ...
