"""json_store.py — the JSON-file adapter over `sandbox/`.

This adapter stores records as files. The artifact schema is defined in
`layout.py`. Three things here are not
conveniences and must survive any rewrite:

1. **The root is a constructor argument.** No module-level path constant
   anywhere in this file. An earlier orchestrator hardcoded its run directory,
   which is
   why it could only ever run once, refused to clobber itself, and rebuilt the
   repo's `cases/` tree as a side effect of running the test suite.
2. **Singleton writes are atomic** (tmp + `os.replace`). A crash mid-write must
   never leave a half-parsed `orch_state.json`, which is the one file the whole
   loop resumes from.
3. **`append()` allocates `seq` inside the store, under a lock**, held across
   read-tail → allocate → write. The earlier findings logger calculated a
   sequence number and appended without a lock — two appends could
   read the same tail and collide. That is, and it is nearly free here.
"""

from __future__ import annotations

import datetime as _dt
import base64
import json
import os
import shutil
import threading
from pathlib import Path
from typing import Any, Callable, Sequence

from .layout import (
    ANY_WRITER_BUCKETS,
    ARTIFACTS,
    NO_WRITER_BUCKETS,
    REF_TYPE_OF,
    ArtifactSpec,
    buckets_for_level,
    spec_for,
)
from .port import BucketViolation, NotFound, UnknownArtifact
from .refs import Reference


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")


def _parse_timestamp(value: str | None) -> _dt.datetime | None:
    if not value:
        return None
    try:
        parsed = _dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)


def _timestamp_expired(value: str | None) -> bool:
    parsed = _parse_timestamp(value)
    return parsed is None or parsed <= _dt.datetime.now(_dt.timezone.utc)


def _timestamp_due(value: str | None) -> bool:
    parsed = _parse_timestamp(value)
    return parsed is None or parsed <= _dt.datetime.now(_dt.timezone.utc)


# ---------------------------------------------------------------- blobs --
#
# `case_workbooks.content` is a workbook — real bytes, and the one artifact
# whose payload is not text. Postgres has `bytea` and takes it directly; JSON
# does not, and `json.dumps(..., default=str)` silently turned a workbook into
# its Python REPR ("b'PK\x03\x04...'"), which parses back as a string that is
# not the file. Round-trip broken, and quietly: the write succeeded and the
# corruption only showed up when openpyxl was handed the result.
#
# Base64, marked by a reserved `_b64` key listing which fields were encoded, so
# the record describes its own encoding rather than the reader having to know
# which artifacts carry blobs.

_B64_KEY = "_b64"


def _encode_blobs(record: dict) -> dict:
    blobs = [k for k, v in record.items() if isinstance(v, (bytes, bytearray))]
    if not blobs:
        return record
    out = dict(record)
    for k in blobs:
        out[k] = base64.b64encode(bytes(out[k])).decode("ascii")
    out[_B64_KEY] = sorted(blobs)
    return out


def _decode_blobs(record):
    if not isinstance(record, dict) or _B64_KEY not in record:
        return record
    out = dict(record)
    for k in out.pop(_B64_KEY):
        if isinstance(out.get(k), str):
            out[k] = base64.b64decode(out[k])
    return out


class JsonStore:
    """A `Store` over a directory tree. One root, passed in, never a constant."""

    def __init__(self, root: Path | str):
        self.root = Path(root)
        self._locks: dict[Path, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._subs: list[tuple[Callable, dict]] = []

    # ---------------------------------------------------------------- paths --

    @property
    def config_root(self) -> Path:
        """`sandbox/config/` — outside the buckets because it is not
        case-scoped. The only non-bucket path the store exposes; snapshots
        the registry into it by version."""
        return self.root / "config"

    def _case_root(self, case_id: str) -> Path:
        return self.root / "cases" / case_id

    def _path(self, spec: ArtifactSpec, *, case_id: str, id: str | None,
              session: str | None, thread: str | None) -> Path:
        tmpl = spec.path
        if "{id}" in tmpl:
            if not id:
                raise ValueError(f"{spec.name} needs an id")
            tmpl = tmpl.replace("{id}", id)
        if "{session}" in tmpl:
            if not session:
                raise ValueError(f"{spec.name} needs a session")
            tmpl = tmpl.replace("{session}", session)
        if "{thread}" in tmpl:
            if not thread:
                raise ValueError(f"{spec.name} needs a thread")
            tmpl = tmpl.replace("{thread}", thread)
        return self._case_root(case_id) / tmpl

    def _lock_for(self, path: Path) -> threading.Lock:
        with self._locks_guard:
            if path not in self._locks:
                self._locks[path] = threading.Lock()
            return self._locks[path]

    # ------------------------------------------------------------- guardrails --

    @staticmethod
    def _spec(artifact: str) -> ArtifactSpec:
        try:
            return spec_for(artifact)
        except KeyError as e:
            raise UnknownArtifact(str(e)) from None

    @staticmethod
    def _check_writable(spec: ArtifactSpec, by_entity: str) -> None:
        if spec.bucket in ANY_WRITER_BUCKETS:
            return
        if spec.bucket in NO_WRITER_BUCKETS:
            raise BucketViolation(
                f"{spec.name} is Bucket {spec.bucket} (raw) — no entity may write it. "
                f"Use JsonStore.ingest_raw() from the projection."
            )
        if by_entity not in spec.writable_by:
            raise BucketViolation(
                f"{by_entity!r} may not write {spec.name!r} "
                f"(Bucket {spec.bucket}; allowed: {', '.join(sorted(spec.writable_by))})"
            )

    # ------------------------------------------------------------------ read --

    def read(self, artifact: str, *, case_id: str, id: str | None = None,
             session: str | None = None, thread: str | None = None,
             since: int = 0) -> Any:
        spec = self._spec(artifact)
        path = self._path(spec, case_id=case_id, id=id, session=session, thread=thread)
        if spec.kind == "log":
            if not path.exists():
                return []
            key = spec.seq_column or "seq"
            out = []
            for line in path.read_text().splitlines():
                if not line.strip():
                    continue
                entry = json.loads(line)
                if (entry.get(key) or 0) > since:
                    out.append(entry)
            return out
        if not path.exists():
            raise NotFound(f"{artifact} {id or ''} not found at {path.relative_to(self.root)}")
        return _decode_blobs(json.loads(path.read_text()))

    def exists(self, artifact: str, *, case_id: str, id: str | None = None,
               session: str | None = None, thread: str | None = None) -> bool:
        spec = self._spec(artifact)
        return self._path(spec, case_id=case_id, id=id, session=session, thread=thread).exists()

    def list_ids(self, artifact: str, *, case_id: str,
                 session: str | None = None, thread: str | None = None) -> list[str]:
        spec = self._spec(artifact)
        if "{id}" not in spec.path:
            return []
        head, _, tail = spec.path.partition("{id}")
        base = self._case_root(case_id) / head
        if "{session}" in str(base):
            base = Path(str(base).replace("{session}", session or ""))
        if "{thread}" in str(base):
            base = Path(str(base).replace("{thread}", thread or ""))
        if not base.exists():
            return []
        # tail is either "/definition.json"-style (id is a directory) or ".json".
        if tail.startswith("/"):
            return sorted(p.name for p in base.iterdir() if p.is_dir())
        suffix = tail
        # An EMPTY tail means the id is the whole filename, extension and all —
        # `case_workbooks` is `b1-raw/input/{id}`. Slicing by `-len("")` is
        # `name[:0]`, so every id came back as the empty string: a real list of
        # files that reported itself as a list of nothings.
        return sorted(
            (p.name[: -len(suffix)] if suffix else p.name) for p in base.iterdir()
            if p.is_file() and p.name.endswith(suffix)
        )

    def read_many(self, artifact: str, ids: Sequence[str], *, case_id: str,
                  session: str | None = None, thread: str | None = None) -> list[Any]:
        spec = self._spec(artifact)
        if spec.kind != "record":
            raise ValueError(f"read_many only supports record artifacts: {artifact}")
        requested_ids = list(dict.fromkeys(ids))
        records: dict[str, Any] = {}
        for record_id in requested_ids:
            try:
                records[record_id] = self.read(
                    artifact, case_id=case_id, id=record_id,
                    session=session, thread=thread,
                )
            except NotFound:
                continue
        return [records[record_id] for record_id in requested_ids if record_id in records]

    def list_threads(self, *, case_id: str, session: str) -> list[str]:
        """Derived from `orch_state`'s own path template, not a second copy of
        it — `{thread}`'s parent directory IS the thread set."""
        head, _, _ = spec_for("orch_state").path.partition("{thread}")
        base = self._case_root(case_id) / head.replace("{session}", session)
        if not base.is_dir():
            return []
        return sorted(p.name for p in base.iterdir() if p.is_dir())

    # ----------------------------------------------------------------- write --

    def write(self, artifact: str, record: dict, *, case_id: str, by_entity: str,
              id: str | None = None, session: str | None = None,
              thread: str | None = None) -> Reference | None:
        spec = self._spec(artifact)
        if spec.kind == "log":
            raise ValueError(f"{artifact} is a log — use append()")
        self._check_writable(spec, by_entity)

        if spec.kind == "record" and id is None and spec.id_field:
            id = record.get(spec.id_field)
        path = self._path(spec, case_id=case_id, id=id, session=session, thread=thread)

        record = dict(record)
        record.setdefault("created_at", _now())
        if spec.bucket != 1:
            record.setdefault("by_entity", by_entity)

        self._atomic_write(path, json.dumps(record, indent=2, default=str))

        ref = None
        # `spec.name`, not `artifact` — a deprecated alias must mint the same
        # Reference as its canonical name.
        rt = REF_TYPE_OF.get(spec.name)
        if rt and id:
            ref = Reference(rt, id)
        self._notify(artifact, ref, case_id=case_id, thread=thread)
        return ref

    def replace_file_transactions(self, *, case_id: str, file_id: str,
                                  records: list[dict],
                                  by_entity: str = "system") -> None:
        """Replace only one file's rows in the logical transaction document."""
        spec = self._spec("case_all_transactions")
        self._check_writable(spec, by_entity)
        path = self._path(spec, case_id=case_id, id=None, session=None, thread=None)
        with self._lock_for(path):
            existing: list[dict] = []
            if path.exists():
                existing = json.loads(path.read_text()).get("records", [])
            kept = [row for row in existing if row.get("file_id") != file_id]
            merged = {"case_id": case_id, "records": kept + list(records)}
            merged.setdefault("created_at", _now())
            self._atomic_write(path, json.dumps(merged, indent=2, default=str))
        self._notify("case_all_transactions", None, case_id=case_id, thread=None)

    def ingest_raw(self, artifact: str, record: dict, *, case_id: str,
                   id: str | None = None) -> None:
        """Bucket 1 ingestion — the projection loading raw input.

        # OPEN: `case_manifest` has no writable entity in the storage layout,
        # which is right for entities (B1 is not agent-writable) but leaves ②'s
        # "copied verbatim to b1-raw/case_manifest.json" unimplementable through
        # write(). This method keeps the entity ban absolute — no `by_entity`
        # can reach B1 — while letting the loader do its job. Raised for review.
        """
        spec = self._spec(artifact)
        if spec.bucket != 1:
            raise ValueError(f"ingest_raw is Bucket 1 only; {artifact} is Bucket {spec.bucket}")
        # `users` and `case_workbooks` are record-kind B1 artifacts, so they
        # need an id exactly as `write()` does. Without this the file adapter
        # could ingest the manifest and nothing else, while `PgStore` ingested
        # all three — a divergence test_parity.py caught on its first run.
        if spec.kind == "record" and id is None and spec.id_field:
            id = record.get(spec.id_field)
        path = self._path(spec, case_id=case_id, id=id, session=None, thread=None)
        self._atomic_write(path, json.dumps(_encode_blobs(record), indent=2, default=str))

    def _atomic_write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text)
        os.replace(tmp, path)

    # ---------------------------------------------------------------- append --

    def append(self, artifact: str, entry: dict, *, case_id: str, by_entity: str,
               id: str | None = None, session: str | None = None,
               thread: str | None = None) -> int:
        spec = self._spec(artifact)
        if spec.kind != "log":
            raise ValueError(f"{artifact} is a {spec.kind} — use write()")
        self._check_writable(spec, by_entity)

        path = self._path(spec, case_id=case_id, id=id, session=session, thread=thread)
        entry = dict(entry)
        entry.setdefault("created_at", _now())
        if spec.bucket != 1:
            entry.setdefault("by_entity", by_entity)

        # The whole read-tail -> allocate -> write is inside the lock. This is
        # the fix for findings_log.py's collision, and it is why seq is the
        # store's to assign and never the caller's — UNLESS the caller already
        # supplied one, mirroring `PgStore._next_seq`'s own rule (a plain
        # domain-integer seq_column, e.g. `orch_state_accrued.round`, is
        # respected as given; only a column with no caller value gets one
        # allocated). `spec.seq_column` names WHICH key that is — `"seq"` for
        # every log that predates this, so their behaviour is unchanged; a
        # different name (`orch_trace.id`) is this table's own real-identity
        # column, allocated the same way `llm_calls.seq` always has been.
        key = spec.seq_column or "seq"
        with self._lock_for(path):
            path.parent.mkdir(parents=True, exist_ok=True)
            if entry.get(key) is None:
                last = 0
                if path.exists():
                    for line in path.read_text().splitlines():
                        if line.strip():
                            last = max(last, json.loads(line).get(key) or 0)
                entry[key] = last + 1
            with path.open("a") as f:
                f.write(json.dumps(entry, default=str) + "\n")
                f.flush()
                os.fsync(f.fileno())
            seq = entry[key]

        self._notify(artifact, None, case_id=case_id, thread=thread)
        return seq

    # ------------------------------------------------------------ claim/reset --

    def claim_turn(self, *, case_id: str, session: str, turn_id: str,
                   by_thread: str, lease_seconds: int = 300) -> bool:
        """Compare-and-set on `handled_by`. See `port.Store.claim_turn`.

        Rewriting the log is the file engine's only way to express an update,
        so it stays — but it happens under the same per-path lock `append()`
        uses (so a claim and an append cannot interleave) and through
        `_atomic_write` (so a crash mid-rewrite cannot truncate the log, which
        the original `path.write_text` could).
        """
        spec = self._spec("turns")
        path = self._path(spec, case_id=case_id, id=None, session=session, thread=None)
        with self._lock_for(path):
            rows = []
            if path.exists():
                rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
            target = next((r for r in rows if r.get("turn_id") == turn_id), None)
            if target is None:
                raise NotFound(f"turn {turn_id!r} not found in {session} of case {case_id!r}")
            if target.get("handled_by") and not self._lease_expired(
                target.get("handled_at"), lease_seconds
            ):
                return False
            target["handled_by"] = by_thread
            target["handled_at"] = _now()
            self._atomic_write(
                path, "\n".join(json.dumps(r, default=str) for r in rows) + "\n")
            return True

    def request_stop(self, *, case_id: str, session: str, turn_id: str,
                     requested_by: str) -> None:
        existing = None
        try:
            existing = self.read("session_stop_requests", case_id=case_id,
                                 session=session)
        except NotFound:
            pass
        if existing and existing.get("turn_id") == turn_id and not existing.get("cleared_at"):
            return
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
        return request.get("turn_id") == turn_id and not request.get("cleared_at")

    def clear_stop_request(self, *, case_id: str, session: str,
                           turn_id: str) -> None:
        try:
            request = self.read("session_stop_requests", case_id=case_id,
                                session=session)
        except NotFound:
            return
        if request.get("turn_id") != turn_id or request.get("cleared_at"):
            return
        self.write(
            "session_stop_requests",
            {**request, "cleared_at": _now()},
            case_id=case_id, by_entity="system", session=session,
        )

    def create_workflow_job(self, *, case_id: str, record: dict,
                            by_entity: str = "system") -> bool:
        """Create a job atomically, including its idempotency key.

        The directory lock covers all job ids for a case, so two callers using
        different deterministic ids cannot bypass the unique idempotency rule.
        """
        spec = self._spec("workflow_jobs")
        self._check_writable(spec, by_entity)
        job_id = str(record.get("job_id") or "")
        idem = str(record.get("idempotency_key") or "")
        if not job_id or not idem:
            raise ValueError("workflow jobs require job_id and idempotency_key")
        path = self._path(spec, case_id=case_id, id=job_id, session=None, thread=None)
        guard = self._lock_for(self._case_root(case_id) / "b4-session" / "workflow_jobs")
        with guard:
            path.parent.mkdir(parents=True, exist_ok=True)
            for existing in path.parent.glob("*.json"):
                try:
                    payload = json.loads(existing.read_text())
                except (OSError, json.JSONDecodeError):
                    continue
                if payload.get("idempotency_key") == idem:
                    return False
            payload = dict(record)
            payload.setdefault("created_at", _now())
            payload["updated_at"] = payload.get("updated_at", payload["created_at"])
            payload.setdefault("by_entity", by_entity)
            self._atomic_write(path, json.dumps(payload, indent=2, default=str))
        self._notify("workflow_jobs", None, case_id=case_id, thread=None)
        return True

    def claim_workflow_job(self, *, case_id: str, job_id: str,
                           lease_owner: str, lease_seconds: int = 300) -> bool:
        spec = self._spec("workflow_jobs")
        path = self._path(spec, case_id=case_id, id=job_id, session=None, thread=None)
        with self._lock_for(path):
            if not path.exists():
                raise NotFound(f"workflow job {job_id!r} not found")
            job = json.loads(path.read_text())
            status = job.get("status")
            eligible = status in {"queued", "retryable_failure"}
            expired = status in {"claimed", "running"} and _timestamp_expired(job.get("lease_expires_at"))
            if not (eligible or expired):
                return False
            if status == "retryable_failure" and not _timestamp_due(job.get("next_retry_at")):
                return False
            now = _dt.datetime.now(_dt.timezone.utc)
            job.update({
                "status": "claimed",
                "lease_owner": lease_owner,
                "lease_expires_at": (now + _dt.timedelta(seconds=max(1, lease_seconds))).isoformat(),
                "attempt_count": int(job.get("attempt_count") or 0) + 1,
                "updated_at": now.isoformat(),
            })
            self._atomic_write(path, json.dumps(job, indent=2, default=str))
            return True

    def update_workflow_job(self, *, case_id: str, job_id: str,
                            patch: dict, lease_owner: str | None = None) -> bool:
        spec = self._spec("workflow_jobs")
        path = self._path(spec, case_id=case_id, id=job_id, session=None, thread=None)
        allowed = {"status", "phase", "lease_owner", "lease_expires_at", "next_retry_at",
                   "error_code", "result_reference", "parameters"}
        unknown = set(patch) - allowed
        if unknown:
            raise ValueError(f"unknown workflow job fields: {', '.join(sorted(unknown))}")
        with self._lock_for(path):
            if not path.exists():
                raise NotFound(f"workflow job {job_id!r} not found")
            job = json.loads(path.read_text())
            if lease_owner is not None and job.get("lease_owner") != lease_owner:
                return False
            job.update(patch)
            job["updated_at"] = _now()
            self._atomic_write(path, json.dumps(job, indent=2, default=str))
            return True

    def create_document_review_event(self, *, case_id: str, record: dict,
                                    by_entity: str = "human") -> bool:
        """Insert an append-only review event under the case audit lock."""
        spec = self._spec("document_review_events")
        self._check_writable(spec, by_entity)
        event_id = str(record.get("event_id") or "")
        idempotency_key = str(record.get("idempotency_key") or "")
        if not event_id or not idempotency_key:
            raise ValueError("document review events require event_id and idempotency_key")
        guard = self._lock_for(self._case_root(case_id) / "b5-audit" / "document_review_events")
        path = self._path(spec, case_id=case_id, id=event_id, session=None, thread=None)
        with guard:
            path.parent.mkdir(parents=True, exist_ok=True)
            for existing in path.parent.glob("*.json"):
                try:
                    payload = json.loads(existing.read_text())
                except (OSError, json.JSONDecodeError):
                    continue
                if payload.get("idempotency_key") == idempotency_key:
                    return False
            payload = dict(record)
            payload.setdefault("created_at", _now())
            payload.setdefault("by_entity", by_entity)
            self._atomic_write(path, json.dumps(payload, indent=2, default=str))
        self._notify("document_review_events", None, case_id=case_id, thread=None)
        return True

    @staticmethod
    def _lease_expired(value: str | None, lease_seconds: int) -> bool:
        if not value:
            return True
        try:
            claimed_at = _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return True
        now = _dt.datetime.now(_dt.timezone.utc)
        return now - claimed_at >= _dt.timedelta(seconds=max(0, lease_seconds))

    @staticmethod
    def _dirs_for(buckets: frozenset[int]) -> set[str]:
        """The top-level directories those buckets live in, read back off the
        specs. `{"b4-session", "b5-audit"}` for a session reset — but nobody
        types those strings twice."""
        return {spec.path.split("/", 1)[0]
                for spec in ARTIFACTS.values()
                if spec.bucket in buckets and spec.path}

    def reset(self, *, case_id: str, level: str) -> None:
        buckets = buckets_for_level(level)
        assert not (buckets & NO_WRITER_BUCKETS), "reset must never include Bucket 1"
        case = self._case_root(case_id)
        # Compared before and after, not merely asserted present: a case that
        # has not been ingested yet has no `b1-raw/` at all, and the original
        # form of this check ("b1-raw exists, or the case does not") failed on
        # one — asserting the precondition rather than the invariant.
        raw = case / "b1-raw"
        had_raw = raw.exists()
        for name in sorted(self._dirs_for(buckets)):
            shutil.rmtree(case / name, ignore_errors=True)
        assert raw.exists() == had_raw, "reset must never touch b1-raw"

    # ------------------------------------------------------------- subscribe --

    def subscribe(self, fn: Callable[[str, "Reference | None"], None], *,
                  artifact: str | None = None, case_id: str | None = None,
                  thread: str | None = None) -> None:
        self._subs.append((fn, {"artifact": artifact, "case_id": case_id, "thread": thread}))

    def _notify(self, artifact: str, ref: Reference | None, *,
                case_id: str, thread: str | None) -> None:
        """Synchronous, in-process, and fired BEFORE the write returns — so
        "the write is the trigger" () holds with no message bus.

        A subscriber that raises must not corrupt the write: the write has
        already landed, so every subscriber runs and the first error is
        re-raised afterwards.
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
            except BaseException as e:  # noqa: BLE001 — deliberately broad; see docstring
                first_error = first_error or e
        if first_error is not None:
            raise first_error
