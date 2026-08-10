"""§3 — Tie Planning: the Recon Planner (p4-spec.md §3). Decides what should
equal what *across* sources, instantiated from the tie catalogue. Unlike p3's
Sub-C, this is one session, no tools, no ledger — a thin wrapper over a
backend call plus static validation, not the full harness (p4-design.md's
porting map: "the Recon Planner does not need the full harness").

The heuristic backend is not a hardcoded fixture lookup (unlike p3's
heuristic agent) — it mechanically matches the inventory against the
catalogue's measure-prefix templates, so it produces a real (if naive)
tie plan for *any* case, including the mike-a single-file regression
(empty inventory-pairing -> tie_instances: [], everything unmatched).
"""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from typing import Optional

from .catalogue import Catalogue

_NON_RECONCILING_MEASURE_PREFIXES = ("stats.",)  # count-kind: never a tie candidate

_SYSTEM = """You are the Recon Planner for an accounting reconciliation \
pipeline. You never see transaction values — only a measure inventory (which \
canonical measures each source file reports, at what grain, over what \
periods and outlets) and a catalogue of standard accounting tie types. Your \
job: propose concrete tie instances — pairs of (source file, measure(s)) \
across DIFFERENT source files (except balance_roll and aggregation, which \
are legitimate same-file self-ties) that should numerically agree, using the \
catalogue's tie_types as your vocabulary of what *kinds* of relationships \
exist in accounting. Every proposal is only a hypothesis: a separate \
deterministic step will execute it against real values and reject it if the \
numbers do not actually agree — a wrong pairing costs one rejected tie, never \
a wrong conclusion. So propose freely where there is a plausible accounting \
rationale.

Every measure in the inventory must end up referenced by at least one tie \
instance OR listed in unmatched_measures with a reason — silence about a \
measure is not allowed.

Return ONLY a JSON object of this exact shape:
{
  "tie_instances": [
    {
      "tie_id": "<short unique id>",
      "tie_type": "<one of the catalogue's tie_type names>",
      "lhs": {"source_file_name": "...", "measures": ["..."], "agg": null or "sum_over_period", "period_shift_days": 0},
      "rhs": {"source_file_name": "...", "measures": ["..."], "agg": null, "period_shift_days": 0},
      "align_on": ["period", "outlet"],
      "tolerance": {"policy": "<one of the catalogue's tolerance_policies names>"},
      "rationale": "<one sentence>"
    }
  ],
  "unmatched_measures": [
    {"source_file_name": "...", "measure": "...", "reason": "..."}
  ]
}

Rules:
- "measures" is always a list — a single measure is a one-item list; a
  multi-measure sum (e.g. completeness's "sum of every clearing.* measure")
  lists every measure summed together on that side.
- "agg": "sum_over_period" means this side's finer-grain (day) instances are
  summed to match the other side's coarser grain (month) before comparing.
- "period_shift_days" is only for balance_roll's next() semantics: shift the
  lhs side's period forward by N days to land on the rhs side's period grid
  (e.g. cf@day D compared against bf@day D+1 -> lhs period_shift_days: 1).
- Do not propose align_on: ["...", "outlet", ...] for a side whose inventory
  entry shows no outlet values (outlet_ever_null with no outlets listed) —
  that alignment is infeasible and will be rejected.
- Do not invent a tie_type not present in the catalogue, or a tolerance
  policy not present in tolerance_policies."""


# ---------------------------------------------------------------------------
# Measure inventory — code, NO VALUES
# ---------------------------------------------------------------------------

def build_measure_inventory(facts: list[dict]) -> list[dict]:
    groups: dict[tuple, dict] = {}
    for f in facts:
        measure = f.get("measure")
        if not measure or any(measure.startswith(p) for p in _NON_RECONCILING_MEASURE_PREFIXES):
            continue
        if not f.get("usable") or f.get("node_role") != "leaf":
            continue
        key = (f["source_file_name"], measure)
        g = groups.setdefault(key, {
            "source_file_name": f["source_file_name"], "measure": measure,
            "periods": set(), "grains": set(), "outlets": set(), "count": 0,
        })
        dims = f["dims"]
        if dims.get("period"):
            g["periods"].add(dims["period"])
        if dims.get("grain"):
            g["grains"].add(dims["grain"])
        g["outlets"].add(dims.get("outlet"))
        g["count"] += 1

    inventory = []
    for g in groups.values():
        periods = sorted(g["periods"])
        inventory.append({
            "source_file_name": g["source_file_name"],
            "measure": g["measure"],
            "dim_coverage": {
                "period_min": periods[0] if periods else None,
                "period_max": periods[-1] if periods else None,
                "grains": sorted(g["grains"]),
                "n_instances": len(periods) or g["count"],
            },
            "outlets": sorted(o for o in g["outlets"] if o is not None),
            "outlet_ever_null": None in g["outlets"],
            "count": g["count"],
        })
    return sorted(inventory, key=lambda x: (x["source_file_name"], x["measure"]))


# ---------------------------------------------------------------------------
# Session — thin wrapper, no harness
# ---------------------------------------------------------------------------

def run_planner(inventory: list[dict], catalogue: Catalogue, case: dict, *,
                 backend: str = "heuristic", agent_fn=None, capture: Optional[dict] = None,
                 validation_errors: Optional[list[dict]] = None,
                 tie_rejections: Optional[list[dict]] = None) -> dict:
    """Returns {"tie_instances": [...], "unmatched_measures": [...]} — §3's raw
    (not-yet-statically-validated) output. `validation_errors`, if passed, is
    the §3-internal one-shot re-prompt path (p4-spec.md §3 step 3): the
    specific static-validation failures from the first pass. `tie_rejections`
    is the separate §4->§3 one-shot re-prompt (p4-spec.md §4): scores + sample
    diffs for ties that executed cleanly but scored too low to trust — a
    different pairing may still explain them."""
    if agent_fn is not None:
        return agent_fn(inventory, catalogue, case)
    if backend == "heuristic":
        return _heuristic_plan(inventory, catalogue, capture=capture)
    if backend == "ai":
        return _ai_plan(inventory, catalogue, case, capture=capture,
                         validation_errors=validation_errors, tie_rejections=tie_rejections)
    if backend == "openai":
        return _openai_plan(inventory, catalogue, case, capture=capture,
                             validation_errors=validation_errors, tie_rejections=tie_rejections)
    raise ValueError(f"unknown backend: {backend!r}")


def plan_and_validate(inventory: list[dict], catalogue: Catalogue, case: dict, *,
                       backend: str = "heuristic", agent_fn=None) -> dict:
    """§3 end to end: propose -> statically validate -> one re-prompt on
    violations -> finalize (still-invalid dropped and logged). Returns
    {"tie_plan": {...}, "transcript": [...], "llm_in": [...], "llm_out": [...]}."""
    capture: dict = {}
    raw = run_planner(inventory, catalogue, case, backend=backend, agent_fn=agent_fn, capture=capture)
    accepted, rejected = validate_tie_instances(raw["tie_instances"], inventory, catalogue)
    transcript = [{"turn": 1, "rejected": rejected, "accepted_tie_ids": [ti["tie_id"] for ti in accepted]}]
    llm_ins, llm_outs = [capture.get("llm_in")], [capture.get("llm_out")]

    if rejected and backend in ("ai", "openai"):
        retry_capture: dict = {}
        retry_raw = run_planner(inventory, catalogue, case, backend=backend, agent_fn=agent_fn,
                                 capture=retry_capture, validation_errors=rejected)
        retry_accepted, retry_rejected = validate_tie_instances(retry_raw["tie_instances"], inventory, catalogue)
        transcript.append({"turn": 2, "reprompt_reason": "static validation errors", "rejected": retry_rejected,
                            "accepted_tie_ids": [ti["tie_id"] for ti in retry_accepted]})
        llm_ins.append(retry_capture.get("llm_in"))
        llm_outs.append(retry_capture.get("llm_out"))
        accepted = accepted + retry_accepted
        rejected = retry_rejected  # still-invalid after the retry — final, logged

    tie_plan = {"tie_instances": accepted, "unmatched_measures": raw["unmatched_measures"],
                "rejected_at_validation": rejected}
    return {"tie_plan": tie_plan, "transcript": transcript, "llm_in": llm_ins, "llm_out": llm_outs}


def _build_prompt(inventory: list[dict], catalogue: Catalogue, case: dict,
                   validation_errors: Optional[list[dict]] = None,
                   tie_rejections: Optional[list[dict]] = None) -> str:
    payload = {
        "case": {k: case[k] for k in ("case_id", "client_id", "entity_type", "country", "mode", "period")
                 if k in case},
        "outlets": sorted({f.get("outlet") for f in case.get("files", []) if f.get("outlet")}),
        "measure_inventory": inventory,
        "tie_catalogue": {
            "catalogue_version": catalogue.catalogue_version,
            "tolerance_policies": {n: {"kind": p.kind, **p.params} for n, p in catalogue.tolerance_policies.items()},
            "tie_types": [
                {"tie_type": t.tie_type, "description": t.description, "default_align_on": t.default_align_on,
                 "default_tolerance": t.default_tolerance}
                for t in catalogue.tie_types
            ],
        },
        "client_notes": case.get("client_notes", []),
        "user_notes": case.get("user_notes", []),
    }
    if validation_errors:
        payload["previous_attempt_validation_errors"] = validation_errors
        payload["instruction"] = (
            "Your previous tie_instances included the errors listed in "
            "previous_attempt_validation_errors. Fix or drop those specific "
            "instances (move any you cannot fix to unmatched_measures) and "
            "return a complete, corrected tie_instances + unmatched_measures."
        )
    if tie_rejections:
        payload["rejected_ties_needing_reconsideration"] = tie_rejections
        payload["instruction"] = (
            "The tie(s) in rejected_ties_needing_reconsideration executed "
            "cleanly but scored too low to trust (see each one's score and "
            "sample_diffs) — your original pairing was probably wrong. "
            "Propose a different pairing for that tie_type using the same "
            "inventory if one is plausible, or move the measure(s) to "
            "unmatched_measures if no better pairing exists. Return the "
            "complete corrected tie_instances + unmatched_measures."
        )
    return json.dumps(payload, indent=2)


def _strip_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        text = text[4:] if text.lower().startswith("json") else text
    return text.strip()


def _parse_output(text: str) -> dict:
    data = json.loads(_strip_fence(text))
    if not isinstance(data, dict):
        return {"tie_instances": [], "unmatched_measures": []}
    data.setdefault("tie_instances", [])
    data.setdefault("unmatched_measures", [])
    return data


def _anthropic_model() -> str:
    return os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")


def _ai_plan(inventory: list[dict], catalogue: Catalogue, case: dict, *, capture: Optional[dict] = None,
             validation_errors: Optional[list[dict]] = None, tie_rejections: Optional[list[dict]] = None) -> dict:
    try:
        import anthropic
    except ImportError as e:
        raise RuntimeError(
            "anthropic SDK not installed. `pip install anthropic`, or run with backend='heuristic'."
        ) from e

    user_prompt = _build_prompt(inventory, catalogue, case, validation_errors, tie_rejections)
    if capture is not None:
        capture["llm_in"] = {"system": _SYSTEM, "user": user_prompt}

    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=_anthropic_model(), max_tokens=8192, system=_SYSTEM,
        messages=[{"role": "user", "content": user_prompt}],
    )
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    if capture is not None:
        capture["llm_out"] = text
    return _parse_output(text)


def _openai_cfg() -> tuple[str, Optional[str], str]:
    base = os.environ.get("OPENAI_BASE_URL", "https://api.ilmu.ai/v1")
    key = os.environ.get("OPENAI_API_KEY") or os.environ.get("ILMU_API_KEY")
    model = os.environ.get("OPENAI_MODEL", "ilmu-glm-5.1")
    return base, key, model


def _openai_plan(inventory: list[dict], catalogue: Catalogue, case: dict, *, capture: Optional[dict] = None,
                  validation_errors: Optional[list[dict]] = None, tie_rejections: Optional[list[dict]] = None) -> dict:
    call_delay = float(os.environ.get("OPENAI_CALL_DELAY", "0"))
    if call_delay:
        time.sleep(call_delay)

    base_url, api_key, model = _openai_cfg()
    if not api_key:
        raise RuntimeError(
            "no API key: set OPENAI_API_KEY (or ILMU_API_KEY) in .env or the environment. "
            "Or run with backend='heuristic'."
        )
    user_prompt = _build_prompt(inventory, catalogue, case, validation_errors, tie_rejections)
    if capture is not None:
        capture["llm_in"] = {"system": _SYSTEM, "user": user_prompt}

    payload = {
        "model": model,
        "messages": [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": user_prompt}],
        "response_format": {"type": "json_object"},
        "temperature": 0,
    }
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    timeout = float(os.environ.get("OPENAI_TIMEOUT", "300"))
    retries = int(os.environ.get("OPENAI_RETRIES", "6"))
    base = float(os.environ.get("OPENAI_BACKOFF_BASE", "2"))
    backoff_cap = float(os.environ.get("OPENAI_BACKOFF_CAP", "60"))
    last_err = None
    for attempt in range(retries + 1):
        retry_after = None
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode())
            text = body["choices"][0]["message"]["content"]
            if capture is not None:
                capture["llm_out"] = text
            return _parse_output(text)
        except (TimeoutError, socket.timeout, urllib.error.URLError) as e:
            last_err = e
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504):
                last_err = e
                ra = e.headers.get("Retry-After") if e.headers else None
                if ra and str(ra).strip().isdigit():
                    retry_after = float(ra)
            else:
                raise
        if attempt == retries:
            break
        delay = retry_after if retry_after is not None else min(base ** (attempt + 1), backoff_cap)
        time.sleep(delay)
    raise RuntimeError(f"openai backend failed after {retries + 1} attempt(s) (timeout={timeout}s): {last_err}")


# ---------------------------------------------------------------------------
# Heuristic backend — mechanical prefix matching against the catalogue
# ---------------------------------------------------------------------------

def _heuristic_plan(inventory: list[dict], catalogue: Catalogue, *, capture: Optional[dict] = None) -> dict:
    if capture is not None:
        capture["llm_in"] = {"inventory": inventory, "catalogue_version": catalogue.catalogue_version}

    tie_instances: list[dict] = []
    used_keys: set[tuple] = set()
    tie_n = 0

    for tie_type in catalogue.tie_types:
        if tie_type.tie_type == "aggregation":
            for entry in inventory:
                if "day" in entry["dim_coverage"]["grains"] and "month" in entry["dim_coverage"]["grains"]:
                    tie_n += 1
                    key_lhs = (entry["source_file_name"], entry["measure"])
                    tie_instances.append(_instance(
                        f"T-AGG-{tie_n:03d}", "aggregation",
                        lhs={"source_file_name": entry["source_file_name"], "measures": [entry["measure"]],
                             "agg": "sum_over_period"},
                        rhs={"source_file_name": entry["source_file_name"], "measures": [entry["measure"]],
                             "agg": None},
                        align_on=["period", "outlet"] if entry["outlets"] else ["period"],
                        tolerance=tie_type.default_tolerance,
                        rationale=f"{entry['measure']} day instances should sum to its own month instance",
                    ))
                    used_keys.add(key_lhs)
            continue

        lhs_candidates = _match_prefixes(inventory, tie_type.lhs_measure_prefixes)
        if tie_type.rhs_measures is not None:
            rhs_group = [e for e in inventory if e["measure"] in tie_type.rhs_measures]
            if not rhs_group:
                continue
            rhs_by_source: dict[str, list[dict]] = {}
            for e in rhs_group:
                rhs_by_source.setdefault(e["source_file_name"], []).append(e)
            for lhs_source, lhs_entries in _group_by_source(lhs_candidates).items():
                for rhs_source, rhs_entries in rhs_by_source.items():
                    if rhs_source == lhs_source:
                        continue
                    tie_n += 1
                    align_on = _feasible_align_on(tie_type.default_align_on, lhs_entries + rhs_entries)
                    tie_instances.append(_instance(
                        f"T-{tie_type.tie_type[:3].upper()}-{tie_n:03d}", tie_type.tie_type,
                        lhs={"source_file_name": lhs_source, "measures": [e["measure"] for e in lhs_entries],
                             "agg": tie_type.lhs_agg},
                        rhs={"source_file_name": rhs_source, "measures": [e["measure"] for e in rhs_entries],
                             "agg": None},
                        align_on=align_on, tolerance=tie_type.default_tolerance,
                        rationale=tie_type.description,
                    ))
                    used_keys.update((lhs_source, e["measure"]) for e in lhs_entries)
                    used_keys.update((rhs_source, e["measure"]) for e in rhs_entries)
            continue

        rhs_candidates = _match_prefixes(inventory, tie_type.rhs_measure_prefixes)
        for lhs_entry in lhs_candidates:
            lhs_prefix = _matched_prefix(lhs_entry["measure"], tie_type.lhs_measure_prefixes)
            lhs_suffix = lhs_entry["measure"][len(lhs_prefix):]
            for rhs_entry in rhs_candidates:
                if rhs_entry["source_file_name"] == lhs_entry["source_file_name"] and tie_type.tie_type != "balance_roll":
                    continue
                rhs_prefix = _matched_prefix(rhs_entry["measure"], tie_type.rhs_measure_prefixes)
                rhs_suffix = rhs_entry["measure"][len(rhs_prefix):]
                if lhs_suffix != rhs_suffix:
                    continue
                tie_n += 1
                align_on = _feasible_align_on(tie_type.default_align_on, [lhs_entry, rhs_entry])
                rhs_side = {"source_file_name": rhs_entry["source_file_name"], "measures": [rhs_entry["measure"]],
                            "agg": None}
                lhs_side = {"source_file_name": lhs_entry["source_file_name"], "measures": [lhs_entry["measure"]],
                            "agg": tie_type.lhs_agg}
                if tie_type.rhs_period_shift_days:
                    # catalogue's "next(rhs)" is executed by shifting lhs's own
                    # period forward to land on rhs's period grid (models.py's
                    # TieSide.period_shift_days docstring).
                    lhs_side["period_shift_days"] = tie_type.rhs_period_shift_days
                tie_instances.append(_instance(
                    f"T-{tie_type.tie_type[:3].upper()}-{tie_n:03d}", tie_type.tie_type,
                    lhs=lhs_side, rhs=rhs_side, align_on=align_on,
                    tolerance=tie_type.default_tolerance, rationale=tie_type.description,
                ))
                used_keys.add((lhs_entry["source_file_name"], lhs_entry["measure"]))
                used_keys.add((rhs_entry["source_file_name"], rhs_entry["measure"]))

    unmatched = [
        {"source_file_name": e["source_file_name"], "measure": e["measure"],
         "reason": "no counterpart measure found in inventory for any catalogue tie_type"}
        for e in inventory if (e["source_file_name"], e["measure"]) not in used_keys
    ]

    result = {"tie_instances": tie_instances, "unmatched_measures": unmatched}
    if capture is not None:
        capture["llm_out"] = json.dumps(result)
    return result


def _instance(tie_id: str, tie_type: str, *, lhs: dict, rhs: dict, align_on: list[str],
              tolerance: str, rationale: str) -> dict:
    lhs.setdefault("agg", None)
    lhs.setdefault("period_shift_days", 0)
    rhs.setdefault("agg", None)
    rhs.setdefault("period_shift_days", 0)
    return {
        "tie_id": tie_id, "tie_type": tie_type, "lhs": lhs, "rhs": rhs,
        "align_on": align_on, "tolerance": {"policy": tolerance}, "rationale": rationale,
    }


def _match_prefixes(inventory: list[dict], prefixes: list[str]) -> list[dict]:
    return [e for e in inventory if any(e["measure"].startswith(p) for p in prefixes)]


def _matched_prefix(measure: str, prefixes: list[str]) -> str:
    return next(p for p in prefixes if measure.startswith(p))


def _group_by_source(entries: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for e in entries:
        out.setdefault(e["source_file_name"], []).append(e)
    return out


def _feasible_align_on(default_align_on: list[str], entries: list[dict]) -> list[str]:
    """Drops 'outlet' from the default alignment when any involved measure
    only ever reports outlet=null (p4-design.md's CBSB null-outlet rule) —
    proposing an infeasible alignment is a planner error static validation
    would reject anyway, so the heuristic backend never emits one."""
    align_on = list(default_align_on)
    if "outlet" in align_on and any(not e["outlets"] for e in entries):
        align_on.remove("outlet")
    return align_on


# ---------------------------------------------------------------------------
# Static validation (p4-spec.md §3 step 3)
# ---------------------------------------------------------------------------

def validate_tie_instances(tie_instances: list[dict], inventory: list[dict], catalogue: Catalogue) -> tuple[list[dict], list[dict]]:
    inventory_keys = {(e["source_file_name"], e["measure"]): e for e in inventory}
    accepted, rejected = [], []

    for ti in tie_instances:
        error = _validate_one(ti, inventory_keys, catalogue)
        if error:
            rejected.append({"tie_id": ti.get("tie_id"), "error": error})
        else:
            accepted.append(ti)
    return accepted, rejected


def _validate_one(ti: dict, inventory_keys: dict, catalogue: Catalogue) -> Optional[str]:
    for side_name in ("lhs", "rhs"):
        side = ti.get(side_name)
        if not side:
            return f"{side_name} missing"
        for measure in side.get("measures", []):
            key = (side["source_file_name"], measure)
            if key not in inventory_keys:
                return f"{side_name} measure {measure!r} @ {side['source_file_name']!r} not in inventory"

    align_on = ti.get("align_on", [])
    for dim in align_on:
        if dim == "outlet":
            for side_name in ("lhs", "rhs"):
                side = ti[side_name]
                entries = [inventory_keys[(side["source_file_name"], m)] for m in side["measures"]]
                if any(not e["outlets"] for e in entries):
                    return f"align_on includes 'outlet' but {side_name} measure(s) only ever report outlet=null"

    policy_name = ti.get("tolerance", {}).get("policy")
    try:
        catalogue.tolerance(policy_name)
    except Exception:
        return f"unknown tolerance policy {policy_name!r}"

    return None
