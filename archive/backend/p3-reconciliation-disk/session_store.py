"""session_store.py — one of the single-writer file stores (design.md
"Services"): atomic snapshot writes, the audit log (with the ordering
invariant enforced at append, finding 10), the events inbox, and the chat
log. The orchestrator is the sole writer of everything here.

Layout (p3-recon-spec.md §2), rooted at `cases/<case_id>/recon/`:
    log/audit_log.jsonl · log/events_inbox.jsonl · log/chat.jsonl
    log/session_history.jsonl
    snapshot/session.json
"""

from __future__ import annotations

import datetime as _dt
import json
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from contracts.event import OrderingViolation, check_ordering
from contracts.session import SessionSnapshot


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).isoformat()


class AuditLog:
    """`log/audit_log.jsonl` — the decision log. Enforces finding 10's
    ordering invariant (seq == append == wall-clock == causal) at every
    append; a same-instant commit is fine as long as seq still strictly
    increases (the tiebreak the simulation's review pass needed)."""

    def __init__(self, path: Path):
        self.path = path
        self._last_ts: Optional[str] = None
        self._last_seq: Optional[int] = None
        if path.exists():
            for line in path.read_text().splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                self._last_ts, self._last_seq = row["ts"], row["seq"]

    def append(self, seq: int, *, what: str, produced_by: str, actor: str = "",
               **extra) -> dict:
        ts = now_iso()
        check_ordering(self._last_ts, self._last_seq, ts, seq)
        row = {"seq": seq, "ts": ts, "what": what, "produced_by": produced_by}
        if actor:
            row["actor"] = actor
        row.update(extra)
        with self.path.open("a") as f:
            f.write(json.dumps(row) + "\n")
        self._last_ts, self._last_seq = ts, seq
        return row

    def next_seq(self) -> int:
        return (self._last_seq or 0) + 1

    def read_all(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]


class EventsInbox:
    """`log/events_inbox.jsonl` — mailbox: raw human inputs, pre-validation.
    Consumed by cursor; never edited. platform-api's only session write path
    is appending here."""

    def __init__(self, path: Path):
        self.path = path

    def append(self, event: dict) -> None:
        with self.path.open("a") as f:
            f.write(json.dumps(event) + "\n")

    def read_all(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]

    def read_since(self, cursor: int) -> list[dict]:
        return self.read_all()[cursor:]


class ChatLog:
    """`log/chat.jsonl` — presentation stream: user turns, agent replies,
    narration. Deterministic-template narration is written straight here by
    the orchestrator; agent_chat's replies also land here."""

    def __init__(self, path: Path):
        self.path = path

    def append(self, row: dict) -> None:
        with self.path.open("a") as f:
            f.write(json.dumps(row) + "\n")

    def read_all(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]


class SessionStore:
    """`snapshot/session.json` (view, atomic tmp+rename) +
    `log/session_history.jsonl` (accrual — every revision, never destroyed).
    Derived fields (`findings_summary`/`wake_count`/`dispatch_count`) are
    recomputed-and-compared on every write, never trusted as a carried copy
    (finding 11) — `derive_fn` is supplied by the caller (the orchestrator),
    which is the only place that can see `log/`+`work/` in full."""

    def __init__(self, snapshot_path: Path, history_path: Path):
        self.snapshot_path = snapshot_path
        self.history_path = history_path

    def load(self) -> Optional[dict]:
        if not self.snapshot_path.exists():
            return None
        return json.loads(self.snapshot_path.read_text())

    def write(self, snapshot: SessionSnapshot, *, derived: dict) -> dict:
        d = snapshot.as_dict(derived=derived)
        tmp = self.snapshot_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(d, indent=2))
        tmp.replace(self.snapshot_path)
        with self.history_path.open("a") as f:
            f.write(json.dumps(d) + "\n")
        return d
