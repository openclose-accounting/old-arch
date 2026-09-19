"""loop.py — the five-phase driver, and the THINK/COMMIT round inside it.

A round is **one code step + N LLM calls (N >= 1) + one code step**. THINK and
COMMIT are *not* two API calls — they are one loop that transitions, and **the
phase boundary is the tool class, not a signal**: read tools keep you in THINK,
the first action tool moves you to COMMIT. Code detects the transition with no
extra machinery and no model-set flag — the same principle as the gate.

**Nothing in THINK mutates state.** That is what makes an extra iteration cost
tokens and nothing else.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agents"))

import llm_client  # noqa: E402

from . import observe as observe_mod, prompts, state as S  # noqa: E402
from . import trace  # noqa: E402
from .activity import ActivityFeed  # noqa: E402
from .gate import gate  # noqa: E402
from .tools_action import ActionTools, action_tool_schemas, is_action_tool  # noqa: E402
from .tools_read import ReadTools, is_read_tool, read_tool_schemas  # noqa: E402

_MAX_READS = 40          # R-40 — a FUSE, not an optimiser. Should never bind.
_MAX_ROUNDS = S.MAX_ROUNDS

# R-123 — a cheaper trip than the fuse: N reads in a row that told the model
# nothing new (a cache hit, an error, or an empty result) means it is probing
# for something that is not there, not making progress. Nudge toward writing
# the gap up before _MAX_READS has to do it the expensive way.
_STALE_READ_STREAK = 3


def _is_stale_read(payload, *, was_cached: bool) -> bool:
    if was_cached:
        return True
    if isinstance(payload, dict) and payload.get("error"):
        return True
    return payload in (None, [], {})


def all_tool_schemas() -> list[dict]:
    """The static array. Never varies by phase — it is the first prompt-cache
    block, so swapping it invalidates the whole prefix at every transition."""
    return read_tool_schemas() + action_tool_schemas()


@dataclass
class RoundResult:
    round_no: int
    reads: int
    actions: list[str] = field(default_factory=list)
    committed: bool = False
    budget_hit: bool = False


class RunDir:
    """`<debug-dir>/<run_id>/` — the rendered context. NOT canonical: nothing
    reads it back, no ref_type resolves into it, deleting it changes no
    behaviour. It is what you read when the orch does something stupid, and
    without it an agent harness is debugged by inference.

    `base` is an explicit debug directory, off by default. It used to be the
    store's root, which is the only reason a *store* had to have a filesystem
    for this — a debugging convenience is not a reason to deny the harness a
    database.
    """

    def __init__(self, base: Path | None, run_id: str):
        self.dir = (Path(base) / run_id) if base else None

    def write(self, round_no: int, name: str, payload) -> None:
        if self.dir is None:
            return
        d = self.dir / f"round-{round_no}"
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        if isinstance(payload, str):
            p.write_text(payload)
        else:
            p.write_text(json.dumps(payload, indent=2, default=str))


def _tool_result_msg(call_id: str, name: str, payload) -> dict:
    return {"role": "tool", "tool_call_id": call_id, "name": name,
            "content": json.dumps(payload, default=str)}


def run_round(store, state, *, round_no: int, user_query: str, messages: list[dict],
              reads_tools: ReadTools, action_tools: ActionTools, activity_feed: ActivityFeed,
              gate_result=None, rundir: RunDir | None = None) -> RoundResult:
    """One round: OBSERVE (code) -> THINK (N calls) -> COMMIT (code)."""
    new_msgs = observe_mod.observe(store, state, round_no=round_no,
                                   user_query=user_query,
                                   system_prompt=prompts.SYSTEM_PROMPT,
                                   gate_result=gate_result)
    messages.extend(new_msgs)
    if rundir:
        rundir.write(round_no, "observe.md", new_msgs[-1]["content"])

    def _trace(*, phase: str, entity: str, event: str, input=None, output=None,
              meta: dict | None = None) -> None:
        trace.log_event(store, case_id=state.case_id, session=state.session,
                        thread=state.answers_turn, round=round_no, phase=phase,
                        entity=entity, event=event, input=input, output=output, meta=meta)

    _trace(phase="observe", entity="system", event="observe.assemble",
          input={"gate_verdict": gate_result.verdict if gate_result else None},
          output={"injected": new_msgs[-1]["content"]})

    tools = all_tool_schemas()
    result = RoundResult(round_no=round_no, reads=0)
    iteration = 0
    stale_streak = 0

    while True:
        iteration += 1
        # Between reads, not just between rounds: a THINK phase can run up to
        # `_MAX_READS` LLM calls before ever reaching a COMMIT that `S.save`
        # would checkpoint, and none of them mutate state (module docstring),
        # so there is nothing to lose by stopping here instead of waiting for
        # the round to finish.
        llm_client.check_stop()
        turn = llm_client.complete_with_tools(
            messages, tools, case_id=state.case_id, actor="orchestrator")
        if rundir:
            rundir.write(round_no, f"think-{iteration}.json",
                         {"messages": messages, "turn": turn})

        calls = turn.get("tool_calls") or []

        # -- R-19, enforced mechanically. ⓪'s smoke test produced exactly this
        #    (content: None beside a tool call, first try, from a prompt that
        #    asked for reasoning), so this fires in real runs.
        if calls and not turn.get("content"):
            messages.append({"role": "assistant", "content": "",
                             "tool_calls": calls})
            for c in calls:
                messages.append(_tool_result_msg(
                    c["id"], c["function"]["name"], {"error": prompts.NUDGE}))
            messages.append({"role": "user", "content": prompts.NUDGE})
            continue

        messages.append({k: v for k, v in turn.items() if v is not None} or
                        {"role": "assistant", "content": ""})

        # The live feed's `think` entries — reasoning text as it arrives, not
        # folded into `orch_working_notes` until (if) this iteration commits.
        if turn.get("content"):
            activity_feed.log_think(round_no=round_no, content=turn["content"])
            _trace(phase="think", entity="orchestrator", event="think",
                  output={"content": turn["content"]},
                  meta={"had_tool_calls": bool(calls)})

        if not calls:
            # Content with no call: the model is thinking out loud. Ask it to act.
            messages.append({"role": "user", "content":
                             "Now act: call a tool. Reading is free; the round ends "
                             "when you call an action tool."})
            if iteration > 3:
                result.committed = False
                return result
            continue

        # -- the phase boundary is the TOOL CLASS, not a signal.
        if all(is_read_tool(c["function"]["name"]) for c in calls):
            for c in calls:
                name = c["function"]["name"]
                args = _parse_args(c)
                # R-121 — a cache hit is served for free: it costs nothing new,
                # so it must not spend the fuse a second time. Checked BEFORE
                # the budget test so a repeat read still returns its (already
                # paid for) result even once `_MAX_READS` is otherwise spent.
                was_cached = reads_tools.is_cached(name, args)
                if not was_cached and result.reads >= _MAX_READS:
                    # Exhaustion FORCES COMMIT; it does not abort the round —
                    # aborting throws away reads already paid for. The budget
                    # message is returned AS THE TOOL RESULT.
                    payload = {"error": prompts.BUDGET_EXHAUSTED}
                    result.budget_hit = True
                else:
                    try:
                        payload = reads_tools.call(name, args)
                    except Exception as e:
                        payload = {"error": f"{type(e).__name__}: {e}"}
                    if not was_cached:
                        result.reads += 1
                    activity_feed.log_tool_call(round_no=round_no, name=name, args=args)
                    _trace(phase="read", entity="orchestrator", event=name,
                          input=args, output=payload, meta={"cache_hit": was_cached})
                messages.append(_tool_result_msg(c["id"], name, payload))
                if _is_stale_read(payload, was_cached=was_cached):
                    stale_streak += 1
                else:
                    stale_streak = 0
            if result.budget_hit:
                continue  # let the model see the budget error and commit
            if stale_streak >= _STALE_READ_STREAK:
                # R-123 — one nudge per streak, not one per iteration after: reset
                # so a model that heeds it isn't nagged again next iteration.
                messages.append({"role": "user", "content": prompts.STALE_READS_NOTICE})
                stale_streak = 0
            continue      # still THINK

        # -- first action tool => COMMIT => the round ends.
        commit_log = []
        for c in calls:
            name = c["function"]["name"]
            args = _parse_args(c)
            if is_read_tool(name):
                was_cached = reads_tools.is_cached(name, args)
                payload = reads_tools.call(name, args)
                _trace(phase="read", entity="orchestrator", event=name,
                      input=args, output=payload, meta={"cache_hit": was_cached})
            else:
                payload = action_tools.dispatch(name, args)
                result.actions.append(name)
                _trace(phase="action", entity="orchestrator", event=name,
                      input=args, output=payload)
            activity_feed.log_tool_call(round_no=round_no, name=name, args=args)
            commit_log.append({"tool": name, "args": args, "result": payload})
            messages.append(_tool_result_msg(c["id"], name, payload))

        # OPEN: orch-memory.md's A1 carries `orch_working_notes` and tools.md
        # § 3 has a READ tool for it (get_orch_working_notes), but tools.md § 4
        # catalogues no WRITER — agent-task.md ⑤ names this gap explicitly and
        # says to implement code-capture here rather than invent a tool no
        # design doc contains. This is that capture: the reasoning the model
        # gave immediately before its committing tool call(s), one entry per
        # round. Raised, not resolved — a real ninth action tool may still be
        # the right fix if code-capture proves too coarse.
        if turn.get("content"):
            # The FULL note shape, not just round + content. `orch_state_j_working_notes`
            # requires all six fields — orch-memory.md A1 specifies a note as an
            # attributed, timed, typed record, and a two-key note is not one. Writing the
            # short form made every `S.save` a CheckViolation the moment the model said
            # anything before its tool call, which is to say on essentially every round.
            state.orch_working_notes.append({
                "round": round_no,
                "created_at": S._now(),
                # Code-capture, so the author is the loop itself. Not "human": nobody
                # typed this, and `by_user_id` stays absent for the same reason.
                "by_entity": "orchestrator",
                # The reasoning the model gave before committing — an observation. The
                # other two (`decision`, `replan`) are what a real writer tool would
                # distinguish; code-capture cannot tell them apart, and guessing would
                # put a wrong label on the record rather than a coarse one.
                "type": "observation",
                # No references: this is prose the model emitted, not a claim about a
                # specific artifact. An empty list says that; the field is required.
                "pointed_id": [],
                "content": turn["content"],
            })

        if rundir:
            rundir.write(round_no, "commit.json", commit_log)
        # The commit is the only thing that can make a cached read stale
        # (`ReadTools._cache`'s own docstring) — clear it here, once, rather
        # than never invalidating and letting a later round reason from data
        # this round's action tool just changed.
        reads_tools.invalidate_cache()
        result.committed = True
        return result


def _parse_args(call: dict) -> dict:
    raw = call["function"].get("arguments") or "{}"
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}
