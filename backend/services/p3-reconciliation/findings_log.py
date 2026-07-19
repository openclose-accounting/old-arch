"""findings_log.py — the blackboard (design.md §8). Sub-agents never report
into anyone's context and never write shared files; a worker *returns* its
outcome and the orchestrator commits a digest here (single writer preserved).
agent_recon cursor-reads the tail at each cycle.

Digest discipline: a few hundred bytes per entry, `detail` pointers into
`work/tie/`. `dedup_key` collapses repeat findings into a status transition
(finding 12) instead of a new row.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from contracts.findings import FindingEntry, transition_status


class FindingsLog:
    def __init__(self, path: Path):
        self.path = path

    def _last_seq(self) -> int:
        rows = self.read_all()
        return rows[-1]["seq"] if rows else 0

    def append(self, entry: FindingEntry) -> int:
        entry.seq = self._last_seq() + 1
        with self.path.open("a") as f:
            f.write(json.dumps(entry.as_dict()) + "\n")
        return entry.seq

    def find_by_dedup_key(self, dedup_key: list) -> Optional[dict]:
        for row in reversed(self.read_all()):
            if row.get("dedup_key") == dedup_key:
                return row
        return None

    def emit_finding(self, *, ts: str, source: str, cell: str, defect_class: str,
                     detail_text: str, severity: str) -> dict:
        """`emit_finding` tool (suba_tie/profiler): dedup-keyed. A repeat on
        the same key transitions status (finding 12) rather than duplicating."""
        dedup_key = [source, cell, defect_class]
        existing = self.find_by_dedup_key(dedup_key)
        if existing is not None:
            return existing  # caller uses transition_status_for() to advance it
        entry = FindingEntry(seq=0, ts=ts, type="finding", source=source, severity=severity,
                             status="open", dedup_key=dedup_key,
                             extra={"cell": cell, "defect_class": defect_class, "detail_text": detail_text})
        self.append(entry)
        return entry.as_dict()

    def transition_status_for(self, dedup_key: list, new_status: str, *, ts: str, note: str = "") -> dict:
        """Advances an existing finding's status (finding 12) — appended as
        a NEW jsonl row (the log is append-only) but the same dedup_key, so
        readers fold it into one logical finding by taking the latest row
        per dedup_key."""
        existing = self.find_by_dedup_key(dedup_key)
        if existing is None:
            raise ValueError(f"no existing finding for dedup_key={dedup_key}")
        carry = {k: v for k, v in existing.items()
                if k not in ("seq", "ts", "type", "source", "severity", "status", "dedup_key")}
        entry = FindingEntry(seq=0, ts=ts, type="finding", source=existing["source"],
                             severity=existing["severity"], status=existing.get("status", "open"),
                             dedup_key=dedup_key, extra=carry)
        transition_status(entry, new_status)
        if note:
            entry.extra["note"] = note
        self.append(entry)
        return entry.as_dict()

    def append_row(self, row: dict) -> int:
        """For non-`finding`-type rows (tie_outcome, hypothesis_proposed,
        residual_correlation, question_for_recon, user_answer) that don't
        need dedup/status — caller supplies the full row minus `seq`."""
        seq = self._last_seq() + 1
        row = {"seq": seq, **row}
        with self.path.open("a") as f:
            f.write(json.dumps(row) + "\n")
        return seq

    def read_all(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]

    def read_since(self, cursor: int) -> list[dict]:
        return [r for r in self.read_all() if r["seq"] > cursor]
