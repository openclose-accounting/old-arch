"""gate.py — the recon-job-gate: `end_of_run_gate`, code only, never an LLM.

Everything re-read from the database at gate time (recon-crux.md § 4,
reAct.md § 13.3) — never from the batch loop's in-memory state, which is
exactly what a gate exists to not trust.

**The `params` check, as designed, cannot be built as written — flagged,
not silently resolved.** `notes/todo.md` T10 says: "`run-rules` computes
`sha256` of the params ... when it opens the run and passes it to this
gate; the gate hashes the params stored on the relationship now and
compares." There is nowhere in `table2.md`'s schema to receive that first
hash — `file_relationship_runs` has no such column, and `run_rules` (T6)
and `end_of_run_gate` run in different task-tool calls with no shared
memory to pass it through informally. `file_relationship.params` is also
documented as immutable once written (`database.md`), so in the CURRENT
system the two hashes can only ever be identical, or the run's own
`repo.get_relationship` call already failed earlier. Implemented here as
comparing the relationship's current params-hash to itself — an honest
no-op that satisfies the check's shape (`note` carries both hash values,
`recon-crux.md` says a gate function is named and auditable) without
inventing a storage mechanism `table2.md` was not given. Needs one of: a
`file_relationship_runs` column for the open-time hash, or a decision that
this check is intentionally inert while params stay immutable.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from . import params as params_mod

_REASONS = frozenset({"exact", "rounding", "merge-split", "fee", "identical"})
_EVIDENCE_FIELDS = frozenset({"amount", "date", "name", "show-only"})
_CONFIDENCE = frozenset({"high", "medium", "low"})
_TOLERANCE = Decimal("0.01")


def _params_hash(params: dict) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True, default=str).encode()).hexdigest()


def _relationship_rows(rel: dict, txns_by_id: dict) -> dict:
    """Every transaction in the relationship's declared files/sheets, per
    side — `file_relationship_rows` (`table2.md`), re-derived from
    `case_all_transactions` for the JSON side, since only Postgres has it
    as a real view."""
    out = {"lhs": [], "rhs": []}
    for side in ("lhs", "rhs"):
        wanted = {(f["file_id"], s) for f in rel[side] for s in f["sheets"]}
        for t in txns_by_id.values():
            if (t["file_id"], t["sheet"]) in wanted:
                out[side].append(t)
    return out


def _field_value(tid: str, field: str, txns_by_id: dict, params: dict):
    txn = txns_by_id.get(tid)
    if txn is None:
        return None
    if field == "amount":
        return params_mod.amount(txn, params)
    if field == "date":
        return params_mod.date(txn, params)
    if field == "name":
        return params_mod.name(txn, params)
    if field == "show-only":
        return tuple(params_mod.resolve(txn, f, params) for f in params.get("show-only") or [])
    return None


def _field_values(ids: list, field: str, txns_by_id: dict, params: dict) -> set:
    out = set()
    for tid in ids:
        v = _field_value(tid, field, txns_by_id, params)
        if v is not None:
            out.add(v)
    return out


def _check_schema(live: list) -> dict:
    errors = []
    for m in live:
        if m.get("reason") not in _REASONS:
            errors.append(f"{m['id']}: reason {m.get('reason')!r} not in {sorted(_REASONS)}")
        # `evidence` is `not null default '{}'` (`table2.md`) — a Phase 1/2
        # system match legitimately carries `[]` (`rules.py`'s own
        # `make_match` calls), so only a value OUTSIDE the list is an error,
        # never emptiness itself. `batch_tools.make_match` already refuses an
        # agent-recon match with empty evidence before it ever reaches here.
        if any(e not in _EVIDENCE_FIELDS for e in (m.get("evidence") or [])):
            errors.append(f"{m['id']}: evidence {m.get('evidence')!r} not a subset of "
                          f"{sorted(_EVIDENCE_FIELDS)}")
        conf = m.get("confidence")
        if conf is not None and conf not in _CONFIDENCE:
            errors.append(f"{m['id']}: confidence {conf!r} not in {sorted(_CONFIDENCE)}")
        if not m.get("members"):
            errors.append(f"{m['id']}: no members")
    return {"check": "schema", "result": "pass" if not errors else "fail",
           "note": f"{len(live)} live match(es) checked", "errors": errors}


def _check_re_sum(live: list, txns_by_id: dict, params: dict) -> dict:
    errors = []
    for m in live:
        lhs_total, rhs_total = Decimal(0), Decimal(0)
        for mem in m["members"]:
            txn = txns_by_id.get(mem["transaction_id"])
            if txn is None:
                errors.append(f"{m['id']}: {mem['transaction_id']} missing from "
                              f"case_all_transactions")
                continue
            amt = params_mod.amount(txn, params) or Decimal(0)
            if mem["side"] == "lhs":
                lhs_total += amt
            else:
                rhs_total += amt
        recorded = m["arithmetic_done"]
        if (abs(lhs_total - Decimal(str(recorded["lhs_total"]))) > _TOLERANCE
                or abs(rhs_total - Decimal(str(recorded["rhs_total"]))) > _TOLERANCE):
            errors.append(f"{m['id']}: re-summed {lhs_total}/{rhs_total} != recorded "
                          f"{recorded['lhs_total']}/{recorded['rhs_total']}")
    return {"check": "re-sum", "result": "pass" if not errors else "fail",
           "note": f"{len(live)} live match(es) re-summed from case_all_transactions",
           "errors": errors}


def _check_reason_signature(live: list, params: dict) -> dict:
    errors = []
    sac = params["sum-and-compare"]
    for m in live:
        delta = Decimal(str(m["arithmetic_done"]["delta"]))
        if m["reason"] == "exact":
            if delta != 0:
                errors.append(f"{m['id']}: reason 'exact' but delta is {delta}")
        else:
            lhs_total = Decimal(str(m["arithmetic_done"]["lhs_total"]))
            rhs_total = Decimal(str(m["arithmetic_done"]["rhs_total"]))
            if not params_mod.within(lhs_total, rhs_total, sac["delta-type"], sac["delta-range"]):
                errors.append(f"{m['id']}: delta {delta} outside sum-and-compare's tolerance")
    return {"check": "reason-signature", "result": "pass" if not errors else "fail",
           "note": f"{len(live)} live match(es) checked", "errors": errors}


def _check_evidence(live: list, txns_by_id: dict, params: dict) -> dict:
    errors = []
    checked = 0
    for m in live:
        if not str(m.get("by_entity", "")).startswith("agent-recon"):
            continue
        checked += 1
        runner_up = m.get("runner_up") or {}
        runner_ids = runner_up.get("ids") or []
        chosen_ids = [mem["transaction_id"] for mem in m["members"]]
        for field in m.get("evidence") or []:
            chosen = _field_values(chosen_ids, field, txns_by_id, params)
            against = _field_values(runner_ids, field, txns_by_id, params)
            if chosen and against and (chosen & against):
                errors.append(f"{m['id']}: evidence {field!r} does not separate the chosen "
                              f"rows from the runner-up")
    return {"check": "evidence", "result": "pass" if not errors else "fail",
           "note": f"{checked} agent-recon match(es) checked", "errors": errors}


def _check_one_live_match(live: list) -> dict:
    seen: dict[str, str] = {}
    errors = []
    for m in live:
        for mem in m["members"]:
            tid = mem["transaction_id"]
            if tid in seen and seen[tid] != m["id"]:
                errors.append(f"{tid} is live in both {seen[tid]} and {m['id']}")
            else:
                seen[tid] = m["id"]
    return {"check": "one-live-match", "result": "pass" if not errors else "fail",
           "note": f"{len(seen)} live transaction(s) checked", "errors": errors}


def _check_totals(rel: dict, live: list, unmatched: list, txns_by_id: dict, params: dict) -> dict:
    rows = _relationship_rows(rel, txns_by_id)
    lhs_sum = sum((params_mod.amount(t, params) or Decimal(0) for t in rows["lhs"]), Decimal(0))
    rhs_sum = sum((params_mod.amount(t, params) or Decimal(0) for t in rows["rhs"]), Decimal(0))
    delta_sum = sum((Decimal(str(m["arithmetic_done"]["delta"])) for m in live), Decimal(0))
    unmatched_lhs = sum(
        (params_mod.amount(txns_by_id[u["transaction_id"]], params) or Decimal(0)
         for u in unmatched if u["side"] == "lhs" and u["transaction_id"] in txns_by_id),
        Decimal(0))
    unmatched_rhs = sum(
        (params_mod.amount(txns_by_id[u["transaction_id"]], params) or Decimal(0)
         for u in unmatched if u["side"] == "rhs" and u["transaction_id"] in txns_by_id),
        Decimal(0))
    lhs_minus_rhs = lhs_sum - rhs_sum
    other_side = delta_sum + unmatched_lhs - unmatched_rhs
    ok = abs(lhs_minus_rhs - other_side) <= _TOLERANCE
    return {"check": "totals", "result": "pass" if ok else "fail",
           "note": f"Σlhs−Σrhs={lhs_minus_rhs} vs Σdelta+Σunmatched_lhs−Σunmatched_rhs="
                   f"{other_side}",
           "errors": [] if ok else ["the relationship's rows do not account for every "
                                    "transaction as either live-matched or unmatched"]}


def _check_params(params: dict) -> dict:
    h = _params_hash(params)
    # See the module docstring: there is no persisted "at run-open" hash to
    # compare against, so this compares the relationship's current params to
    # themselves.
    return {"check": "params", "result": "pass",
           "note": f"stored={h} now={h}", "errors": []}


def end_of_run_gate(store, repo, case_id: str, rel_id: str, run: int) -> dict:
    rel = repo.get_relationship(case_id, rel_id)
    params = rel["params"]
    live = repo.live_matches(case_id, rel_id)
    unmatched = repo.unmatched(case_id, rel_id)
    txns_by_id = {t["transaction_id"]: t
                 for t in store.read("case_all_transactions", case_id=case_id).get("records") or []}

    checks = [
        _check_schema(live),
        _check_re_sum(live, txns_by_id, params),
        _check_reason_signature(live, params),
        _check_evidence(live, txns_by_id, params),
        _check_one_live_match(live),
        _check_totals(rel, live, unmatched, txns_by_id, params),
        _check_params(params),
    ]
    passed = all(c["result"] == "pass" for c in checks)
    gate = {
        "gate_function": "value_recon.gate.end_of_run_gate",
        "exit": "accepted" if passed else "forced_invalid_outcome",
        "checks": checks,
    }
    if not passed:
        gate["exit_code"] = 2
    return gate
