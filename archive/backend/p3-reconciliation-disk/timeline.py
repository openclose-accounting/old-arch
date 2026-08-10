"""timeline.py — the derived audit_combined.json + timeline.md artifacts
(design.md §5.3, sim finding 14). Both are regenerated from `log/` + `work/`
ground truth, never hand-edited — disposable, like `snapshot/`.

Only works because the audit ordering invariant holds (finding 10): a
timeline generated from an out-of-order log would silently lie. This module
trusts `contracts.event.check_ordering` was already enforced at every
`AuditLog.append` call (session_store.py) and does not re-validate it —
that would be redundant, not defense in depth, since the log is
append-only and this reads it after the fact.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

_WHAT_LABELS = {
    "session_start": "Session started",
    "profiling_complete": "Profiling complete",
    "plan_drafted": "Coverage plan drafted",
    "plan_approved": "Coverage plan approved",
    "outcome": "Tie outcome",
    "hypothesis_committed": "Hypothesis committed",
    "hypothesis_proposed": "Hypothesis proposed",
    "parked": "Parked (question for recon)",
    "question_asked": "Question asked to human",
    "question_answered": "Question answered",
    "user_answer": "Human answer recorded",
    "session_closed": "Session closed",
}


def _tie_outcome(recon_dir: Path, entry: dict) -> Optional[tuple[Path, dict]]:
    """Infers which tie's outcome an audit entry refers to, from its own
    `tie_id` field — entries don't carry an explicit `source` path (the
    orchestrator writes `tie_id`, not a path), so this is real inference,
    not a lookup.

    v2 layout (live recon_runtime.py): one combined `work/tie/<id>.json`
    per tie — a round-major JSON array (each entry's own `round` +
    `dispatched_to` header, `3_outcome` nested inside) — this reads the
    highest `round`'s `3_outcome`. Falls back to v1's `work/tie/<id>/a<n>/
    3_outcome.json` per-attempt-folder layout, which no live writer produces
    any more — the legacy v1 orchestrator that did is archived, as is the
    session-0 tree it wrote. The fallback is kept only so the archived trees
    stay readable if replayed."""
    tie_id = entry.get("tie_id")
    if not tie_id:
        return None
    combined_path = recon_dir / "work" / "tie" / f"{tie_id}.json"
    if combined_path.exists():
        rounds = json.loads(combined_path.read_text())
        rounds = [r for r in rounds if "3_outcome" in r]
        if not rounds:
            return None
        latest = max(rounds, key=lambda r: r.get("round", 0))
        return combined_path, latest["3_outcome"]

    tie_dir = recon_dir / "work" / "tie" / tie_id
    if not tie_dir.exists():
        return None
    attempts = sorted((p.name for p in tie_dir.iterdir() if p.is_dir()),
                      key=lambda n: int(n.lstrip("a")))
    if not attempts:
        return None
    outcome_path = tie_dir / attempts[-1] / "3_outcome.json"
    if not outcome_path.exists():
        return None
    return outcome_path, json.loads(outcome_path.read_text())


def build_audit_combined(recon_dir: Path) -> list[dict]:
    """Merges log/audit_log.jsonl with the work/ artifact each entry
    references (where one is inferable), each entry annotated then its
    source file appended verbatim under `content` (spec §2.3)."""
    audit_path = recon_dir / "log" / "audit_log.jsonl"
    rows = [json.loads(l) for l in audit_path.read_text().splitlines() if l.strip()] \
        if audit_path.exists() else []

    combined = []
    for entry in rows:
        item = {"seq": entry["seq"], "ts": entry["ts"], "what": entry["what"],
               "produced_by": entry["produced_by"]}
        if "actor" in entry:
            item["actor"] = entry["actor"]
        result = _tie_outcome(recon_dir, entry)
        if result is not None:
            source_path, outcome_content = result
            item["source"] = str(source_path.relative_to(recon_dir))
            item["content"] = outcome_content
        else:
            item["content"] = {k: v for k, v in entry.items()
                              if k not in ("seq", "ts", "what", "produced_by", "actor")}
        combined.append(item)

    out_path = recon_dir / "audit_combined.json"
    out_path.write_text(json.dumps(combined, indent=2, default=str))
    return combined


def build_timeline_md(recon_dir: Path) -> str:
    """Phase-grouped, per-event narrative walkthrough (sim finding 14) —
    the audit log is the true chronological spine, but raw JSONL with
    seq-refs is not a reading surface. Regenerated, never hand-edited."""
    audit_path = recon_dir / "log" / "audit_log.jsonl"
    rows = [json.loads(l) for l in audit_path.read_text().splitlines() if l.strip()] \
        if audit_path.exists() else []

    lines = ["# Timeline", "", "Generated from `log/audit_log.jsonl` — regenerate, never hand-edit.", ""]
    for entry in rows:
        label = _WHAT_LABELS.get(entry["what"], entry["what"])
        detail_bits = []
        for key in ("tie_id", "hyp_id", "question_id", "case_id", "event_id", "verdict", "support"):
            if key in entry:
                detail_bits.append(f"{key}={entry[key]}")
        detail = " (" + ", ".join(detail_bits) + ")" if detail_bits else ""
        lines.append(f"- **seq {entry['seq']}** · {entry['ts']} · `{entry['produced_by']}` — {label}{detail}")

    out_path = recon_dir / "timeline.md"
    text = "\n".join(lines) + "\n"
    out_path.write_text(text)
    return text
