"""db_runner.py — the pipeline with the database on both ends.

`runner.py` runs the stages against a `Workspace` (a directory). This runs the
same stage functions against a `Store`: the workbook is **fetched from
`case_workbooks`**, p1 and p2a2 run in memory, and every artifact is **written
back to its Bucket 7 table**. No `cases/<id>/p1/` directory is involved at any
point, which is what lets a worker on another machine run a case.

Three things here are load-bearing:

1. **Ids are derived, never allocated.** `file-003` produces `fid-003`,
   `sch-003`, `res-003`, `cln-003`. A counter would make a re-run mint new ids
   for the same artifact, and `table2.md`'s 1:1 between a file and its stage
   rows would quietly become 1:N.
2. **p1 gets a real path, because openpyxl needs one.** The bytes come out of
   Postgres into a temp file that is deleted in a `finally`. Nothing else in
   this module touches the filesystem.
3. **The circular FK dictates the write order for p2a2.** `case_metadata`
   points at the p2a2 tables and every p2a2 table points back at
   `case_metadata`, so: rows first, pointers second. `_link_case` is that
   second step and it runs after every stage row is committed.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

from .runner import p1_pair, run_p1, run_p2a2

# p1 phase -> (artifact, id prefix). The four numbered phases `table2.md`
# Bucket 7 keeps; `5_llm_in`/`5_llm_out` are deliberately not stored.
P1_PHASES: dict[str, tuple[str, str]] = {
    "1_fidelity": ("p1_1_fidelity", "fid"),
    "2_schema": ("p1_2_schema", "sch"),
    "3_result": ("p1_3_result", "res"),
    "4_clean": ("p1_4_clean", "cln"),
}

# p2a2 stage -> id prefix. `5_case_all_transactions` is absent on purpose: p1's
# row builder (`rows.py`) is the only writer of `case_all_transactions` now
# (D1, `notes/todo.md` T3) — p2a2 still computes its own version internally
# as part of the stage pipeline, but never stores it.
P2A2_STAGES: dict[str, str] = {
    "0_case": "pc0", "1_records": "pc1", "2_records_dims": "pc2",
    "3_records_values": "pc3v", "3_formula_edges": "pc3e",
    "4_folded_shape": "pc4", "5_folded_shape": "pc5f",
    "5_formula_edges": "pc5e", "5_case_shape": "pc5s",
}

_FILE_ID = re.compile(r"^file-(\d{3})$")


class PipelineIOError(Exception):
    """The database could not supply, or could not accept, a stage's data."""


def _seq_of(file_id: str) -> str:
    m = _FILE_ID.match(file_id)
    if not m:
        raise PipelineIOError(f"{file_id!r} is not a file_ref (expected file-NNN)")
    return m.group(1)


# ------------------------------------------------------------------- input --

def put_workbook(store, path: str | Path, *, case_id: str, file_id: str) -> dict:
    """Load a workbook INTO the database. The counterpart of `fetch_workbook`.

    Bucket 1, so it goes through `ingest_raw`: a workbook is an external source
    and no entity may author it. `content_hash` is computed here rather than
    taken on trust — it is what `file_profiles` later carries.
    """
    path = Path(path)
    if not path.exists():
        raise PipelineIOError(f"no such workbook: {path}")
    blob = path.read_bytes()
    store.ingest_raw("case_workbooks", {
        "file_id": file_id,
        "filename": path.name,
        "content_hash": hashlib.sha256(blob).hexdigest(),
        "byte_size": len(blob),
        "uploaded_at": _now(),
        "content": blob,
    }, case_id=case_id)
    return {"case_id": case_id, "file_id": file_id, "filename": path.name,
            "byte_size": len(blob)}


def fetch_workbook(store, *, case_id: str, file_id: str) -> tuple[str, bytes]:
    """`(filename, bytes)` straight out of `case_workbooks`."""
    from store.port import NotFound  # noqa: PLC0415 — avoids a package import cycle

    try:
        row = store.read("case_workbooks", case_id=case_id, id=file_id)
    except NotFound:
        raise PipelineIOError(
            f"{file_id} is not in case_workbooks for {case_id} — upload it with "
            f"put_workbook() before running p1"
        ) from None
    return row["filename"], bytes(row["content"])


def list_workbooks(store, *, case_id: str) -> list[str]:
    return store.list_ids("case_workbooks", case_id=case_id)


# ---------------------------------------------------------------------- p1 --

def run_p1_for_file(store, *, case_id: str, file_id: str, backend: str = "ai",
                    sheets: list[str] | None = None, echo_log: bool = False,
                    cancel_check: Callable[[], bool] | None = None) -> dict:
    """Fetch one workbook from the database, extract it, write the four phase
    rows back. **Expensive: one LLM call per sheet.**

    `cancel_check` passes straight through to `run_p1` / `sheet_extractor.pipeline.run`.
    On `ExtractionCancelled` this function writes nothing — the exception
    propagates before `_store_p1` is ever reached, so a cancelled file is
    indistinguishable from one extraction was never attempted on, and the
    caller (`routers/files.py`) can offer "extract" again rather than "retry".
    """
    filename, blob = fetch_workbook(store, case_id=case_id, file_id=file_id)

    # openpyxl reads a path, not a buffer. This temp file is the only place
    # the filesystem appears in the database-backed pipeline.
    suffix = Path(filename).suffix or ".xlsx"
    fd, tmp = tempfile.mkstemp(suffix=suffix, prefix="wb_")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        record = run_p1(tmp, backend=backend, sheets=sheets, echo_log=echo_log,
                        cancel_check=cancel_check)
    finally:
        Path(tmp).unlink(missing_ok=True)

    written, phases = _store_p1(store, record, case_id=case_id, file_id=file_id)
    n_rows = _replace_file_rows(store, case_id=case_id, file_id=file_id,
                                fidelity=phases["1_fidelity"], schema=phases["2_schema"])
    return {
        "case_id": case_id, "file_id": file_id, "filename": filename,
        "backend": record["backend"],
        "sheets": [{"sheet": s["sheet"], "status": s.get("status"),
                    "tables": len(s.get("tables") or [])} for s in record["sheets"]],
        "written": written,
        "transactions": n_rows,
    }


def _store_p1(store, record: dict, *, case_id: str, file_id: str) -> tuple[dict[str, str], dict]:
    """The four phase payloads, verbatim, one row each. Returns the written
    ids alongside the phase payloads themselves — `run_p1_for_file` needs
    `1_fidelity`/`2_schema` a second time, to build this file's rows
    (`_replace_file_rows`), and re-reading them back out of the store the
    caller just wrote them to would be a wasted round trip."""
    from sheet_extractor import pipeline as p1  # noqa: PLC0415

    seq = _seq_of(file_id)
    phases = p1.phases(record)
    written: dict[str, str] = {}
    for phase, (artifact, prefix) in P1_PHASES.items():
        rid = f"{prefix}-{seq}"
        store.write(artifact, {
            "id": rid, "file_id": file_id,
            "backend": record["backend"],
            "payload": phases[phase],
        }, case_id=case_id, by_entity="system")
        written[artifact] = rid
    _link_file(store, case_id=case_id, file_id=file_id, ids=written,
              schema_payload=phases["2_schema"])
    return written, phases


def _replace_file_rows(store, *, case_id: str, file_id: str, fidelity: dict,
                       schema: dict) -> int:
    """Rebuild this file's transactions and swap them into `case_all_transactions`
    (D1, `notes/todo.md` T3) — the file boundary p2a2 used to own.

    `case_all_transactions` is a singleton document exploded into rows
    (`layout.py`'s `explode_key`); `Store.write()` on it is replace-the-whole-
    case, so a per-file update has to read the case's rows, drop this file's,
    add the freshly built ones, and write the union back. Not a race-free
    read-modify-write across concurrent files — the callers here run one file
    at a time (`run_case`), which is the scope this needs today.
    """
    from store.port import NotFound  # noqa: PLC0415

    from . import rows as row_builder  # noqa: PLC0415

    new_rows = row_builder.build_rows(case_id, file_id, fidelity, schema)
    try:
        existing = store.read("case_all_transactions", case_id=case_id).get("records") or []
    except NotFound:
        existing = []
    kept = [r for r in existing if r.get("file_id") != file_id]
    store.write("case_all_transactions", {"records": kept + new_rows},
               case_id=case_id, by_entity="system")
    return len(new_rows)


def _sheet_names(schema_payload: dict) -> list[str]:
    """The workbook's sheet names, straight off p1's own read of the file —
    no tie catalogue involved, unlike `money_columns` / `columns[].measure`
    (`database.md`: those are catalogue-derived and correctly stay empty
    until a case has one). Listed regardless of per-sheet `status`: a sheet
    that p1 could not map to a table is still a sheet that exists in the
    workbook, and `file_profiles.sheets` says what is THERE, not what parsed.
    """
    seen: list[str] = []
    for s in schema_payload.get("sheets", []) or []:
        name = s.get("sheet")
        if name and name not in seen:
            seen.append(name)
    return seen


def _link_file(store, *, case_id: str, file_id: str, ids: dict[str, str],
               schema_payload: dict | None = None) -> bool:
    """Point `file_profiles` at the four rows, if a profile exists yet, and
    refresh `sheets` from what this run's schema phase actually found.

    p1 runs before anything profiles a workbook, so on a first pass there is
    usually nothing to update — that is why the pointers are nullable. When a
    profile IS present (a re-run), leaving it stale would be worse than either
    extreme, so it is refreshed here.

    `sheets` used to sit untouched at the `[]` the upload endpoint stamps in
    before extraction ever runs (`files.py`'s `upload_files`) — nothing else
    in the write path ever set it, so a file with fully-extracted structure
    in `p1_2_schema` still read as "no sheets found" through the one bucket
    (`file_profiles`) the orch is allowed to query. `money_columns` and
    `columns` are deliberately left alone here: `database.md` specifies both
    as derived from `input/tie_catalogue`, which does not exist until a case
    has recon definitions — inventing values for them from p1 output would be
    a plausible-looking guess in an audit product, which is worse than the
    honest `not null` empty array the schema already allows.
    """
    from store.port import NotFound  # noqa: PLC0415

    try:
        profile = store.read("file_profiles", case_id=case_id, id=file_id)
    except NotFound:
        return False
    update = {
        "p1_1_fidelity_id": ids["p1_1_fidelity"],
        "p1_2_schema_id": ids["p1_2_schema"],
        "p1_3_result_id": ids["p1_3_result"],
        "p1_4_clean_id": ids["p1_4_clean"],
    }
    if schema_payload is not None:
        update["sheets"] = _sheet_names(schema_payload)
    store.write("file_profiles", {**profile, **update},
                case_id=case_id, id=file_id, by_entity="system")
    return True


# -------------------------------------------------------------------- p2a2 --

def run_p2a2_for_case(store, *, case_id: str, case: dict | None = None) -> dict:
    """Read every workbook's p1 output back out of Bucket 7, assemble, and write
    the nine Bucket 7 stage rows.

    **Does not touch `case_all_transactions`** (`notes/todo.md` T3, D1):
    `run_p1_for_file` builds and swaps in each file's rows the moment its p1
    output exists (`_replace_file_rows`), so by the time p2a2 runs the
    transactions are already there. p2a2's own `case_all_transactions` (inside
    `case_prep`, one row per CELL) still gets computed as part of running the
    stage pipeline — nothing here skips that — it is simply never written; the
    stored transactions come from p1's row builder exclusively.

    `case` is the manifest. When omitted it is read from `p2a2_0_case` if a
    previous run stored it — otherwise the caller must supply it, because p2a2
    is manifest-keyed and nothing else in the database carries `files[]` in the
    shape it expects.
    """
    from store.port import NotFound  # noqa: PLC0415

    if case is None:
        try:
            case = store.read("p2a2_0_case", case_id=case_id)["payload"]
        except NotFound:
            raise PipelineIOError(
                f"no manifest for {case_id}: pass case=..., or run p2a2 once with it "
                f"so p2a2_0_case holds it"
            ) from None

    p1_outputs = _load_p1_outputs(store, case_id=case_id, case=case)
    case_prep, stages = run_p2a2(case, p1_outputs)
    written = _store_p2a2(store, case_prep, stages, case=case, case_id=case_id)
    return {
        "case_id": case_id,
        "files": sorted(p1_outputs),
        "formula_edges": len(case_prep.formula_edges.get("edges", [])),
        "written": written,
    }


# ------------------------------------------------------------------ measures --

def run_measures_for_case(store, *, case_id: str, complete_fn=None,
                          batch_size: int = 40) -> dict:
    """Assign `measure` to every label pattern p2a2 folded (`pipeline/measures.py`).
    **Persists nothing yet** — see that module's note on why the write onto
    `file_profiles.columns` isn't built.

    REAL LLM SPEND, and the only stage besides p1 that has any: one call per
    `batch_size` patterns, over labels alone.

    Separated from `run_p2a2_for_case` rather than folded into it because p2a2
    is deterministic and this is not: re-running p2a2 must keep producing the
    same rows, and a stage that calls a model cannot promise that.
    """
    from pipeline.measures import assign_measures  # noqa: PLC0415 — needs no API key to import

    report = assign_measures(store, case_id=case_id, complete_fn=complete_fn,
                             batch_size=batch_size)
    return {"case_id": case_id, **report}


# ---------------------------------------------------------------------- p3 --

def run_p3_for_case(store, *, case_id: str) -> dict:
    """Seed `recon_data` from this case's spec pack, once its four required
    workbooks (SS/SPA/CIH/CCR — see `recon_runtime.match_file_roles`) are all
    present and each maps to exactly one role.

    This is what an orch turn's `assign_task` needs to exist before it can
    dispatch anything to agent-recon: without it, `recon_data` stays empty
    for any case built through the live upload path (the only thing that
    ever wrote it before was `store.project`'s one-off legacy migration).

    The pack is per-case input (`pipeline.recon_specs`), not a compiled-in
    catalogue. A case with no pack seeds nothing and reports `no_specs` —
    the honest shape of "nothing has planned this case yet". The old
    `TIE_CATALOG` had no way to express that state: every case looked planned,
    because every case got the same seven ties.

    Each seeded row carries its own `spec`, so the recon is executable from the
    row rather than from a lookup keyed by its id.

    Best-effort and additive only. `internal_consistency`, `lag` and
    `per_tender` all carry no `tie` — a targets check has no counterpart side,
    a lag rule sums several columns at different day offsets, and a per-tender
    check is eight independent day-level comparisons rather than one combined
    sum — none of which a `Selector` + `Transform` can express as a single
    two-sided comparison. All three DO dispatch, so their sides come from
    `_target_sides` / `_lag_sides` / `_per_tender_sides`. A role that cannot be
    matched unambiguously is a no-op, not a raise: it means this case simply is
    not ready yet, which is a normal, expected state while files are still
    being uploaded.

    `cross_recon` specs seed in a SECOND pass, once their member recons are
    written — a cross-recon compares recon-004/005/006's OUTCOMES, so its sides
    (`_xtie_sides`) can only reference recon_ids that already exist. A member
    being unseeded is the same "not ready yet" as a missing role, not an error.
    """
    import sys as _sys

    _REPO = Path(__file__).resolve().parents[2]
    _sys.path.insert(0, str(_REPO / "backend" / "harness" / "agents"))
    from pipeline.recon_specs import load_specs  # noqa: PLC0415
    from recon_runtime import match_file_roles  # noqa: PLC0415
    from store.project import (  # noqa: PLC0415
        _lag_sides, _per_tender_sides, _recon_id, _sides, _target_sides, _xtie_sides,
    )

    specs = load_specs(case_id)
    if not specs:
        return {"case_id": case_id, "status": "no_specs", "written": []}

    filenames = {
        file_id: fetch_workbook(store, case_id=case_id, file_id=file_id)[0]
        for file_id in list_workbooks(store, case_id=case_id)
    }
    mnemonics = match_file_roles(filenames)
    if not {"SS", "SPA", "CIH", "CCR"}.issubset(mnemonics):
        return {"case_id": case_id, "status": "waiting_on_files",
                "matched_roles": sorted(mnemonics)}

    existing = set(store.list_ids("recon_data_definition", case_id=case_id))
    written = []
    cross = {k: v for k, v in specs.items() if v.get("kind") == "cross_recon"}
    for legacy, cat in specs.items():
        if legacy in cross:
            continue  # second pass — its members have to be rows first
        side_a, side_b = _sides(cat, mnemonics)
        if side_a is None:
            # No two-sided `tie`, which is not the same as no dispatch path.
            # `internal_consistency` describes itself with `targets` and `lag`
            # with `lag`; both dispatch, so both get their sides derived rather
            # than being skipped.
            side_a, side_b = _target_sides(cat, mnemonics)
        if side_a is None:
            side_a, side_b = _lag_sides(cat, mnemonics)
        if side_a is None:
            side_a, side_b = _per_tender_sides(cat, mnemonics)
        if side_a is None:
            continue  # no live dispatch path for this kind — see docstring
        recon_id = _recon_id(legacy)
        if recon_id in existing:
            continue
        store.write("recon_data_definition", {
            "id": recon_id,
            "recon_type": "primary-recon",
            "about": cat.get("family"),
            "side_a": side_a,
            "side_b": side_b,
            "spec": cat,
        }, case_id=case_id, by_entity="system", id=recon_id)
        written.append(recon_id)

    # Cross-recons compare OTHER RECONS' outcomes, not cells, so they seed in
    # a second pass once their members exist — a member's own recon_id has to
    # be a real row before `_xtie_sides` can reference it. `existing | written`
    # covers both a resumed seeding run and a same-call seeding run.
    seeded_ids = existing | set(written)
    for legacy, cat in cross.items():
        recon_id = _recon_id(legacy)
        if recon_id in seeded_ids:
            continue
        member_ids = [_recon_id(m) for m in cat.get("members", [])]
        if not all(mid in seeded_ids for mid in member_ids):
            continue  # a member isn't seeded yet — same "not ready" as waiting_on_files
        side_a, side_b = _xtie_sides(cat)
        if side_a is None:
            continue
        store.write("recon_data_definition", {
            "id": recon_id, "recon_type": "cross-recon", "about": cat.get("family"),
            "side_a": side_a, "side_b": side_b, "spec": cat,
        }, case_id=case_id, by_entity="system", id=recon_id)
        written.append(recon_id)

    return {"case_id": case_id, "status": "seeded" if written else "already_seeded",
            "written": written}


def _load_p1_outputs(store, *, case_id: str, case: dict) -> dict[str, tuple[dict, dict]]:
    """`{filename: (4_clean, 3_result)}` — p2a2's input contract, from the
    database instead of `cases/<id>/p1/r_<stem>/`.

    Keyed by FILENAME because that is what p2a2 joins on (`rec.source_file_name`),
    while Bucket 7 is keyed by `file_id`; `case_workbooks` is what maps between
    them.
    """
    from store.port import NotFound  # noqa: PLC0415

    by_name = {store.read("case_workbooks", case_id=case_id, id=fid)["filename"]: fid
               for fid in store.list_ids("case_workbooks", case_id=case_id)}
    out: dict[str, tuple[dict, dict]] = {}
    missing: list[str] = []
    for entry in case["files"]:
        name = entry["file"]
        fid = by_name.get(name)
        if fid is None:
            missing.append(f"{name} (no workbook in case_workbooks)")
            continue
        seq = _seq_of(fid)
        try:
            clean = store.read("p1_4_clean", case_id=case_id, id=f"cln-{seq}")["payload"]
            result = store.read("p1_3_result", case_id=case_id, id=f"res-{seq}")["payload"]
        except NotFound:
            missing.append(f"{name} (no p1 output — run p1 first)")
            continue
        out[name] = (clean, result)
    if missing:
        raise PipelineIOError(
            "p2a2 needs p1 output for every file in the manifest; missing: "
            + "; ".join(missing)
        )
    return out


def _store_p2a2(store, case_prep, stages: dict, *, case: dict, case_id: str) -> dict[str, str]:
    """The nine Bucket 7 stage payloads, then the pointer update.

    **No `case_all_transactions` here** (`notes/todo.md` T3, D1) — see
    `run_p2a2_for_case`'s docstring. `case_prep.case_all_transactions` (one
    row per CELL, the old shape) is computed by `run_p2a2` as a side effect of
    the stage pipeline and simply never written; p1's row builder is the only
    writer of the transactions now.

    Order matters and is not cosmetic: `case_metadata` points at these tables
    and they point back at it, so the rows must exist before the pointers can
    name them. See `table2.md` Bucket 7's circular-reference note.
    """
    payloads = {
        "0_case": stages["0_case"],
        "1_records": stages["1_records"],
        "2_records_dims": stages["2_records_dims"],
        "3_records_values": stages["3_records_values"],
        "3_formula_edges": stages["3_formula_edges"],
        "4_folded_shape": stages["4_folded_shape"],
        "5_folded_shape": case_prep.folded_shape,
        "5_formula_edges": case_prep.formula_edges,
        "5_case_shape": case_prep.case_shape,
    }
    written: dict[str, str] = {}
    for stage, prefix in P2A2_STAGES.items():
        rid = f"{prefix}-001"   # one row per case, so the sequence is always 1
        store.write(f"p2a2_{stage}", {"id": rid, "payload": payloads[stage]},
                    case_id=case_id, by_entity="system")
        written[f"p2a2_{stage}"] = rid

    _link_case(store, case_id=case_id, ids=written)
    return written


def _link_case(store, *, case_id: str, ids: dict[str, str]) -> None:
    """Step 3 of the circular-FK write order: point `case_metadata` at the rows."""
    profile = store.read("case_metadata", case_id=case_id)
    store.write("case_metadata", {**profile, **{
        f"p2a2_{stage}_id": ids[f"p2a2_{stage}"] for stage in P2A2_STAGES
    }}, case_id=case_id, by_entity="system")


# ------------------------------------------------------------- the whole run --

def run_case(store, *, case_id: str, case: dict, backend: str = "ai",
             echo_log: bool = False, measures: bool = True) -> dict:
    """Every workbook through p1, then p2a2, then measure assignment —
    database in, database out.

    `measures=False` stops before the one non-deterministic stage, for a caller
    that wants the derived rows without the model call that labels them. It
    defaults ON because a case whose `measure` column is null everywhere is the
    state that blocks `transaction_group` and leaves the planner nothing
    symbolic to work with — the whole reason the stage exists.
    """
    by_name = {store.read("case_workbooks", case_id=case_id, id=fid)["filename"]: fid
               for fid in list_workbooks(store, case_id=case_id)}
    p1_results = []
    for entry in case["files"]:
        fid = by_name.get(entry["file"])
        if fid is None:
            raise PipelineIOError(
                f"{entry['file']!r} is in the manifest but not in case_workbooks — "
                f"upload it with put_workbook() first"
            )
        p1_results.append(run_p1_for_file(store, case_id=case_id, file_id=fid,
                                          backend=backend, echo_log=echo_log))
    out = {"p1": p1_results,
           "p2a2": run_p2a2_for_case(store, case_id=case_id, case=case)}
    if measures:
        out["measures"] = run_measures_for_case(store, case_id=case_id)
    return out


def _now() -> Any:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc)
