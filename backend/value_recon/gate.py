"""gate.py — the recon-job-gate: `end_of_run_gate`, code only, never an LLM.

Everything re-read from the database at gate time (recon-crux.md § 4,
reAct.md § 13.3) — never from the batch loop's in-memory state, which is
exactly what a gate exists to not trust.

**The `params` check compares against the hash taken when the run opened.**
`run_rules` stores `params_hash(params)` on the run (`file_relationship_runs.
params_hash`, added 2026-09-18); this gate hashes the relationship's params
NOW and compares. Before that column existed the check compared the params to
themselves and could never fail (`notes/PRD.md` `V-14`). A run opened before
the column existed has no stored hash — the check says so in its `note`
rather than claiming a comparison it could not make.

**A check may be `skipped` or `not_applicable` without failing the run** —
`start-batches` records a Phase 3 that could not apply, or a combination
search that was cut short, as its own check so the reason is on the gate
rather than lost. Only `fail` fails.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from . import params as params_mod
try:
    from store.port import NotFound
except ModuleNotFoundError:  # direct service imports in legacy test runners
    NotFound = type("NotFound", (Exception,), {})

_REASONS = frozenset({"exact", "rounding", "merge-split", "fee", "identical"})
_EVIDENCE_FIELDS = frozenset({"amount", "date", "name", "show-only"})
_CONFIDENCE = frozenset({"high", "medium", "low"})
_TOLERANCE = Decimal("0.01")


def params_hash(params: dict) -> str:
    """The one definition of a params block's identity — `run_rules` stores it
    when a run opens, `_check_params` recomputes it at the end."""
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
            if not chosen:
                errors.append(f"{m['id']}: evidence {field!r} names a field the chosen "
                              f"rows have no value for")
            elif against and (chosen & against):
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


def _check_params(params: dict, stored_hash: str | None) -> dict:
    now = params_hash(params)
    if stored_hash is None:
        return {"check": "params", "result": "pass",
               "note": f"now={now}; no hash was stored when this run opened (the run "
                       f"predates file_relationship_runs.params_hash), so there is "
                       f"nothing to compare against", "errors": []}
    ok = stored_hash == now
    return {"check": "params", "result": "pass" if ok else "fail",
           "note": f"stored={stored_hash} now={now}",
           "errors": [] if ok else ["the relationship's params changed after this run "
                                    "opened — its matches were made under different params"]}


def end_of_run_gate(store, repo, case_id: str, rel_id: str, run: int, *,
                    extra_checks: list[dict] | None = None) -> dict:
    """`extra_checks` are facts about the run the caller knows and this gate
    cannot re-derive — a Phase 3 that could not apply, a combination search cut
    short. They land on the gate record beside the seven checks; a `fail` among
    them fails the run like any other."""
    rel = repo.get_relationship(case_id, rel_id)
    params = rel["params"]
    this_run = next((r for r in rel.get("runs") or [] if r["run"] == run), {})
    live = repo.live_matches(case_id, rel_id)
    unmatched = repo.unmatched(case_id, rel_id)
    try:
        transaction_envelope = store.read("case_all_transactions", case_id=case_id)
    except NotFound:
        # A relationship can be opened before the first extraction completes.
        # That is an empty evidence set, not a store corruption; the gate then
        # reports the resulting unmatched/residual state honestly.
        transaction_envelope = {"records": []}
    txns_by_id = {t["transaction_id"]: t
                  for t in transaction_envelope.get("records") or []}

    checks = [
        _check_schema(live),
        _check_re_sum(live, txns_by_id, params),
        _check_reason_signature(live, params),
        _check_evidence(live, txns_by_id, params),
        _check_one_live_match(live),
        _check_totals(rel, live, unmatched, txns_by_id, params),
        _check_params(params, this_run.get("params_hash")),
        *(extra_checks or []),
    ]
    passed = all(c["result"] != "fail" for c in checks)
    gate = {
        "gate_function": "value_recon.gate.end_of_run_gate",
        "exit": "accepted" if passed else "forced_invalid_outcome",
        "checks": checks,
    }
    if not passed:
        gate["exit_code"] = 2
    return gate
