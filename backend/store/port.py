"""port.py — the Store protocol.

No paths, cursors, file handles or `Path` objects appear in any signature.
`since` is a **seq**, not a byte offset, which is what keeps this
implementable on SQL later (`notes/agent-task.md` ①.2).
"""

from __future__ import annotations

from typing import Any, Callable, Protocol, runtime_checkable

from .refs import Reference


class StoreError(Exception):
    """Base for every store-level failure."""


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
    def read(self, artifact: str, *, case_id: str, id: str | None = None,
             session: str | None = None, thread: str | None = None,
             since: int = 0) -> Any:
        """Logs return entries with `seq > since`; records and singletons
        return the parsed object. A missing record raises `NotFound`."""
        ...

    def list_ids(self, artifact: str, *, case_id: str,
                 session: str | None = None, thread: str | None = None) -> list[str]:
        ...

    def write(self, artifact: str, record: dict, *, case_id: str, by_entity: str,
              id: str | None = None, session: str | None = None,
              thread: str | None = None) -> Reference:
        ...

    def append(self, artifact: str, entry: dict, *, case_id: str, by_entity: str,
               id: str | None = None, session: str | None = None,
               thread: str | None = None) -> int:
        """Returns the seq the store allocated."""
        ...

    def subscribe(self, fn: Callable[[str, "Reference | None"], None], *,
                  artifact: str | None = None, case_id: str | None = None,
                  thread: str | None = None) -> None:
        ...
