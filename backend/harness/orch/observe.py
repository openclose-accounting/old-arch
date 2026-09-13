"""observe.py — phase 1. Context assembly, round 1 vs round N.

`observe()` is **pure and deterministic**: same state ⇒ same messages. No LLM
call, no fetching on the model's behalf. That is what makes a round debuggable
and replayable, and it is why dumping the result to
`runs/<run_id>/round-<n>/observe.md` is worth doing.

**Round 1 injects nothing about the case** (R-26): system prompt, `user_query`
verbatim, `chat_compaction`, the inherited plan render, `fetched[]`, tool
schemas. That is all. The orch opens knowing what *kinds* of thing exist (the
schemas) and nothing about what *is* there; `case_overview()` is how it finds
out.

**Round N delivers deltas** (R-04), never a re-dump: questions answered since
the cursor, findings since the cursor, the plan render, convergence, budget,
and the previous round's gate verdict WITH ITS REASONS (R-03) — a bare `false`
teaches the model nothing.
"""

from __future__ import annotations

from .findings import entries_since


def build_chat_compaction(store, case_id: str, session: str) -> dict:
    """A read-time projection over `turns.jsonl`.

    **Re-derived from the raw log and never from the previous compaction** —
    recursive summaries cascade, each pass discarding a little more, and the
    loss is invisible. Structured into buckets, not prose.

    Values are RE-RESOLVED at regeneration rather than copied forward out of
    the turn text: the id is already here, so use it. A corrected record must
    not leave a stale number stranded in the compaction.
    """
    turns = store.read("turns", case_id=case_id, session=session)
    covered = [t["turn_id"] for t in turns[:-1]] if len(turns) > 1 else []

    questions = [store.read("questions", case_id=case_id, id=q)
                 for q in store.list_ids("questions", case_id=case_id)]

    return {
        "covers_turns": covered,
        "decisions": [
            f"{q['id']}: {(q.get('answer') or {}).get('text', '')}".strip()
            for q in questions
            if q.get("status") == "answered" and (q.get("answer") or {}).get("text")
        ],
        "open_questions": [{"ref_type": "question", "ref_id": q["id"]}
                           for q in questions if q.get("status") == "open"],
        # No deterministic source: a constraint is stated in prose and
        # extracting it needs a model. Left empty rather than guessed.
        "user_constraints": [],
    }


def render_observation(store, state, *, round_no: int, user_query: str,
                       gate_result=None, compaction: dict | None = None) -> str:
    """The hot block, exactly as the model will see it. Deterministic."""
    lines: list[str] = []

    if round_no == 1:
        lines.append("## Your task")
        lines.append(user_query)
        lines.append("")
        comp = compaction or {}
        if comp.get("covers_turns") or comp.get("decisions") or comp.get("open_questions"):
            lines.append("## Conversation so far")
            if comp.get("decisions"):
                lines.append("decisions:")
                lines += [f"  - {d}" for d in comp["decisions"]]
            if comp.get("open_questions"):
                lines.append("open questions: "
                             + ", ".join(q["ref_id"] for q in comp["open_questions"]))
            if comp.get("user_constraints"):
                lines.append("constraints:")
                lines += [f"  - {c}" for c in comp["user_constraints"]]
            lines.append("")
        if state.orch_plan:
            # An INHERITED plan — this thread is resuming, not starting.
            lines.append("## Plan carried into this round")
            lines.append(state.render_plan())
            lines.append("")
        if state.fetched:
            lines.append("## Already fetched")
            lines += [f"  {f['ref_type']}:{f['ref_id']} — {f.get('outcome', 'fetched')}"
                     for f in state.fetched]
            lines.append("")
        lines.append(
            "You know nothing about this case yet. Call case_overview() to find out "
            "what exists before planning."
        )
        return "\n".join(lines)

    # ---- round N: deltas only. Never re-dump. -----------------------------
    lines.append(f"## Round {round_no}")

    if gate_result is not None:
        lines.append("")
        lines.append("## Gate — why you are still here")
        lines.append(gate_result.render())

    answered = _questions_answered_since(store, state)
    if answered:
        lines.append("")
        lines.append("## Answers since your last round")
        for q in answered:
            lines.append(f"  {q['id']}: {(q.get('answer') or {}).get('text', '')}")

    news = entries_since(store, state.case_id, state.convergence.get("last_seen"))
    lines.append("")
    lines.append(f"## New findings ({len(news)})")
    if not news:
        # entries.length == 0 IS the convergence signal.
        lines.append("  none — nothing new has landed since your last round")
    for e in news:
        summary = e.get("summary", {})
        bits = [f"{e['source']}", f"{e['ref']['ref_type']}:{e['ref']['ref_id']}"]
        bits += [f"{k}={v}" for k, v in summary.items() if v not in (None, [], "")]
        line = "  " + " · ".join(str(b) for b in bits)
        if e.get("restates"):
            line += f"  (restates seq {e['restates']})"
        lines.append(line)

    for t in state.tasks:
        if t.status == "returned":
            lines.append("")
            lines.append(f"## Task {t.id} returned")
            lines.append(f"  gap {t.gap_id} · {len(t.relationship_ids)} relationship(s)")
            if t.gate_errors:
                lines.append(f"  gate errors: {'; '.join(t.gate_errors)}")

    lines.append("")
    lines.append("## Plan")
    lines.append(state.render_plan())

    if state.fetched:
        lines.append("")
        lines.append("## Already fetched")
        lines += [f"  {f['ref_type']}:{f['ref_id']}" for f in state.fetched]

    lines.append("")
    lines.append(
        f"## Convergence\n  rounds without new records: "
        f"{state.convergence.get('rounds_without_new_records', 0)}"
    )
    return "\n".join(lines)


def _questions_answered_since(store, state) -> list[dict]:
    seen = (state.convergence.get("last_seen") or {}).get("questions_answered") or []
    out = []
    for qid in store.list_ids("questions", case_id=state.case_id):
        q = store.read("questions", case_id=state.case_id, id=qid)
        if q.get("status") == "answered" and qid not in seen:
            out.append(q)
    return out


def observe(store, state, *, round_no: int, user_query: str, system_prompt: str,
            gate_result=None) -> list[dict]:
    """The messages to APPEND for this round.

    Round 1 returns [system, user]. Round N returns [user] only — the system
    prompt and the tool array are **never re-sent**, because they are the first
    prompt-cache block and re-sending them invalidates the entire prefix.
    """
    compaction = None
    if round_no == 1:
        compaction = build_chat_compaction(store, state.case_id, state.session)

    body = render_observation(store, state, round_no=round_no, user_query=user_query,
                              gate_result=gate_result, compaction=compaction)
    if round_no == 1:
        return [{"role": "system", "content": system_prompt},
                {"role": "user", "content": body}]
    return [{"role": "user", "content": body}]


def advance_cursor(store, state) -> int:
    """Move the per-source cursor to the current head and return how many
    entries were new. Called at the END of a round, after the model has seen
    them — advancing early converges the loop on news it never read.
    """
    from .findings import cursor_position

    news = entries_since(store, state.case_id, state.convergence.get("last_seen"))
    pos = cursor_position(store, state.case_id)
    pos["questions_answered"] = [
        q for q in store.list_ids("questions", case_id=state.case_id)
        if store.read("questions", case_id=state.case_id, id=q).get("status") == "answered"
    ]
    state.convergence["last_seen"] = pos
    if news:
        state.convergence["rounds_without_new_records"] = 0
    else:
        state.convergence["rounds_without_new_records"] = (
            state.convergence.get("rounds_without_new_records", 0) + 1
        )
    return len(news)
