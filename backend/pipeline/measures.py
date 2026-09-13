"""measures.py — assigning `measure`, and the inventory that stands on it.

The two halves of `notes/glue-recon/notes.md` §6's first two steps, and the
reason the third one (replace `run_p3_for_case` with a real planner) is
impossible without them:

    G1:  {"source_file_name": "…", "measures": ["clearing.card.visa"]}   symbolic
    G3:  Selector(["AL", "Z"], row_start=9, row_end=36)                  coordinates

G1's planner proposed ties over MEASURES and its executor resolved a side by
filtering facts on `measure`. On this side of the rewrite `measure` is declared
(`case_prep/models.py`), emitted (`emit.py`), and **never assigned** — null on
all 4993 rows of the real case — so there is nothing symbolic to plan over and
hand-written coordinates (now `recon_data.spec`) are the only executable spec
there is.
This module is what fills that column.

**Step 1 — `assign_measures`.** The Sub-C equivalent: one narrow, schema-
constrained model call per batch of patterns, over LABELS ONLY. What it sees is
a `template` (`{period}.ALIPAY`), two sample labels, and the dims a pattern
covers — never a value, never a cell address. That is not a courtesy to the
quarantine, it is what makes the call cheap and checkable: 4993 transactions
fold into a few hundred patterns, so the case is labelled by a handful of calls
rather than per row, and every answer is checkable against the registry.

Code validates; the model only proposes. An assignment naming a measure the
case's own registry snapshot does not carry is REJECTED, not stored — the whole
value of a canonical vocabulary is that membership is decidable. Rejections go
back once, itemised, exactly as G1's planner re-prompted on its static
validator's output; what is still invalid after that is dropped and reported.

**Step 2 — `build_measure_inventory`.** Ported near-verbatim from the G1
planner it has to feed. One deviation, forced by the data: G1 filtered on
`node_role == "leaf"`, derived from the formula graph, and on this case
`p2a2_5_formula_edges` is EMPTY (`edges: []`) — these workbooks arrive as
values, not formulas, so there is no graph to walk. The roll-ups are visible in
the labels instead (`Subtotal.ALIPAY`, `Grand Total.ALIPAY`), which is exactly
what `flag_type` is for and why step 1 asks for it. Summing a column and its
own subtotal into one measure would double the side.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
_AGENTS = _BACKEND / "harness" / "agents"
if str(_AGENTS) not in sys.path:
    sys.path.insert(0, str(_AGENTS))

from contracts import config  # noqa: E402
from store.port import NotFound  # noqa: E402

ACTOR = "measure_assigner"

# A pattern that rolls other patterns up is not a fact about the books, it is
# an arithmetic restatement of several. It keeps its `measure` — that is what
# makes it recognisable — but the inventory excludes it, because a side built
# from a column AND its own subtotal is double the truth.
ROLLUP_FLAGS = frozenset({"subtotal", "grand_total", "derived"})

# The rest of the vocabulary. `non_reconciling` is the count-kind escape
# (`stats.trans_count` has no debit/credit side and ties to nothing);
# `ambiguous` is the model saying so out loud, which is worth more than a
# confident wrong measure.
FLAG_TYPES = frozenset(ROLLUP_FLAGS | {"non_reconciling", "ambiguous"})

# G1's own exclusion, kept: a count never participates in a tie.
NON_RECONCILING_PREFIXES = ("stats.",)

# Labels only. This whitelist IS the quarantine for this call — a field added
# to `Pattern` later does not silently start travelling to a model.
_PATTERN_FIELDS = ("pattern_id", "source_file_name", "source_tab", "template",
                   "leaf_count", "dims_coverage", "samples")

_SYSTEM = """You label spreadsheet columns for an accounting reconciliation system.

You are given a batch of label PATTERNS from a client's workbooks — each one a template like "{period}.ALIPAY" that repeats across days, with two sample labels and the dimensions it covers. You never see values, cells or formulas, and you do not need them: this is a vocabulary task.

For every pattern in the batch, assign the ONE registry measure it reports, using only the measure paths given to you. Rules:

- Use a measure path EXACTLY as it appears in the registry. A path that is not in the registry is rejected by code, not interpreted.
- If no registry measure fits, return measure: null AND a flag_type of "ambiguous" or "non_reconciling", with a one-sentence flag_description saying why. Silence about a pattern is not allowed — every pattern_id you are given must appear in your answer exactly once.
- flag_type marks what KIND of row a pattern is, and is null for an ordinary per-day column:
  - "subtotal" — a total over some rows of the same measure (e.g. a "Subtotal" or per-section total line)
  - "grand_total" — a whole-file or whole-period total (e.g. "Grand Total")
  - "derived" — computed from other patterns rather than reported directly
  - "non_reconciling" — a real measure that ties to nothing (counts, guest numbers)
  - "ambiguous" — you could not tell; say what is unclear in flag_description
- A subtotal or grand total still gets its measure. The flag is what stops it being summed alongside the rows it totals.
- The same tender is spelled differently across workbooks ("ALIPAY", "Alipay+ - Wallet (EDC)"). Same measure, different label, is the normal case and the whole point of the exercise."""

_TOOL = [{"type": "function", "function": {
    "name": "assign_measures",
    "description": "Return one assignment per pattern in the batch.",
    "parameters": {"type": "object", "properties": {
        "assignments": {"type": "array", "items": {"type": "object", "properties": {
            "pattern_id": {"type": "string"},
            "measure": {"type": ["string", "null"],
                        "description": "a registry path, exactly as given, or null"},
            "flag_type": {"type": ["string", "null"], "enum": [*sorted(FLAG_TYPES), None]},
            "flag_description": {"type": ["string", "null"]},
        }, "required": ["pattern_id", "measure"]}},
    }, "required": ["assignments"]}}}]


# ------------------------------------------------------------------ inputs --

def _pattern_view(pattern: dict) -> dict:
    return {k: pattern.get(k) for k in _PATTERN_FIELDS}


def case_patterns(store, case_id: str) -> list[dict]:
    """`p2a2_5_folded_shape`'s patterns, or [] on a case that has none.

    Empty is a real answer: a case projected from a legacy tree has no Bucket 7
    rows at all, and refusing to run is not more correct than reporting that
    there was nothing to label.
    """
    try:
        shape = store.read("p2a2_5_folded_shape", case_id=case_id)
    except NotFound:
        return []
    if isinstance(shape, list):
        shape = shape[0] if shape else {}
    return ((shape or {}).get("payload") or {}).get("patterns") or []


def registry_measures(store, case_id: str) -> list[dict]:
    """The case's own measure vocabulary.

    `case_metadata` snapshots the registry at creation precisely so a run reads
    against the rules that were in force, so the snapshot wins. Falling back to
    the file named by `registry_version` covers the case whose snapshot did not
    survive projection — the vocabulary is the same either way, and failing to
    label a whole case over a missing copy of a file that is right there would
    be the wrong trade.
    """
    try:
        meta = store.read("case_metadata", case_id=case_id)
    except NotFound:
        meta = {}
    measures = meta.get("measures")
    if measures:
        return list(measures)
    return list(config.load_registry(meta.get("registry_version") or "acct-1.0")["measures"])


# -------------------------------------------------------------- validation --

def validate_assignments(rows, *, batch_ids: set[str], known: set[str]) -> tuple[list, list]:
    """(accepted, rejected). Code decides; the model proposes.

    Three ways to be wrong, and each says exactly which pattern and why, so the
    re-prompt can be itemised rather than "try again":
    an id nobody asked about, a measure outside the registry, a flag outside
    the vocabulary. A pattern the model simply skipped is caught by the caller,
    which knows what it sent.
    """
    accepted, rejected = [], []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            rejected.append({"pattern_id": None, "error": f"not an object: {row!r}"})
            continue
        pid = row.get("pattern_id")
        if pid not in batch_ids:
            rejected.append({"pattern_id": pid, "error": "not a pattern_id in this batch"})
            continue
        measure = row.get("measure") or None
        if measure is not None and measure not in known:
            rejected.append({"pattern_id": pid, "measure": measure,
                             "error": "not a measure path in this case's registry"})
            continue
        flag = row.get("flag_type") or None
        if flag is not None and flag not in FLAG_TYPES:
            rejected.append({"pattern_id": pid, "flag_type": flag,
                             "error": f"flag_type must be one of {sorted(FLAG_TYPES)} or null"})
            continue
        if measure is None and flag is None:
            rejected.append({"pattern_id": pid,
                             "error": "no measure and no flag_type — say why it could not be "
                                      "assigned ('ambiguous' or 'non_reconciling')"})
            continue
        accepted.append({"pattern_id": pid, "measure": measure, "flag_type": flag,
                         "flag_description": row.get("flag_description") or None})
    return accepted, rejected


# ---------------------------------------------------------------- the call --

def _ask(complete_fn, payload: dict, *, case_id: str) -> list:
    messages = [{"role": "system", "content": _SYSTEM},
                {"role": "user", "content": json.dumps(payload, default=str)}]
    turn = complete_fn(messages, _TOOL, case_id=case_id, actor=ACTOR, max_tokens=4096)
    for call in (turn or {}).get("tool_calls") or []:
        if call.get("function", {}).get("name") != "assign_measures":
            continue
        try:
            return json.loads(call["function"].get("arguments") or "{}").get("assignments") or []
        except json.JSONDecodeError:
            return []
    return []


def assign_batch(complete_fn, patterns: list[dict], measures: list[dict], *,
                 case_id: str) -> tuple[list[dict], list[dict]]:
    """One batch: propose, validate, re-prompt ONCE on the specific failures.

    The re-prompt is G1's §3 step 3, and it is one shot for the same reason it
    was there: a validator that keeps arguing with a model is a refinement
    loop, not a gate. What is still invalid after one correction is dropped and
    reported — a pattern with no measure is a gap you can see, where a wrong
    measure is a gap you cannot.
    """
    batch_ids = {p["pattern_id"] for p in patterns}
    known = {m["path"] for m in measures}
    payload = {
        "measures": measures,
        "patterns": [_pattern_view(p) for p in patterns],
    }

    accepted, rejected = validate_assignments(
        _ask(complete_fn, payload, case_id=case_id), batch_ids=batch_ids, known=known)
    missing = sorted(batch_ids - {a["pattern_id"] for a in accepted})
    if not rejected and not missing:
        return accepted, []

    retry_payload = dict(payload)
    retry_payload["previous_attempt_errors"] = rejected
    retry_payload["patterns_you_did_not_answer"] = missing
    retry_payload["instruction"] = (
        "Your previous answer had the errors in previous_attempt_errors, and skipped "
        "the patterns in patterns_you_did_not_answer. Return assignments for THOSE "
        "pattern_ids only, corrected. Use only measure paths from `measures`."
    )
    retry_ids = {r["pattern_id"] for r in rejected if r.get("pattern_id")} | set(missing)
    # Validated against the WHOLE batch, not just the ids being retried: a model
    # that re-answers everything is behaving reasonably, and scoring its
    # already-correct rows as "not in this batch" would bury the real failures
    # under hundreds of spurious ones. What comes back for an id that is
    # already accepted is simply not needed.
    retry_accepted, retry_rejected = validate_assignments(
        _ask(complete_fn, retry_payload, case_id=case_id),
        batch_ids=batch_ids, known=known)

    done = {a["pattern_id"] for a in accepted}
    accepted += [a for a in retry_accepted if a["pattern_id"] not in done]

    settled = {a["pattern_id"] for a in accepted}
    still_rejected = [r for r in retry_rejected if r.get("pattern_id") not in settled]
    # One entry per pattern: an id that came back wrong AND is still unanswered
    # is one gap, not two.
    named = {r.get("pattern_id") for r in still_rejected}
    still_rejected += [{"pattern_id": pid, "error": "unanswered after one re-prompt"}
                       for pid in sorted(retry_ids - settled - named)]
    return accepted, still_rejected


# ---------------------------------------------------------------- applying --
#
# There used to be an `apply_assignments()` here that stamped `measure` /
# `flag_type` / `flag_description` onto `case_all_transactions`, matched by
# `pattern_id`. `notes/todo.md` T3 (D1) retired that shape: a transaction is
# now one SOURCE ROW (`transaction_id, file_id, sheet, source_row, columns`,
# `rows.py`) with no `pattern_id`, `measure` or `flag_type` field to write —
# stamping it is simply gone, not disabled.
#
# T3 says the replacement is "measures stay on `file_profiles.columns`"
# (`file_profiles_j_columns`: `{column, column_header, measure}`, one entry
# per spreadsheet column of a file). That is NOT implemented here: a folded
# `Pattern` (`_PATTERN_FIELDS` above) carries `source_file_name` / `source_tab`
# but no column letter or address at all — patterns are dimension-shaped, by
# design, not column-shaped — so there is no column to write the measure
# against without inventing one. Building that mapping is a real design
# question (what does a pattern spanning several columns, or a period-block
# table with no column axis, resolve to?), not a mechanical port, so
# `assign_measures` below now only labels and validates; it persists nothing.
# Flagged to the user rather than guessed.


def assign_measures(store, *, case_id: str, complete_fn=None, batch_size: int = 40) -> dict:
    """Label every pattern on the case against the registry. **Persists
    nothing** — see the module note above `apply_assignments` used to sit
    under. Still real model spend (one call per `batch_size` patterns): this
    is the assignment step on its own, decoupled from a write path that no
    longer exists.

    `complete_fn` is the seam onto the model — `llm_client.complete_with_tools`
    by default, injected in tests so the boundary is real and exercised rather
    than mocked around. Imported lazily for the same reason `orch/run.py`
    defers its store import: reading this module must not require an API key.
    """
    if complete_fn is None:
        import llm_client  # noqa: PLC0415 — see docstring

        complete_fn = llm_client.complete_with_tools

    patterns = case_patterns(store, case_id)
    measures = registry_measures(store, case_id)
    accepted: list[dict] = []
    rejected: list[dict] = []
    for i in range(0, len(patterns), batch_size):
        ok, bad = assign_batch(complete_fn, patterns[i:i + batch_size], measures, case_id=case_id)
        accepted += ok
        rejected += bad

    assigned = [a for a in accepted if a["measure"]]
    return {
        "patterns": len(patterns),
        "assigned": len(assigned),
        "unassigned": len(accepted) - len(assigned),
        "rejected": rejected,
        "flagged": sorted({a["flag_type"] for a in accepted if a["flag_type"]}),
        "assignments": accepted,
    }


# --------------------------------------------------------------- inventory --

def build_measure_inventory(records: list[dict]) -> list[dict]:
    """Which canonical measures each source file reports, at what grain, over
    what periods and outlets. **No values** — this is the planner's whole view
    of the case, and it is deliberately a shape, not data.

    Ported from `demo-bfor-orch:backend/p4-reconciliation/recon/planner.py:84`,
    field for field, so a plan produced against it means the same thing it
    meant there. `node_role != "leaf"` becomes `flag_type in ROLLUP_FLAGS` —
    see the module docstring for why the graph cannot supply it here.
    """
    groups: dict[tuple, dict] = {}
    for rec in records:
        measure = rec.get("measure")
        if not measure or measure.startswith(NON_RECONCILING_PREFIXES):
            continue
        if rec.get("flag_type") in ROLLUP_FLAGS:
            continue
        key = (rec.get("source_file_name"), measure)
        g = groups.setdefault(key, {
            "source_file_name": rec.get("source_file_name"), "measure": measure,
            "periods": set(), "grains": set(), "outlets": set(), "count": 0,
        })
        dims = rec.get("dims") or {}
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


def case_measure_inventory(store, case_id: str) -> list[dict]:
    """The inventory for one case, straight off the transactions."""
    try:
        doc = store.read("case_all_transactions", case_id=case_id)
    except NotFound:
        return []
    return build_measure_inventory(doc.get("records") or [])
