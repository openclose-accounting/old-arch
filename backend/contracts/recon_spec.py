"""recon_spec.py — the JSON `recon_data.spec` column <-> the executable
dataclasses in `dispatch.py`.

WHY THIS EXISTS. The coordinates a recon needs in order to run (which columns,
which rows, which date column, which sheet) used to live in
`recon_runtime.TIE_CATALOG`, a module constant holding one case's seven
hand-mapped ties. That made the catalogue simultaneously the plan and the only
executable description of it: nothing could reconcile a recon the catalogue did
not already name, and every case got the same seven. The spec now rides on the
recon row, so a recon created by anything — a planner, an agent, a person — is
executable, and a case's recons are the case's own.

Only DEserialization lives here. Specs are authored as JSON (a case fixture, a
planner's output, a migration) and read back as dataclasses; nothing in the
live path needs to turn a `Tie` back into JSON.

`kind` decides which of the four parameter shapes a spec carries, and they are
genuinely different: `ai_simple`/`ai_composite_paired` carry a two-sided `tie`,
`per_tender` an eight-way column pairing map, `lag` a sum over columns at
different day offsets, `internal_consistency` a list of single-file cell
targets, `cross_recon` a set of member recons. Only the `tie` shape needs
reassembling into objects; the other three are read as dicts by their own
dispatch branch.
"""

from __future__ import annotations

from .dispatch import Anchor, Selector, SideSpec, Tie, Transform

KINDS = ("ai_simple", "ai_composite_paired", "per_tender", "lag",
         "internal_consistency", "cross_recon")

TIE_KINDS = ("ai_simple", "ai_composite_paired")


class SpecError(ValueError):
    """A spec that cannot be executed. Raised with the recon id by the caller
    so the failure names the row, not just the shape."""


def _side_from_spec(d: dict) -> SideSpec:
    combine = d.get("combine")
    return SideSpec(
        Anchor("h", d["sheet"], file_name=d["file"]),
        Selector(list(d["columns"]),
                 row_start=d["rows"]["start"], row_end=d["rows"]["end"],
                 date_column=d.get("date_column", "")),
        Transform(combine=list(combine)) if combine else Transform(),
    )


def tie_from_spec(d: dict) -> Tie:
    """The `spec["tie"]` object -> an executable `Tie`.

    `file_sha256` is the literal "h" every construction site in this codebase
    passes: the CellStore is keyed by the file's ROLE (SS/CIH/CCR/SPA), which
    `Anchor.file_name` carries, and the sha is not consulted on this path.
    """
    try:
        tie = Tie(relationship_type=d["relationship_type"],
                  lhs=_side_from_spec(d["lhs"]),
                  rhs=_side_from_spec(d["rhs"]))
    except (KeyError, TypeError) as e:
        raise SpecError(f"malformed tie spec: {e}") from e
    if d.get("align_on"):
        tie.align_on = list(d["align_on"])
    if d.get("grain"):
        tie.grain = d["grain"]
    if d.get("tolerance_policy"):
        tie.tolerance_policy = d["tolerance_policy"]
    tie.composite_day_match_min = d.get("composite_day_match_min")
    return tie


def executable_tie(spec: dict) -> Tie | None:
    """This spec's `Tie`, or None for the kinds that legitimately have none.

    `per_tender`, `lag`, `internal_consistency` and `cross_recon` are not
    two-sided single comparisons and never were — see the module docstring.
    Returning None for them is the answer, not a failure.
    """
    if spec.get("kind") not in TIE_KINDS:
        return None
    if not spec.get("tie"):
        raise SpecError(f"kind {spec.get('kind')!r} requires a `tie` and has none")
    return tie_from_spec(spec["tie"])


def money_columns(specs: dict[str, dict]) -> dict[str, list[str]]:
    """`{role: [columns]}` for every column any two-sided tie references.

    Those columns are money by construction: a tie is what makes two columns
    comparable. This is the one field neither the manifest nor the profiler
    names, so it is derived from the specs rather than authored.
    """
    out: dict[str, set[str]] = {}
    for spec in specs.values():
        tie = spec.get("tie")
        if not tie:
            continue
        for side in (tie["lhs"], tie["rhs"]):
            out.setdefault(side["file"], set()).update(side["columns"])
    return {k: sorted(v) for k, v in out.items()}
