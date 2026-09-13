"""replay.py — the replay test (`recon-crux.md` § 5, `notes/todo.md` T15).

Monitoring only. It picks `sample` of a run's already-completed batches,
rebuilds each one's hot context with its rows shuffled, runs it again
through a RECORDING `BatchTools` (writes are captured, never applied — the
real run's own matches, undos and flags are untouched), and compares what
that replay would have decided against what the batch actually decided at
the time. `recon-crux.md`'s point in asking for this: a batch's matches
should not depend on the order its rows happened to arrive in, and this is
the check that would notice if they did. It never blocks a run and never
writes anything back — a call to this function has no side effect on
`recon_data`, `file_relationship_runs`, or anything else Bucket 2 owns.
"""

from __future__ import annotations

import json as _json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness" / "agents"))
import llm_client  # noqa: E402

from . import batches as batches_mod
from .batch_tools import BatchTools


class _RecordingRepo:
    """Wraps a real `ReconRepo`. Every WRITE a batch could make is captured
    on `self.recorded` / `self.undone` / `self.flagged` instead of applied;
    every READ passes straight through, so a replayed batch sees the same
    live-match state, unmatched rows and rejected pairs the real one did —
    just not whatever ITSELF would otherwise have just written.
    """

    def __init__(self, repo):
        self._repo = repo
        self.recorded: list[dict] = []
        self.undone: list[str] = []
        self.flagged: list[dict] = []
        self._next_id = 1

    def make_match(self, case_id: str, match: dict) -> str:
        lhs = frozenset(m["transaction_id"] for m in match["members"] if m["side"] == "lhs")
        rhs = frozenset(m["transaction_id"] for m in match["members"] if m["side"] == "rhs")
        self.recorded.append({"lhs": lhs, "rhs": rhs, "reason": match["reason"]})
        match_id = f"recon-replay-{self._next_id:03d}"
        self._next_id += 1
        return match_id

    def undo_match(self, case_id: str, match_id: str) -> None:
        self.undone.append(match_id)

    def accept_match(self, case_id: str, match_id: str, user_id: str) -> None:
        pass  # not offered to a batch tool; nothing replays this

    def reject_match(self, case_id: str, match_id: str, user_id: str) -> None:
        pass

    def flag_ambiguous(self, case_id: str, rel_id: str, ids: list[str], note: str,
                       by_entity: str, session: str | None = None) -> str:
        self.flagged.append({"ids": list(ids), "note": note})
        return f"wn-replay-{len(self.flagged):03d}"

    def resolve_flag(self, case_id: str, rel_id: str, id: str,
                     resolution: str | None = None) -> None:
        pass

    def __getattr__(self, name):
        # Every READ (live_matches, unmatched, rejected_pairs, get_relationship,
        # get_match, ambiguous_flags, report, ...) passes straight through —
        # only the writes above are intercepted.
        return getattr(self._repo, name)


def _recorded_matches_from_transcript(messages: list[dict]) -> list[dict]:
    """The real, historical decision: every `make-match` call in this
    batch's stored conversation whose tool result succeeded (carries `id`,
    not `refused`), as `{"lhs": frozenset, "rhs": frozenset}` sets — the
    same shape `_RecordingRepo.make_match` captures for a replay, so the
    two are directly comparable.
    """
    by_call_id: dict[str, dict] = {}
    for m in messages:
        if m.get("role") == "tool" and m.get("tool_call_id"):
            try:
                by_call_id[m["tool_call_id"]] = _json.loads(m["content"])
            except (TypeError, ValueError, _json.JSONDecodeError):
                by_call_id[m["tool_call_id"]] = {}

    out = []
    for m in messages:
        if m.get("role") != "assistant":
            continue
        for call in m.get("tool_calls") or []:
            if call["function"]["name"] != "make-match":
                continue
            try:
                args = _json.loads(call["function"].get("arguments") or "{}")
            except _json.JSONDecodeError:
                continue
            result = by_call_id.get(call["id"]) or {}
            if "refused" in result or "id" not in result:
                continue
            out.append({"lhs": frozenset(args.get("lhs") or []),
                       "rhs": frozenset(args.get("rhs") or [])})
    return out


def _same_match_sets(a: list[dict], b: list[dict]) -> bool:
    """Order-independent: two batches that made the same matches in a
    different sequence are NOT a flip."""
    key = lambda entries: sorted((e["lhs"], e["rhs"]) for e in entries)  # noqa: E731
    return key(a) == key(b)


def replay(store, repo, case_id: str, rel_id: str, run: int, *, session: str,
          sample: int, seed: int, complete_fn=None) -> dict:
    """Replay `sample` of `run`'s batches (or every batch, if fewer exist),
    chosen deterministically from `seed`. Returns
    `{"batches", "flipped", "flip_rate"}`.
    """
    complete_fn = complete_fn or llm_client.complete_with_tools

    all_calls = store.read("llm_calls", case_id=case_id, session=session)
    by_batch: dict[int, list[dict]] = {}
    for c in all_calls:
        if c.get("relationship_id") == rel_id and c.get("run") == run and c.get("batch") is not None:
            by_batch.setdefault(c["batch"], []).append(c)
    if not by_batch:
        return {"batches": 0, "flipped": 0, "flip_rate": 0.0}

    for rows in by_batch.values():
        rows.sort(key=lambda r: r.get("seq") or 0)

    rng = random.Random(seed)
    batch_numbers = sorted(by_batch)
    chosen = rng.sample(batch_numbers, min(sample, len(batch_numbers)))

    rel = repo.get_relationship(case_id, rel_id)
    params = rel["params"]

    flipped = 0
    for b in chosen:
        rows = by_batch[b]
        first_request = rows[0]["request"]
        hot = _json.loads(first_request["messages"][1]["content"])
        recorded = _recorded_matches_from_transcript(_reconstruct_messages(rows))

        shuffled = list(hot.get("batch") or [])
        rng.shuffle(shuffled)
        hot = {**hot, "batch": shuffled}
        batch_rows = [{"id": r["id"], "side": r["side"], "strike": r["strike"]}
                      for r in shuffled]

        recording_repo = _RecordingRepo(repo)
        tools = BatchTools(store, recording_repo, case_id, rel, run, batch_rows,
                           hot.get("combinations") or [], params, "agent-recon-001", set(),
                           session=session)
        batches_mod._run_one_batch(case_id, tools, hot, rel_id=rel_id, run=run, batch_n=b,
                                   complete_fn=complete_fn)
        replayed = [{"lhs": frozenset(r["lhs"]), "rhs": frozenset(r["rhs"])}
                   for r in recording_repo.recorded]

        if not _same_match_sets(recorded, replayed):
            flipped += 1

    return {"batches": len(chosen), "flipped": flipped,
           "flip_rate": flipped / len(chosen) if chosen else 0.0}


def _reconstruct_messages(rows: list[dict]) -> list[dict]:
    """The full conversation for one batch, as far as it is recoverable
    from `llm_calls`: each row's `request.messages` is the conversation up
    to and including that turn's own prompt, and each row's `response` is
    the assistant turn that answered it — `request` never includes tool
    results written AFTER that call, so the last row's OWN request plus its
    own response is the fullest history `llm_calls` actually stored (tool
    results themselves are only ever visible as later rows' request
    messages, not persisted as their own row)."""
    if not rows:
        return []
    messages = list(rows[-1]["request"]["messages"])
    response = rows[-1]["response"]
    if isinstance(response, dict) and response.get("role") == "assistant":
        messages.append(response)
    return messages
