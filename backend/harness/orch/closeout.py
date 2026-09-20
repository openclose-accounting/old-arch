"""closeout.py — phase 5, the only phase that speaks.

Five stages in a fixed order (R-12). The order is not stylistic: three of the
four bugs this design exists to prevent are ordering bugs.

    THINK      how do the resolved gaps actually answer the question?
    COMMIT     draft_reply, claims bound to evidence
    CRITIC     one refute-it pass — every claim evidence-bound? responsive?
    ASSEMBLE   code builds references[] deterministically
    EMIT       orch_submitTo_user + details + an assistant turn

A critic rejection **re-opens a gap; it does not spawn a revision loop**
(R-13). There is no `revise_reply` tool and no retry counter — the fuse is
`max_rounds`, because a rejection costs a round like any other.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agents"))

import llm_client  # noqa: E402
import agent_views  # noqa: E402

from . import prompts, trace  # noqa: E402
from .state import Gap  # noqa: E402
from .tools_action import action_tool_schemas  # noqa: E402
from .tools_read import read_tool_schemas  # noqa: E402
from store.refs import REF_TYPES, Reference, UnresolvableReference, resolve  # noqa: E402


@dataclass(frozen=True)
class CriticVerdict:
    passed: bool
    unsupported_claims: tuple[dict, ...] = ()
    unresponsive: bool = False
    reason: str = ""


# --------------------------------------------------------------- 1 · draft --

def think_and_draft(store, state, *, manifest, user_query: str, reads_tools,
                    action_tools, messages: list[dict]) -> dict:
    """One THINK->COMMIT pass whose only accepted action is submit_to_critic.

    The model may still read — a close-out that needs one more get_recon to
    phrase a number correctly should take it.
    """
    messages.append({"role": "user",
                     "content": prompts.closeout_prompt(manifest, user_query)})
    tools = read_tool_schemas() + action_tool_schemas()

    for _ in range(6):
        turn = llm_client.complete_with_tools(
            messages, tools, case_id=state.case_id, actor="orchestrator")
        calls = turn.get("tool_calls") or []

        if calls and not turn.get("content"):
            messages.append({"role": "assistant", "content": "", "tool_calls": calls})
            for c in calls:
                messages.append({"role": "tool", "tool_call_id": c["id"],
                                 "name": c["function"]["name"],
                                 "content": json.dumps({"error": prompts.NUDGE})})
            continue

        messages.append({k: v for k, v in turn.items() if v is not None})
        if not calls:
            messages.append({"role": "user",
                             "content": "Call submit_to_critic with your draft."})
            continue

        for c in calls:
            name = c["function"]["name"]
            args = json.loads(c["function"].get("arguments") or "{}")
            if name == "submit_to_critic":
                payload = action_tools.dispatch(name, args)
            elif name in {s["function"]["name"] for s in read_tool_schemas()}:
                payload = reads_tools.call(name, args)
            else:
                payload = {"error": "only reads and submit_to_critic are available "
                                    "during close-out"}
            messages.append({"role": "tool", "tool_call_id": c["id"], "name": name,
                             "content": json.dumps(payload, default=str)})

        if state.synthesis.get("draft_reply"):
            return state.synthesis

    raise RuntimeError("close-out produced no draft after 6 iterations")


# -------------------------------------------------------------- 2 · critic --

def check_evidence_resolves(store, state, draft: dict) -> list[str]:
    """Code verifies RESOLUTION; the critic verifies BINDING.

    A claim citing recon-999 is a code-level failure and must not consume an
    LLM call to discover. This reuses the same registry the gate checks
    against — there is not a second implementation of it.
    """
    ctx = {"case_id": state.case_id, "session": state.session,
           "thread": state.answers_turn, "state": state}
    errors = []
    for i, claim in enumerate(draft.get("claims", [])):
        for ev in claim.get("evidence", []):
            try:
                ref = Reference(ev["ref_type"], ev["ref_id"])
                resolve(ref, store=store, ctx=ctx)
            except (UnresolvableReference, ValueError, KeyError) as e:
                errors.append(f"claim {i} cites {ev.get('ref_id')}: {e}")
    return errors


def _critic_evidence_context(store, state, draft: dict) -> list[dict]:
    """Give the critic resolved, redacted evidence instead of bare IDs.

    A reference proves that a record exists, but not that its contents support
    the sentence that cites it. The previous critic payload supplied only IDs,
    so a correctly written critic had to reject every substantive draft. Resolve
    the same closed reference set in code and apply the agent view: statuses,
    labels, and provenance remain available, while authoritative money and row
    values remain code-only.
    """
    ctx = {"case_id": state.case_id, "session": state.session,
           "thread": state.answers_turn, "state": state}
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for claim in draft.get("claims", []):
        for evidence in claim.get("evidence", []):
            key = (str(evidence.get("ref_type")), str(evidence.get("ref_id")))
            if key in seen:
                continue
            seen.add(key)
            try:
                record = resolve(Reference(*key), store=store, ctx=ctx)
            except (UnresolvableReference, ValueError, KeyError):
                # `check_evidence_resolves` owns rejection of dead references;
                # retaining the identifier here keeps this helper safe when it
                # is called directly by a diagnostic or unit test.
                continue
            out.append({
                "ref": {"ref_type": key[0], "ref_id": key[1]},
                "record": agent_views.redact_for_agent(record),
            })
    return out


def critic(store, state, draft: dict, *, user_query: str) -> CriticVerdict:
    """One LLM call. Not a loop, not a conversation."""
    payload = {
        "user_asked": user_query,
        "draft_reply": draft.get("draft_reply", ""),
        "claims": draft.get("claims", []),
        "evidence_context": _critic_evidence_context(store, state, draft),
    }
    turn = llm_client.complete_with_tools(
        [{"role": "system", "content": prompts.CRITIC_PROMPT},
         {"role": "user", "content": json.dumps(payload, indent=2, default=str)}],
        [prompts.CRITIC_TOOL],
        case_id=state.case_id, actor="critic")

    def _traced(verdict: CriticVerdict) -> CriticVerdict:
        trace.log_event(store, case_id=state.case_id, session=state.session,
                        thread=state.answers_turn, round=state.budget.get("rounds_used"),
                        phase="critic", entity="critic", event="critic.verdict",
                        input=payload,
                        output={"passed": verdict.passed,
                               "unsupported_claims": list(verdict.unsupported_claims),
                               "unresponsive": verdict.unresponsive,
                               "reason": verdict.reason})
        return verdict

    for c in turn.get("tool_calls") or []:
        if c["function"]["name"] == "critique":
            args = json.loads(c["function"].get("arguments") or "{}")
            return _traced(CriticVerdict(
                passed=bool(args.get("passed")),
                unsupported_claims=tuple(args.get("unsupported_claims") or ()),
                unresponsive=bool(args.get("unresponsive")),
                reason=args.get("reason", ""),
            ))
    # No structured verdict is not a pass. Failing open here would let a
    # malformed critic response ship an unchecked reply.
    return _traced(CriticVerdict(False, reason="critic returned no structured verdict"))


def reopen_gaps(state, verdict: CriticVerdict, draft: dict) -> list[str]:
    """A rejection re-opens a gap; it does not spawn a revision loop (R-13).

    Re-opening is **idempotent**: a second rejection naming the same claim
    updates the existing gap rather than minting a duplicate. Without this, a
    critic that dislikes one sentence twice produces two identical gaps and the
    plan render fills with garbage.
    """
    claims = draft.get("claims", [])
    reopened = []
    for item in verdict.unsupported_claims or ():
        idx = item.get("claim_index", 0)
        claim_text = claims[idx]["text"] if 0 <= idx < len(claims) else f"claim {idx}"
        key = f"critic: {claim_text}"
        existing = next((g for g in state.orch_plan if g.description == key), None)
        if existing is not None:
            existing.status = "queued"
            existing.resolution_plan = item.get("why", "")
            reopened.append(existing.id)
            continue
        gid = state.next_gap_id()
        state.orch_plan.append(Gap(
            gid,
            state.objectives[0].id if state.objectives else None,
            key,
            resolution_plan=item.get("why", ""),
            status="queued",
        ))
        reopened.append(gid)

    if verdict.unresponsive and not reopened:
        key = "critic: reply is not responsive to the question asked"
        existing = next((g for g in state.orch_plan if g.description == key), None)
        if existing is not None:
            existing.status = "queued"
            reopened.append(existing.id)
        else:
            gid = state.next_gap_id()
            state.orch_plan.append(Gap(
                gid, state.objectives[0].id if state.objectives else None, key,
                resolution_plan=verdict.reason, status="queued"))
            reopened.append(gid)
    return reopened


# ------------------------------------------------------------ 3 · assemble --

def write_missing_defects(store, state, manifest) -> list[str]:
    """THE ORDERING TRAP, and it is easy to get backwards.

    If the reply flags something with no `defect` record yet, the record is
    written HERE — before assemble — otherwise the reference assemble needs to
    cite does not resolve and the step fails on work it just did. This is the
    one place prose becomes a deliverable record, and it happens in code, from
    the manifest's flags, not from the model's say-so.
    """
    written = []
    existing = set(store.list_ids("defects", case_id=state.case_id))
    for flag in manifest.flags:
        if flag.get("ref_type") != "append-note":
            continue
        did = f"def-{len(existing) + len(written) + 1:03d}"
        origin = {"ref_type": "append-note", "ref_id": flag.get("ref_id")}
        store.write("defects", {
            "id": did,
            # `message`, not `summary`. And `defect_class` / `appears_at` /
            # `empirical_evidence` are all `not null` and were absent entirely — this
            # write could never have succeeded, which is why a run that had a defect to
            # record died instead of recording it.
            "message": flag.get("text") or "append-note flagged by the gate",
            # The profiler's vocabulary is not available here: this defect comes from a
            # gate flag, not a profile run. Naming the actual provenance beats guessing
            # at a class the profiler would have assigned.
            "defect_class": "append-note",
            "appears_at": [origin],
            # Nothing was measured — the gate flagged a note, it did not gather
            # evidence. An empty list says exactly that.
            "empirical_evidence": [],
            "derived_from": [origin],
        }, case_id=state.case_id, by_entity="orchestrator", id=did)
        written.append(did)
    return written


def assemble(store, state, manifest, extra_defects=(), extra_references=(),
             *, skip_unresolvable: bool = False) -> list[dict]:
    """references[] built from WHAT CHANGED IN THE BUCKETS, never from prose.

    The user is a PUSH consumer who cannot fetch, which is the entire reason
    `orch_submitTo_user_assembler_details` exists (R-54). Anything the model
    'cited' that is not in this set is a claim without a record — which is what
    the critic was for.
    """
    refs: set[tuple[str, str]] = set()

    for g in state.orch_plan:
        if g.status == "resolved":
            for ev in g.resolved_by:
                refs.add((ev["ref_type"], ev["ref_id"]))
        if g.status == "blocked_on_user" and g.blocked_on:
            refs.add((g.blocked_on["ref_type"], g.blocked_on["ref_id"]))

    for flag in manifest.flags:
        if flag.get("ref_id"):
            refs.add((flag["ref_type"], flag["ref_id"]))
    for did in extra_defects:
        refs.add(("defect", did))
    for ref in extra_references:
        refs.add((ref["ref_type"], ref["ref_id"]))

    # Deterministic and stable: dedupe, then sort by ref_type in REF_TYPES
    # order and ref_id within it. Two runs over the same state must produce the
    # same list in the same order, or ⑩ compares against a moving target.
    order = {rt: i for i, rt in enumerate(REF_TYPES)}
    ordered = sorted(refs, key=lambda r: (order.get(r[0], 99), r[1]))

    ctx = {"case_id": state.case_id, "session": state.session,
           "thread": state.answers_turn, "state": state}
    out = []
    for ref_type, ref_id in ordered:
        # Every reference must resolve before it is written. The ordinary path
        # raises on a dead pointer because that is a correctness bug. The
        # deterministic exhaustion fallback is different: it must still emit
        # a safe reply when a legacy/test state contains stale evidence, so it
        # drops only that dead pointer and never invents a replacement.
        try:
            resolve(Reference(ref_type, ref_id), store=store, ctx=ctx)
        except UnresolvableReference:
            if not skip_unresolvable:
                raise
            continue
        out.append({"ref_type": ref_type, "ref_id": ref_id})
    return out


_ASSEMBLER_KINDS = frozenset({
    "reconciliation", "file_explanation", "transaction", "calculation",
    "hypothesis", "user_question", "defect", "open_question", "append_note",
    "working_note", "workflow",
})


_KIND_OF = {
    # A relationship, not a single match, is the top-level reconciliation
    # unit now (T13) — `file-relationship` is what a task's `produced[]`
    # names (`reAct.md` § 9.7). `recon` (one `recon_data` match) still
    # resolves the same kind when something references one directly.
    "file-relationship": "reconciliation",
    "recon": "reconciliation",
    "recon-plan": "reconciliation",
    "file": "file_explanation",
    "column": "file_explanation",
    "cell": "file_explanation",
    "defect": "defect",
    "question": "open_question",
    "append-note": "append_note",
    "working-note": "working_note",
    "transaction": "transaction",
    "objective": "workflow",
    "gap": "workflow",
    "task": "workflow",
    "turn": "workflow",
    "reply": "workflow",
    "software-improvement": "workflow",
    "case": "workflow",
}

assert set(REF_TYPES) <= set(_KIND_OF), (
    "every reference that can reach a reply must have an assembler kind"
)
assert set(_KIND_OF.values()) <= _ASSEMBLER_KINDS


def assemble_details(store, state, references: list[dict]) -> dict:
    """One block per reference, tagged by kind. A projection: regenerate it
    whole, never patch it."""
    ctx = {"case_id": state.case_id, "session": state.session,
           "thread": state.answers_turn, "state": state}
    blocks = []
    for ref in references:
        record = resolve(Reference(ref["ref_type"], ref["ref_id"]), store=store, ctx=ctx)
        blocks.append({
            "kind": _KIND_OF.get(ref["ref_type"], ref["ref_type"]),
            "ref": ref,
            "data": record,
            "source": ref["ref_type"],
        })
    return {"assembled": blocks}


# ---------------------------------------------------------------- 4 · emit --

def emit(store, state, draft: dict, references: list[dict]) -> str:
    """Three records, all of them.

    The assistant turn is written LAST on purpose: if emit fails halfway, the
    worst case is a reply on disk the conversation has not picked up yet,
    rather than a conversation citing a reply that does not exist.
    """
    n = len(store.list_ids("orch_submitTo_user", case_id=state.case_id))
    reply_id = f"reply-{n + 1:03d}"

    store.write("orch_submitTo_user", {
        # `reply_id` only. It used to carry an `id` key holding the same
        # string; `id` is this record's id FIELD on disk and not a column, so
        # the duplicate was invisible until Postgres rejected it.
        "reply_id": reply_id,
        "answers_turn": state.answers_turn,
        "reply": draft.get("draft_reply", ""),
        "references": references,
        # No critic_checked flag: the assembler only runs after the critic
        # passes, so the flag is moot.
    }, case_id=state.case_id, by_entity="orchestrator", id=reply_id)

    details = assemble_details(store, state, references)
    store.write("orch_submitTo_user_assembler_details",
                {"reply_id": reply_id, **details},
                case_id=state.case_id, by_entity="system", id=reply_id)

    store.append("turns", {
        "turn_id": f"turn-{_next_turn_no(store, state):03d}",
        "type": "assistant",
        # A REFERENCE, never the prose. `turns_shape` requires `text is null`
        # on an assistant turn, and the reason is not merely schema tidiness:
        # the reply is edited and re-assembled in `orch_submitTo_user`, and a
        # copy of it here is a second version that silently goes stale.
        # `recon_bridge._turn_text` resolves it for the chat rail.
        "reply_id": reply_id,
        # No `handled` flag either: an assistant turn is output, never an input
        # waiting to be picked up, so there is nothing to claim. Readers ask
        # "is this a user turn without a claim?" — see recon_bridge.get_chat.
    }, case_id=state.case_id, by_entity="orchestrator", session=state.session)
    trace.log_event(store, case_id=state.case_id, session=state.session,
                    thread=state.answers_turn, round=state.budget.get("rounds_used"),
                    phase="emit", entity="orchestrator", event="closeout.emit",
                    input={"draft_reply": draft.get("draft_reply", "")},
                    output={"reply_id": reply_id, "references": references})
    return reply_id


def _gap_description(state, entry: dict) -> str:
    """Prefer the human-readable gap text over its internal identifier."""
    if entry.get("description"):
        return str(entry["description"])
    try:
        description = state.gap(str(entry["gap"])).description
    except (KeyError, AttributeError):
        description = None
    return str(description or "the outstanding requirement")


def _fallback_draft(manifest, state) -> tuple[dict, list[dict]]:
    """Build a safe, evidence-linked reply after critic exhaustion.

    A rejected model draft must never leave the chat blank. This fallback is
    code-authored from the gate manifest, contains no inferred financial claim,
    and cites the exact question/gap/flag that produced each line.
    """
    lines = ["The case is not yet ready for a final report."]
    claims: list[dict] = []
    refs: list[dict] = []

    for entry in manifest.require_user_action:
        description = _gap_description(state, entry)
        ref = {
            "ref_type": "question" if entry.get("question") else "gap",
            "ref_id": entry.get("question") or entry["gap"],
        }
        text = f"Human input is still required: {description}."
        lines.append(f"Action required: {description}.")
        claims.append({"text": text, "evidence": [ref]})
        refs.append(ref)

    for entry in manifest.remaining_require_user_action:
        description = _gap_description(state, entry)
        ref = {"ref_type": "gap", "ref_id": entry["gap"]}
        why = entry.get("why") or "no verified resolution yet"
        text = f"{description} remains unresolved: {why}."
        lines.append(f"Still unresolved: {description} — {why}.")
        claims.append({"text": text, "evidence": [ref]})
        refs.append(ref)

    for flag in manifest.flags:
        if not flag.get("ref_type") or not flag.get("ref_id"):
            continue
        ref = {"ref_type": flag["ref_type"], "ref_id": flag["ref_id"]}
        text = f"The workflow flagged: {flag.get('text') or flag['ref_id']}."
        lines.append(f"Flag: {flag.get('text') or flag['ref_id']}.")
        claims.append({"text": text, "evidence": [ref]})
        refs.append(ref)

    if not claims:
        lines.append("Please review the case and try again after the next required input is available.")
    return {"draft_reply": "\n".join(lines), "claims": claims}, refs


def emit_fallback(store, state, manifest) -> str:
    """Emit the deterministic final response used when model close-out exhausts."""
    draft, refs = _fallback_draft(manifest, state)
    references = assemble(
        store, state, manifest, extra_references=refs, skip_unresolvable=True,
    )
    return emit(store, state, draft, references)


def _next_turn_no(store, state) -> int:
    return len(store.read("turns", case_id=state.case_id, session=state.session)) + 1


# ------------------------------------------------------------ the sequence --

def close_out(store, state, *, manifest, user_query: str, reads_tools, action_tools,
              messages: list[dict]) -> str | None:
    """Returns the reply_id, or None if the critic rejected and gaps re-opened.

    A rejection emits NOTHING — no orch_submitTo_user, no assistant turn, no
    partial reply. The user must never see a draft the critic refused.
    """
    draft = think_and_draft(store, state, manifest=manifest, user_query=user_query,
                            reads_tools=reads_tools, action_tools=action_tools,
                            messages=messages)

    resolution_errors = check_evidence_resolves(store, state, draft)
    if resolution_errors:
        verdict = CriticVerdict(
            False,
            unsupported_claims=tuple(
                {"claim_index": int(e.split()[1]), "why": e} for e in resolution_errors),
            reason="; ".join(resolution_errors),
        )
        trace.log_event(store, case_id=state.case_id, session=state.session,
                        thread=state.answers_turn, round=state.budget.get("rounds_used"),
                        phase="critic", entity="system", event="check_evidence_resolves",
                        input={"draft_reply": draft.get("draft_reply", "")},
                        output={"passed": False, "resolution_errors": resolution_errors})
    else:
        verdict = critic(store, state, draft, user_query=user_query)

    if not verdict.passed:
        # Log the REASON. A rejection correctly emits nothing to the user, but it also
        # used to leave no trace anywhere the operator could see: a run would burn its
        # whole round budget, return `reply: null`, and give no clue whether the critic
        # was right. The draft itself still never leaves this function.
        print(f"[closeout] critic REJECTED (round budget continues): {verdict.reason}",
              flush=True)
        for c in verdict.unsupported_claims or ():
            print(f"[closeout]   unsupported: {c}", flush=True)
        reopen_gaps(state, verdict, draft)
        return None

    # The critic's call may have been the one on the wire when Stop landed. A
    # stopped turn gets no reply after its "Stopped." — checked before the first
    # write of the emit sequence, not just before the next model call.
    llm_client.check_stop()
    action_tools.critic_passed = True
    defects = write_missing_defects(store, state, manifest)
    references = assemble(store, state, manifest, extra_defects=defects)
    return emit(store, state, draft, references)
