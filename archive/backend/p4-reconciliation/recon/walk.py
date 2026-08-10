"""§5 — Backward Walk + Discrepancy Detectors (p4-spec.md §5). Isolates each
mismatched/one_sided tie instance to its minimal divergent fact set and runs
the detector battery, producing exceptions.json.

Descent note: §4 (ties.py) resolves every tie side to `node_role == "leaf"`
facts only — by construction, a fact used in a tie instance is never a §2
graph parent (parents are aggregates, excluded from tie resolution). So the
"descend from the mismatched aggregate to the exact leaf transactions" step
p4-spec.md §5 describes is already satisfied by §4's leaf-first execution for
every tie type this build supports: `isolated_to` is the instance's own
lhs_ids/rhs_ids, already the finest grain the source data resolves to. The
`graphs` parameter is still accepted (and consulted defensively) so a future
tie type that compares at aggregate grain doesn't need a signature change.
"""

from __future__ import annotations

from .detectors import run_detectors
from .models import Cluster, Exception_

_CANDIDATE_CAP = 40


def walk_and_detect(tie_results: dict, graphs: list[dict], facts: list[dict]) -> dict:
    """Only a *confirmed* tie's misses are genuine findings (p4-spec.md §4:
    "High score -> the pairing is real (its few misses are genuine
    findings). Low score -> the pairing was wrong"). A rejected tie's
    mismatches are noise from a bad hypothesis, not exceptions — the tie
    itself already died in §4 (one retry, then dropped); an `insufficient`
    tie has too little overlap to judge at all. Both are excluded here so
    §6/§7 never spend a human's attention on an artifact of a wrong pairing."""
    facts_by_id = {f["transaction_id"]: f for f in facts}
    exceptions: list[Exception_] = []
    counter = 0

    for tie in tie_results["ties"]:
        if tie["status"] != "confirmed":
            continue
        for inst in tie["instances"]:
            if inst["status"] not in ("mismatch", "one_sided"):
                continue
            counter += 1
            exception_id = f"x-{counter:03d}"

            isolated_to = _descend(inst, graphs, facts_by_id)
            candidates = _candidate_pool(isolated_to, facts_by_id)
            hits = run_detectors(inst["diff"], isolated_to["lhs_ids"], isolated_to["rhs_ids"],
                                  facts_by_id, candidates)

            high_conf = [h for h in hits if h.confidence == "high"]
            status = "auto_explained" if len(high_conf) == 1 else "needs_interpretation"

            exceptions.append(Exception_(
                exception_id=exception_id, tie_id=tie["tie_id"], dims=inst["dims"],
                diff=inst["diff"],  # None for one_sided — never coerced to 0.0 (see module docstring)
                isolated_to=isolated_to, detector_hits=hits, status=status,
                cluster_id=None,  # filled below for needs_interpretation only
            ))

    clusters = _cluster(exceptions)

    return {
        "exceptions": [e.as_dict() for e in exceptions],
        "clusters": [c.as_dict() for c in clusters],
    }


def _descend(inst: dict, graphs: list[dict], facts_by_id: dict[str, dict]) -> dict:
    lhs_ids, rhs_ids = list(inst["lhs_ids"]), list(inst["rhs_ids"])
    for ids in (lhs_ids, rhs_ids):
        for i, tid in enumerate(list(ids)):
            fact = facts_by_id.get(tid)
            if fact is None:
                continue
            graph = next((g for g in graphs if g["source_file_name"] == fact["source_file_name"]), None)
            if graph is None:
                continue
            children = next((e["children"] for e in graph["edges"] if e["parent"] == tid), None)
            if children:  # defensive: shouldn't fire given leaf-first tie execution (see module docstring)
                ids[i:i + 1] = children
    return {"lhs_ids": lhs_ids, "rhs_ids": rhs_ids}


def _candidate_pool(isolated_to: dict, facts_by_id: dict[str, dict]) -> list[dict]:
    involved_ids = set(isolated_to["lhs_ids"]) | set(isolated_to["rhs_ids"])
    involved_facts = [facts_by_id[i] for i in involved_ids if i in facts_by_id]
    if not involved_facts:
        return []
    sources = {f["source_file_name"] for f in involved_facts}
    periods = {f["dims"].get("period") for f in involved_facts if f["dims"].get("period")}

    candidates = [
        f for f in facts_by_id.values()
        if f["source_file_name"] in sources
        and f["transaction_id"] not in involved_ids
        and f.get("usable") and f.get("node_role") == "leaf"
        and (not periods or f["dims"].get("period") in periods or f["dims"].get("period") is None)
    ]
    return candidates[:_CANDIDATE_CAP]


def _cluster(exceptions: list[Exception_]) -> list[Cluster]:
    groups: dict[tuple, list[str]] = {}
    for e in exceptions:
        if e.status != "needs_interpretation":
            continue
        signature = (e.tie_id, tuple(sorted(h.detector for h in e.detector_hits)))
        groups.setdefault(signature, []).append(e.exception_id)

    clusters = []
    for i, ((tie_id, sig), exception_ids) in enumerate(groups.items(), start=1):
        cluster_id = f"c-{tie_id}-{i}"
        for e in exceptions:
            if e.exception_id in exception_ids:
                e.cluster_id = cluster_id
        sig_desc = ", ".join(sig) if sig else "no detector hit"
        clusters.append(Cluster(cluster_id=cluster_id, exception_ids=exception_ids,
                                 shared_signature=f"tie {tie_id}: {sig_desc}"))
    return clusters
