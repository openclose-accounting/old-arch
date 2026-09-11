"""refs.py — Reference, the closed ref_type list, and the resolver registry.

`Reference` is frozen because `notes/database.md` is explicit that it must be
"comparable and hashable as a unit" — which is also why `ref_id` stays a
delimited string (`file-001!Sheet1!AL`) rather than becoming a nested object.

`RESOLVERS` ships empty here and is populated in ④ by the read tools, so the
read-tool set and the resolver registry are the same object rather than two
lists that can disagree. `test_every_ref_type_has_a_resolver` is what holds
that closed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class Reference:
    ref_type: str
    ref_id: str

    def __post_init__(self) -> None:
        if self.ref_type not in REF_TYPES and self.ref_type not in TAG_TYPES:
            raise ValueError(
                f"unknown ref_type {self.ref_type!r} — "
                f"a new one is a design decision, not an implementation detail"
            )

    def as_dict(self) -> dict:
        return {"ref_type": self.ref_type, "ref_id": self.ref_id}

    @classmethod
    def from_dict(cls, d: dict) -> "Reference":
        return cls(d["ref_type"], d["ref_id"])

    def __str__(self) -> str:
        return f"{self.ref_type}:{self.ref_id}"


# Exactly these 18. The literal list is repeated in the test on purpose: two
# copies that must be edited together is the mechanism, not an oversight.
# `transaction-group` -> `file-relationship` (T13): the value pipeline (T1/T2)
# removed `transaction_group` outright; a task's `produced[]` and a
# `match_review` question's `blocks[]` both name a relationship instead.
REF_TYPES: tuple[str, ...] = (
    "recon", "recon-plan", "transaction", "file-relationship", "working-note",
    "append-note", "defect", "file", "column", "cell", "objective", "gap",
    "task", "question", "turn", "reply", "software-improvement", "case",
)

# Same shape, but these are typed VALUES, not records: the id *is* the value,
# there is nothing to fetch, and they are exempt from the closure test.
TAG_TYPES: tuple[str, ...] = ("date", "tender", "measure")

# ref_type -> callable(ref, store=..., ctx=...) -> record. Populated in ④.
RESOLVERS: dict[str, Callable[..., Any]] = {}


def register_resolver(ref_type: str) -> Callable:
    """Decorator used by ④'s read tools to claim a ref_type."""
    if ref_type not in REF_TYPES:
        raise ValueError(f"cannot register a resolver for unknown ref_type {ref_type!r}")

    def _wrap(fn: Callable) -> Callable:
        RESOLVERS[ref_type] = fn
        return fn

    return _wrap


class UnresolvableReference(Exception):
    """No resolver, or the resolver could not find the record."""


def resolve(ref: Reference, *, store, ctx: dict | None = None) -> Any:
    """Resolve a Reference and record the read in `fetched[]` itself (M-23),
    so it cannot be forgotten at a call site.

    `value_hash` only for Bucket 2 — the record is immutable, so it is its own
    value. Full `value` is captured for Bucket 3, which is mutable state.
    """
    if ref.ref_type in TAG_TYPES:
        return ref.ref_id  # the id *is* the value

    fn = RESOLVERS.get(ref.ref_type)
    if fn is None:
        raise UnresolvableReference(
            f"no resolver registered for ref_type {ref.ref_type!r} — "
            f"a Reference the orch cannot follow is a dead pointer"
        )
    record = fn(ref, store=store, ctx=ctx or {})
    if record is None:
        raise UnresolvableReference(f"{ref} did not resolve to a record")

    if ctx is not None and "fetched" in ctx:
        entry = {"ref_type": ref.ref_type, "ref_id": ref.ref_id}
        if ctx.get("for_gap"):
            entry["for_gap"] = ctx["for_gap"]
        bucket = _BUCKET_OF.get(ref.ref_type)
        if bucket == 2:
            entry["value_hash"] = _hash(record)
        elif bucket == 3:
            entry["value"] = record
        ctx["fetched"].append(entry)
    return record


# Which bucket a ref_type's record lives in — decides value vs value_hash above.
_BUCKET_OF: dict[str, int] = {
    "recon": 2, "transaction": 2, "file-relationship": 2, "append-note": 2,
    "file": 2, "column": 2, "cell": 2, "case": 2,
    "recon-plan": 3, "working-note": 3, "question": 3,
    "objective": 4, "gap": 4, "task": 4, "turn": 4,
    "defect": 6, "reply": 6, "software-improvement": 5,
}


def _hash(obj: Any) -> str:
    import hashlib
    import json
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, default=str).encode()
    ).hexdigest()
