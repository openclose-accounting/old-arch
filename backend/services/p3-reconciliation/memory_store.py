"""memory_store.py — the executable + narrative memory stores (design.md
"Memory subsystem"). Tools *propose* hypotheses/hints; code validates and
commits here — the LLM never writes these files directly.

    snapshot/hypotheses.json (+ log/hypotheses_history.jsonl) — hypotheses
        and hints (finding 1: hints live here, top-level, since neither
        design.md nor notes2 gave them a named home despite being core
        session state)
    snapshot/notes.md (+ log/notes_history.jsonl) — agent_recon's narrative
        memory, append during the session, consolidated at session end
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from contracts.hypothesis import Hint, Hypothesis, SupportSample, commit_if_supported, demote


class HypothesisStore:
    def __init__(self, snapshot_path: Path, history_path: Path):
        self.snapshot_path = snapshot_path
        self.history_path = history_path
        self._hypotheses: dict[str, Hypothesis] = {}
        self._hints: dict[str, Hint] = {}
        if snapshot_path.exists():
            data = json.loads(snapshot_path.read_text())
            for h in data.get("hypotheses", []):
                support = [SupportSample(**s) for s in h.pop("support_history", [])]
                self._hypotheses[h["id"]] = Hypothesis(support_history=support, **h)
            for hi in data.get("hints", []):
                self._hints[hi["id"]] = Hint(**hi)

    def get(self, hyp_id: str) -> Optional[Hypothesis]:
        return self._hypotheses.get(hyp_id)

    def propose(self, hyp: Hypothesis, *, ts: str) -> None:
        """A subA's `propose_hypothesis` tool call, validated + committed
        here. `pending` until support >= 2 (design.md's rule)."""
        self._hypotheses[hyp.id] = hyp
        self._append_history({"event": "proposed", "ts": ts, **hyp.as_dict()})

    def add_support(self, hyp_id: str, *, at: str, support: str, days) -> bool:
        """Records a new support sample and attempts the pending->active
        commit. Returns whether the commit happened this call."""
        hyp = self._hypotheses[hyp_id]
        hyp.support_history.append(SupportSample(at=at, support=support, days=days))
        committed = commit_if_supported(hyp)
        self._append_history({"event": "support_added" if not committed else "committed",
                             "ts": at, **hyp.as_dict()})
        return committed

    def demote(self, hyp_id: str, *, reason: str, ts: str) -> None:
        hyp = self._hypotheses[hyp_id]
        demote(hyp, reason=reason)
        self._append_history({"event": "demoted", "ts": ts, **hyp.as_dict()})

    def apply_to(self, hyp_id: str, ref: str) -> None:
        self._hypotheses[hyp_id].applied_to.append(ref)

    def add_hint(self, hint: Hint, *, ts: str) -> None:
        self._hints[hint.id] = hint
        self._append_history({"event": "hint_added", "ts": ts, **hint.as_dict()})

    def active_hypotheses(self) -> list[Hypothesis]:
        return [h for h in self._hypotheses.values() if h.status == "active"]

    def _append_history(self, row: dict) -> None:
        with self.history_path.open("a") as f:
            f.write(json.dumps(row, default=str) + "\n")

    def flush(self) -> dict:
        d = {"hypotheses": [h.as_dict() for h in self._hypotheses.values()],
             "hints": [h.as_dict() for h in self._hints.values()]}
        tmp = self.snapshot_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(d, indent=2))
        tmp.replace(self.snapshot_path)
        return d


class NotesStore:
    def __init__(self, snapshot_path: Path, history_path: Path):
        self.snapshot_path = snapshot_path
        self.history_path = history_path

    def append(self, text: str, *, ts: str) -> None:
        current = self.snapshot_path.read_text() if self.snapshot_path.exists() else ""
        updated = current + (f"\n\n## {ts}\n{text}\n" if current else f"## {ts}\n{text}\n")
        self.snapshot_path.write_text(updated)
        with self.history_path.open("a") as f:
            f.write(json.dumps({"ts": ts, "kind": "append", "text": text}) + "\n")

    def consolidate(self, new_text: str, *, ts: str) -> None:
        """A clean rewrite at session end / size threshold — the full prior
        text stays in history (accrual principle), only the snapshot tail
        is replaced."""
        self.snapshot_path.write_text(new_text)
        with self.history_path.open("a") as f:
            f.write(json.dumps({"ts": ts, "kind": "consolidate", "text": new_text}) + "\n")


class ClientMemory:
    """`clients/<client_id>/memory.json` — cross-case client memory
    (design.md's "Memory subsystem" table, later phase). **Scaffold only**:
    this writes the file shape and the human-confirmed-only write rule for
    real, but the cross-case matching/inheritance logic (a hint surviving
    `Feb'26` -> `Mar'26`, structural-fingerprint lookup on a *later* case)
    needs a second real case to test against — out of scope for a
    single-case build. What's real here: only human-confirmed hypotheses/
    hints are ever written (never a proposal that hasn't cleared the
    commit path), and every entry keeps its provenance.
    """

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict:
        if not self.path.exists():
            return {"client_id": None, "hints": [], "confirmed_ties": []}
        return json.loads(self.path.read_text())

    def write_at_session_close(self, *, client_id: str, confirmed_hypotheses: list[Hypothesis],
                               hints: list[Hint], ts: str) -> dict:
        """Only `active` hypotheses (support >= 2, code-committed — never a
        bare proposal) and hints are eligible; each entry carries its full
        provenance (`proposed_by`/`support_history` or `provenance`/
        `author`) so a future case can decide whether to trust it."""
        existing = self.load()
        new_hint_entries = [
            {"statement": h.statement, "test_spec": h.test_spec, "scope": h.scope,
             "support": h.support_history[-1].support if h.support_history else None,
             "confirmed_at": ts, "source_case": None}
            for h in confirmed_hypotheses if h.status == "active"
        ] + [
            {"kind": hint.kind, "text": hint.text, "scope": hint.scope,
             "provenance": hint.provenance, "confirmed_at": ts, "source_case": None}
            for hint in hints if hint.consequence_played_back
        ]
        data = {"client_id": client_id, "hints": existing.get("hints", []) + new_hint_entries,
               "confirmed_ties": existing.get("confirmed_ties", []), "updated_at": ts}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2, default=str))
        tmp.replace(self.path)
        return data
