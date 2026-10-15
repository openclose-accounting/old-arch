"""Findings-log entries stored in `log/findings_log.jsonl`.

Each entry is a short summary. Its `detail` field points to the full record in
`work/tie/`.

`status` records changes to an existing finding. Deduplication must preserve
those changes instead of dropping them as duplicates.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

SEVERITIES = ("blocking", "warning", "cosmetic")
STATUS_TRANSITIONS = {
    "open": ("confirmed_defect", "explained", "fixed_by_client"),
    "confirmed_defect": (),
    "explained": (),
    "fixed_by_client": (),
}


@dataclass
class FindingEntry:
    """One sequenced finding, outcome, hypothesis, or residual summary."""

    seq: int
    ts: str
    type: str  # "finding" | "tie_outcome" | "hypothesis_proposed" | "residual_correlation" | ...
    source: str = ""
    severity: Optional[str] = None
    status: str = "open"
    dedup_key: list = field(default_factory=list)
    detail: Optional[str] = None
    extra: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.severity is not None and self.severity not in SEVERITIES:
            raise ValueError(f"unknown severity {self.severity!r} (expected {SEVERITIES})")

    def as_dict(self) -> dict:
        d = {"seq": self.seq, "ts": self.ts, "type": self.type}
        if self.source:
            d["source"] = self.source
        if self.severity:
            d["severity"] = self.severity
        if self.type == "finding":
            d["status"] = self.status
        if self.dedup_key:
            d["dedup_key"] = self.dedup_key
        if self.detail:
            d["detail"] = self.detail
        d.update(self.extra)
        return d


def transition_status(entry: FindingEntry, new_status: str) -> None:
    """Validated status transition (finding 12) — raises on an invalid hop
    so a bug can't silently corrupt the lifecycle."""
    allowed = STATUS_TRANSITIONS.get(entry.status, ())
    if new_status not in allowed:
        raise ValueError(f"cannot transition finding status {entry.status!r} -> {new_status!r} "
                          f"(allowed: {allowed})")
    entry.status = new_status
