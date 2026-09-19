"""gate.py — the orch-gate.

**Pure function, no I/O, no LLM.** That is what makes it testable exhaustively,
and testability is the point: this is the oracle the entire design rests on
(`reAct.md § 13`).

It is a **router, not an exit** — both destinations produce output. The
invariant (`reAct.md § 6.1`) is *no silent exit*: every terminating path emits
an `orch_submitTo_user`. The original bug was answering too early; the opposite
failure is working and saying nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field

VERDICTS = ("goal_met", "goal_met_with_exceptions", "converged", "budget_hit")
# `gate()` itself never returns "stopped" — it is not a judgment about the
# manifest, so it does not belong here or in this function's own tests
# (`test_gate.py`'s `r.verdict in VERDICTS` checks `gate()`'s raw output
# only). `orch.run._finish_early` stamps "stopped" onto an already-computed
# `GateResult` after the fact, the same way it stamps `budget_hit` when the
# gate had no opinion of its own — a value that, like that fallback
# `budget_hit` stamping, never reaches `orch_state_accrued.verdict` (the
# `orch_verdict` enum), because neither is ever passed to `S.append_round`;
# both only steer that round's close-out draft and its returned `dict`.


@dataclass(frozen=True)
class Manifest:
    # gap.status -> manifest field, derived mechanically:
    #   blocked_on_user   -> require_user_action
    #   queued / assigned -> remaining_require_user_action
    #   resolved          -> cited as evidence
    #   abandoned         -> dropped
    require_user_action: tuple[dict, ...] = ()
    remaining_require_user_action: tuple[dict, ...] = ()
    # flags come from defects / append-notes written during the run, NOT from
    # gap statuses. That is the structural reason it is a third field (R-15).
    flags: tuple[dict, ...] = ()
    evidence: tuple[dict, ...] = ()

    def as_dict(self) -> dict:
        return {
            "require_user_action": list(self.require_user_action),
            "remaining_require_user_action": list(self.remaining_require_user_action),
            "flags": list(self.flags),
            "evidence": list(self.evidence),
        }

    def is_empty_of_work(self) -> bool:
        return not self.require_user_action and not self.remaining_require_user_action


@dataclass(frozen=True)
class GateResult:
    # None means "not terminal — keep looping". The four VERDICTS are all
    # terminal; there is deliberately no fifth enum value for "still going",
    # because a verdict is a projection of the manifest and an unfinished run
    # has not produced one yet.
    verdict: str | None
    manifest: Manifest
    reasons: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def should_close(self) -> bool:
        return self.verdict is not None

    def render(self) -> str:
        """`reasons` is not decoration. A bare `false` teaches the model nothing
        and forces it to re-derive the deficit by rescanning the plan (R-03).

        Second-order benefit: every round then has a recorded reason for
        continuing, so a loop that will not terminate is diagnosable afterwards
        rather than only observable while it spins.
        """
        head = f"verdict = {self.verdict or 'continue'}"
        return "\n".join([head] + [f"  {r}" for r in self.reasons])


def _ref_ok(ref: dict, resolver) -> bool:
    if resolver is None:
        return True
    try:
        return resolver(ref) is not None
    except Exception:
        return False


def _failed_tasks_for(state, gap_id: str) -> list:
    """Tasks serving this gap whose **agent-recon-gate** failed, and which no
    later task for the same gap has superseded.

    This is the composition `reAct.md` §13 names in the orch-gate's "basis"
    column: *composes task gates*. The three gates are one programmatic chain
    — `suba-recon-gate` judges the numbers, `agent-recon-gate` judges whether
    the task's recons returned valid Outcomes at all, and this one judges the
    round, asking the wider question on top of both. Without this step the
    chain broke at the last link: a gap could be claimed resolved citing a
    recon that exists, while the task that was supposed to verify it came back
    `failed`, and the gate would pass it because the reference resolved.

    A later successful task supersedes an earlier failure deliberately: that
    is `R-45`'s route working — fail up, orch re-plans, re-dispatch — and it
    would be perverse for a successful retry to stay blocked by the attempt it
    replaced.
    """
    serving = [t for t in state.tasks if t.gap_id == gap_id]
    if any(t.status == "returned" for t in serving):
        return []
    return [t for t in serving if t.status == "failed"]


def gate(state, *, defects=(), notes=(), resolver=None) -> GateResult:
    """Compute the manifest and the verdict from gap statuses.

    `resolver(ref) -> record | None` is how the gate checks that every
    Reference in a resolved gap's `resolved_by` actually resolves (M-02b) —
    this is where ①'s registry earns its keep. It is injected rather than
    imported so the gate stays pure and testable without a store.
    """
    reasons: list[str] = []
    errors: list[str] = []

    require: list[dict] = []
    remaining: list[dict] = []
    evidence: list[dict] = []

    for g in state.orch_plan:
        if g.status == "abandoned":
            continue
        if g.status == "blocked_on_user":
            entry = {"gap": g.id, "description": g.description}
            if g.blocked_on:
                entry["question"] = g.blocked_on.get("ref_id")
            require.append(entry)
        elif g.status == "resolved":
            if not g.resolved_by:
                errors.append(f"{g.id} is resolved with no evidence")
                remaining.append({"gap": g.id, "why": "resolved with no resolved_by"})
                continue
            bad = [r for r in g.resolved_by if not _ref_ok(r, resolver)]
            if bad:
                errors.append(
                    f"{g.id} cites {len(bad)} unresolvable reference(s): "
                    + ", ".join(f"{b.get('ref_type')}:{b.get('ref_id')}" for b in bad)
                )
                remaining.append({"gap": g.id, "why": "evidence does not resolve"})
                continue
            failed = _failed_tasks_for(state, g.id)
            if failed:
                errors.append(
                    f"{g.id} is resolved, but the agent-recon-gate failed on "
                    + ", ".join(t.id for t in failed)
                    + "; ".join([""] + [e for t in failed for e in t.gate_errors])
                )
                remaining.append({"gap": g.id, "why": "its task failed the agent-recon-gate"})
                continue
            evidence.extend(g.resolved_by)
        else:  # queued | assigned
            remaining.append({"gap": g.id, "why": "no task resolved it"})

    # `message` on both: it is the text column of `software_defects` AND of
    # `append_note_accrued`. These read `text`/`summary` and `note_content`, none
    # of which a live row has, so every flag reached the reply with no text.
    flags = [
        {"ref_type": "defect", "ref_id": d.get("id"), "text": d.get("message")}
        for d in defects
    ] + [
        {"ref_type": "append-note", "ref_id": n.get("append_note_id"),
         "text": n.get("message")}
        for n in notes
    ]

    manifest = Manifest(
        require_user_action=tuple(require),
        remaining_require_user_action=tuple(remaining),
        flags=tuple(flags),
        evidence=tuple(evidence),
    )

    # -- the wake guard: a counting barrier, no TTL and no clock. If any task
    #    has not returned, exit the round — another wake is coming.
    in_flight = [t.id for t in state.tasks if t.status in ("queued", "dispatched")]
    if in_flight:
        reasons.append(f"waiting on: {', '.join(in_flight)} — another wake is coming")
        return GateResult(None, manifest, reasons, errors)

    for e in errors:
        reasons.append(f"error: {e}")

    # -- verdict as a projection of the manifest (R-08). Two axes, never
    #    collapsed into one field.
    budget = state.budget
    over_budget = budget.get("rounds_used", 0) >= budget.get("max_rounds", 8)
    nothing_actionable = not manifest.remaining_require_user_action

    # An objective with no gaps serving it is OPEN, not met. Without this, a
    # round that sets objectives and plans nothing yet has an empty manifest,
    # which reads as "no outstanding work" and closes the run one round in.
    all_met = all(state.objective_status(o.id) == "met" for o in state.objectives)

    verdict: str | None
    if not state.objectives:
        # Nothing has been planned yet. Without this, an empty plan reads as
        # "no outstanding work" and the very first gate call returns goal_met —
        # the run would finish before it started, which is the original bug in
        # its purest form.
        reasons.append("no objectives set yet — round 1 has not planned anything")
        return GateResult(None, manifest, reasons, errors)
    if nothing_actionable and not manifest.require_user_action and all_met:
        verdict = "goal_met_with_exceptions" if flags else "goal_met"
    elif over_budget:
        verdict = "budget_hit"
    elif nothing_actionable and manifest.require_user_action:
        # Everything that can be done is done; what is left needs the user.
        verdict = "converged"
    elif getattr(state, "_stalled", False):
        verdict = "converged"
    else:
        # Includes the case that matters most here: an objective still open
        # with nothing planned against it. There is work to do — it just has
        # not been written down yet, and closing now would answer early.
        verdict = None

    for entry in require:
        reasons.append(
            f"require_user_action:           {entry['gap']}"
            + (f" -> {entry['question']}" if entry.get("question") else "")
        )
    for entry in remaining:
        reasons.append(f"remaining_require_user_action: {entry['gap']} ({entry['why']})")
    for o in state.objectives:
        st = state.objective_status(o.id)
        n_res = sum(1 for g in state.orch_plan
                    if g.objective_id == o.id and g.status == "resolved")
        n_tot = sum(1 for g in state.orch_plan
                    if g.objective_id == o.id and g.status != "abandoned")
        reasons.append(f"{'satisfied' if st == 'met' else st}:{' ' * 21}{o.id} ({n_res}/{n_tot} gaps resolved)")
    if flags:
        reasons.append(f"flags:                         {len(flags)} (reported, blocking nothing)")
    if verdict == "budget_hit":
        reasons.append(
            f"budget: {budget.get('rounds_used')}/{budget.get('max_rounds')} rounds used"
        )

    return GateResult(verdict, manifest, reasons, errors)
