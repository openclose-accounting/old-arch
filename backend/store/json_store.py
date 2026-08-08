"""json_store.py — the JSON-file adapter over `sandbox/`.

The engine is files; the schema is `database.md`. Three things here are not
conveniences and must survive any rewrite:

1. **The root is a constructor argument.** No module-level path constant
   anywhere in this file. `orchestrator.py:44`'s `RECON_ROOT = CASE_ROOT /
   "p3" / "session-0"` is the counter-example — hardcoded, which is why it can
   only ever run once and refuses to clobber itself.
2. **Singleton writes are atomic** (tmp + `os.replace`). A crash mid-write must
   never leave a half-parsed `orch_state.json`, which is the one file the whole
   loop resumes from.
3. **`append()` allocates `seq` inside the store, under a lock**, held across
   read-tail → allocate → write. `services/p3-reconciliation/findings_log.py`
   does `seq = _last_seq() + 1` then `open("a")` with no lock — two appends
   read the same tail and collide. That is R-51, and it is nearly free here.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import threading
from pathlib import Path
from typing import Any, Callable

from .layout import ANY_WRITER_BUCKETS, NO_WRITER_BUCKETS, ArtifactSpec, spec_for
from .port import BucketViolation, NotFound, UnknownArtifact
from .refs import Reference

# artifact -> the ref_type a write to it produces. Artifacts with no Reference
# form (logs, singletons that nothing points at) are absent and return None.
_REF_TYPE_OF: dict[str, str] = {
    "recon_data_definition": "recon",
    "file_profiles": "file",
    "transaction_group": "transaction-group",
    "recon_plan": "recon-plan",
    "questions": "question",
    "defects": "defect",
    "orch_submitTo_user": "reply",
    "software_improvements": "software-improvement",
    "case_metadata": "case",
}


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")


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
        case-scoped. The only non-bucket path the store exposes; ② snapshots
        the registry and tie catalogue into it by version."""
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
            out = []
            for line in path.read_text().splitlines():
                if not line.strip():
                    continue
                entry = json.loads(line)
                if entry.get("seq", 0) > since:
                    out.append(entry)
            return out
        if not path.exists():
            raise NotFound(f"{artifact} {id or ''} not found at {path.relative_to(self.root)}")
        return json.loads(path.read_text())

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
        return sorted(
            p.name[: -len(suffix)] for p in base.iterdir()
            if p.is_file() and p.name.endswith(suffix)
        )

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
        rt = _REF_TYPE_OF.get(artifact)
        if rt and id:
            ref = Reference(rt, id)
        self._notify(artifact, ref, case_id=case_id, thread=thread)
        return ref

    def ingest_raw(self, artifact: str, record: dict, *, case_id: str) -> None:
        """Bucket 1 ingestion — the projection loading raw input.

        # OPEN: `agent-task.md` ①.1 gives `case_manifest` `writable_by: (none)`,
        # which is right for entities (B1 is not agent-writable) but leaves ②'s
        # "copied verbatim to b1-raw/case_manifest.json" unimplementable through
        # write(). This method keeps the entity ban absolute — no `by_entity`
        # can reach B1 — while letting the loader do its job. Raised for review.
        """
        spec = self._spec(artifact)
        if spec.bucket != 1:
            raise ValueError(f"ingest_raw is Bucket 1 only; {artifact} is Bucket {spec.bucket}")
        path = self._path(spec, case_id=case_id, id=None, session=None, thread=None)
        self._atomic_write(path, json.dumps(record, indent=2, default=str))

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
        # store's to assign and never the caller's.
        with self._lock_for(path):
            path.parent.mkdir(parents=True, exist_ok=True)
            last = 0
            if path.exists():
                for line in path.read_text().splitlines():
                    if line.strip():
                        last = max(last, json.loads(line).get("seq", 0))
            entry["seq"] = last + 1
            with path.open("a") as f:
                f.write(json.dumps(entry, default=str) + "\n")
                f.flush()
                os.fsync(f.fileno())
            seq = entry["seq"]

        self._notify(artifact, None, case_id=case_id, thread=thread)
        return seq

    # ------------------------------------------------------------- subscribe --

    def subscribe(self, fn: Callable[[str, "Reference | None"], None], *,
                  artifact: str | None = None, case_id: str | None = None,
                  thread: str | None = None) -> None:
        self._subs.append((fn, {"artifact": artifact, "case_id": case_id, "thread": thread}))

    def _notify(self, artifact: str, ref: Reference | None, *,
                case_id: str, thread: str | None) -> None:
        """Synchronous, in-process, and fired BEFORE the write returns — so
        "the write is the trigger" (R-48) holds with no message bus.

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
