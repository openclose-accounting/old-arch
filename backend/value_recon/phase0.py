"""phase0.py — Phase 0 (`recon-crux.md`): propose a relationship, put a plan
of them in front of the user, and write what they approve.

Three code paths, three different lifetimes:

- `propose_relationship` writes one `recon_plan` entry, `phase: proposed`,
  with the relationship as proposed sitting in `proposal` — nothing on
  Bucket 2 yet.
- `propose_plan` is agent-recon asking the user to sign off on one or more
  of those entries together, as one `plan_approval` question. Re-proposing
  the identical set of plan ids while the card is still open — or still
  unanswered — never opens a second card (`reAct.md` R-99): ids, in order,
  are the whole identity of a plan, exactly as `recon_adapter.py`'s
  `propose_recon_plan` already treats `recon_id`s.
- `approve` is what an `approved` verdict on that question triggers
  (`run.py`'s answer branch, D4): for every plan entry the question named,
  mint the `file_relationship` and flip the plan to `confirmed`, both in one
  `repo.approve_plan` transaction — never two writes an observer could catch
  half-done.

`refuse(...)` is deliberately not here — an `amended` verdict is just a
different answer text the proposing model reads on its next turn; there is
no separate code path for it.
"""

from __future__ import annotations

from . import params as params_mod


def _files_by_side(store, case_id: str, lhs: list[dict], rhs: list[dict]) -> dict:
    """`{"lhs": {file_id: [header, ...]}, "rhs": {...}}` — `validate_params`'s
    input shape, built from whatever `case_all_transactions` already holds
    for each file named on either side."""
    from store.port import NotFound  # noqa: PLC0415 — see db_runner.py's own lazy imports

    try:
        records = store.read("case_all_transactions", case_id=case_id).get("records") or []
    except NotFound:
        records = []
    headers_by_file: dict[str, set] = {}
    for r in records:
        headers_by_file.setdefault(r["file_id"], set()).update((r.get("columns") or {}).keys())

    def side_map(side):
        return {f["file_id"]: sorted(headers_by_file.get(f["file_id"], set())) for f in side}

    return {"lhs": side_map(lhs), "rhs": side_map(rhs)}


def _next_plan_id(store, case_id: str) -> str:
    existing = store.list_ids("recon_plan", case_id=case_id)
    nums = [int(i.split("-", 1)[1]) for i in existing if i.startswith("plan-")]
    return f"plan-{(max(nums) + 1) if nums else 1:02d}"


def _next_question_id(store, case_id: str) -> str:
    existing = store.list_ids("questions", case_id=case_id)
    nums = [int(i.split("-", 1)[1]) for i in existing if i.startswith("q-")]
    return f"q-{(max(nums) + 1) if nums else 1:02d}"


def propose_relationship(store, case_id: str, *, about: str, relationship_type: str,
                         lhs: list[dict], rhs: list[dict], params: dict,
                         by_entity: str) -> dict:
    """Refuses (never raises) when a file named on either side is not on the
    case, a side is empty, or `params` does not check out. Otherwise writes
    the `recon_plan` entry and returns `{"plan_id": ...}`."""
    if relationship_type != "value":
        return {"refused": "relationship_type must be 'value'; it is the only supported "
                "relationship type"}

    for side_name, side in (("lhs", lhs), ("rhs", rhs)):
        if not side:
            return {"refused": f"{side_name} is empty"}
        for f in side:
            if not isinstance(f, dict):
                return {"refused": f"{side_name} entries must be objects"}
            file_id = (f or {}).get("file_id")
            if not file_id or not store.exists("file_profiles", case_id=case_id, id=file_id):
                return {"refused": f"file {file_id!r} is not on this case"}
            sheets = f.get("sheets")
            if not isinstance(sheets, list) or not sheets:
                return {"refused": f"{side_name} file {file_id!r} must name one or more sheets"}
            profile = store.read("file_profiles", case_id=case_id, id=file_id)
            available_sheets = set(profile.get("sheets") or [])
            unknown_sheets = [sheet for sheet in sheets if sheet not in available_sheets]
            if unknown_sheets:
                return {"refused": f"{side_name} file {file_id!r} names unknown sheet(s): "
                        f"{unknown_sheets}"}

    errors = params_mod.validate_params(params, _files_by_side(store, case_id, lhs, rhs))
    if errors:
        return {"refused": errors}

    plan_id = _next_plan_id(store, case_id)
    store.write("recon_plan", {
        "id": plan_id,   # PgStore injects the id column itself; JsonStore does not.
        "file_relationship_id": None,
        "proposal": {"relationship_type": relationship_type, "lhs": lhs, "rhs": rhs,
                     "params": params},
        "about": about,
        "phase": "proposed",
    }, case_id=case_id, by_entity=by_entity, id=plan_id)
    return {"plan_id": plan_id}


def _plan_ids(proposal: dict | None) -> list[str]:
    return [s.get("plan_id") for s in (proposal or {}).get("steps") or []]


def _q_ordinal(qid: str) -> tuple[int, str]:
    tail = qid.rsplit("-", 1)[-1]
    return (int(tail) if tail.isdigit() else 1 << 30, qid)


def _normalize_relationship_side(side: list[dict] | None) -> list[dict]:
    """Return the persisted relationship shape, including old plan entries.

    Early synthetic plans used the singular ``sheet`` key while the current
    contract uses ``sheets``.  Approval is a compatibility boundary: it must
    not pass an old shape into the database constraint, and it must not make a
    user re-approve an otherwise valid historical proposal.
    """
    normalized = []
    for file_entry in side or []:
        if not isinstance(file_entry, dict):
            raise ValueError("relationship side entries must be objects")
        file_id = file_entry.get("file_id")
        sheets = file_entry.get("sheets")
        if sheets is None and file_entry.get("sheet") is not None:
            sheets = [file_entry["sheet"]]
        if not file_id or not isinstance(sheets, list) or not sheets:
            raise ValueError("relationship side entries require file_id and sheets")
        normalized.append({
            "file_id": str(file_id),
            "sheets": [str(sheet) for sheet in sheets],
        })
    return normalized


def propose_plan(store, case_id: str, *, summary: str, steps: list[dict], session: str,
                 by_entity: str) -> dict:
    """Every `steps[].plan_id` must name a `recon_plan` entry that is still
    `proposed`, else refused outright — an approved entry has already moved
    to `confirmed` (see `approve`), so re-proposing it lands here, not in
    the same-plan check below."""
    from store.port import NotFound  # noqa: PLC0415 — see db_runner.py's own lazy imports

    plan_ids: list[str] = []
    step_rows = [s for s in (steps or []) if isinstance(s, dict) and s.get("plan_id")]
    if not step_rows:
        return {"refused": "no steps named"}

    for s in step_rows:
        pid = s["plan_id"]
        plan_ids.append(pid)
        try:
            entry = store.read("recon_plan", case_id=case_id, id=pid)
        except NotFound:
            return {"refused": f"no such plan entry: {pid!r}"}
        if entry.get("phase") != "proposed":
            return {"refused": f"{pid} is not proposed (phase is {entry.get('phase')!r})"}

    proposal = {
        "summary": summary,
        "steps": [{"plan_id": s["plan_id"],
                   "about": store.read("recon_plan", case_id=case_id, id=s["plan_id"]).get("about"),
                   "why": s.get("why", "")}
                  for s in step_rows],
    }

    rows = [store.read("questions", case_id=case_id, id=qid)
            for qid in store.list_ids("questions", case_id=case_id)]
    approvals = sorted((r for r in rows if r.get("kind") == "plan_approval"),
                       key=lambda r: _q_ordinal(r["id"]))
    latest = approvals[-1] if approvals else None

    if latest is not None and not latest.get("answer"):
        # Still outstanding. Re-proposing would queue a second card asking
        # the same thing of the same person (R-99).
        return {"status": "awaiting_approval", "question_id": latest["id"],
                "note": "a plan is already waiting on the user — stop and wait"}

    if latest is not None and _plan_ids(latest.get("proposal")) == plan_ids:
        # Identity is the ordered plan_id sequence, nothing else (R-99) —
        # `summary`/`why` are the model's words ABOUT the plan, not part of
        # what the user actually signed. In practice only `amended` reaches
        # here: an `approved` verdict already moved every entry to
        # `confirmed`, which the `phase != "proposed"` check above catches
        # before this comparison ever runs.
        answer = latest["answer"]
        return {"status": "amended" if answer.get("verdict") == "amended" else "approved",
                "question_id": latest["id"], "their_answer": answer.get("text", "")}

    qid = _next_question_id(store, case_id)
    store.write("questions", {
        "id": qid,   # PgStore injects the id column itself; JsonStore does not.
        "kind": "plan_approval", "status": "open",
        "question": summary, "proposal": proposal,
        "session_id": session, "asked_at": None, "answer": None,
        "blocks": [{"ref_type": "recon-plan", "ref_id": pid} for pid in plan_ids],
    }, case_id=case_id, by_entity=by_entity, id=qid)
    return {"status": "awaiting_approval", "question_id": qid}


def approve(store, repo, case_id: str, question_id: str, user_id: str | None) -> dict:
    """Called when a `plan_approval` question is answered `approved`
    (`run.py`'s answer branch, D4). For every plan entry the question named:
    mint its `file_relationship` and confirm the plan, in one
    `repo.approve_plan` transaction each."""
    question = store.read("questions", case_id=case_id, id=question_id)
    if question.get("kind") != "plan_approval":
        raise ValueError(f"{question_id} is not a plan_approval question")

    created = []
    for step in (question.get("proposal") or {}).get("steps") or []:
        plan_id = step["plan_id"]
        entry = store.read("recon_plan", case_id=case_id, id=plan_id)
        proposal = entry.get("proposal")
        if proposal is None:
            # Already confirmed — a re-run of an approval already applied.
            created.append({"plan_id": plan_id,
                           "file_relationship_id": entry.get("file_relationship_id")})
            continue
        rel = {
            "relationship_type": proposal["relationship_type"],
            "lhs": _normalize_relationship_side(proposal.get("lhs")),
            "rhs": _normalize_relationship_side(proposal.get("rhs")),
            "params": proposal["params"],
            "by_entity": "system",   # reAct.md § 9.6 — the approving user is on the question
        }
        rel_id = repo.approve_plan(case_id, plan_id, rel, user_id)
        created.append({"plan_id": plan_id, "file_relationship_id": rel_id})

    return {"question_id": question_id, "created": created}
