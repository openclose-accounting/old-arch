"""project.py — pipeline stage files -> canonical B1/B2/B3 artifacts.

`P-01` / `P-02` from `notes/dashboard.md`. One-shot, deterministic, no LLM.

**It reshapes; it never invents.** Every field in the output traces to a field
in a stage file or is computed deterministically from one. When a source field
is absent the projection writes `null` and *counts* it in the report — it never
substitutes a plausible value and never drops the row. Silence is the failure
mode here: a projection that quietly drops half the residuals looks identical
to one that worked.

Run:
    python3 backend/store/project.py --case chua-a-2026-02 --root sandbox
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import shutil
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

_HERE = Path(__file__).resolve()
REPO = _HERE.parents[2]
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO / "backend" / "services" / "p3-reconciliation"))
sys.path.insert(0, str(REPO / "backend" / "harness" / "agents"))

from contracts import config  # noqa: E402
from store.json_store import JsonStore  # noqa: E402
from store.layout import spec_for  # noqa: E402
from store.port import Store, StoreError  # noqa: E402
from store.recon_report import build_recon_report  # noqa: E402

SYSTEM = "system"

# Which legacy `produced_by` maps to which Entity value. `suba_tie` is the
# deterministic branch of the same sub-agent as `suba_tie_ai`, so both land on
# subA-recon; only the cross-tie worker is a different entity.
_ENTITY_OF = {
    "suba_tie_ai": "subA-recon",
    "suba_tie": "subA-recon",
    "suba_crosstie": "subA-crosstie",
    "profiler_scan": "profiler",
}


@dataclass
class ProjectionReport:
    """Counts written per artifact, plus every field it had to write null.

    Printed and written to runs/projection-<ts>.json. This is the artifact that
    makes a silent partial projection visible.
    """
    case_id: str
    counts: Counter = field(default_factory=Counter)
    nulls: Counter = field(default_factory=Counter)
    inferences: list[str] = field(default_factory=list)
    skips: list[str] = field(default_factory=list)
    anchor: str = ""   # deterministic created_at — see _anchor_ts

    def stamp(self, record: dict) -> dict:
        """Give a record a deterministic created_at when its source has none."""
        if not record.get("created_at"):
            record["created_at"] = self.anchor
        return record

    def wrote(self, artifact: str, n: int = 1) -> None:
        self.counts[artifact] += n

    def null(self, what: str) -> None:
        self.nulls[what] += 1

    def inferred(self, what: str) -> None:
        self.inferences.append(what)

    def skipped(self, what: str, why: str) -> None:
        """A projection this store cannot hold. Recorded, never silent — the
        whole point of this module is that a step which quietly did nothing
        must not look identical to one that worked."""
        self.skips.append(f"{what} — {why}")

    def as_dict(self) -> dict:
        return {
            "case_id": self.case_id,
            "counts": dict(sorted(self.counts.items())),
            "nulls": dict(sorted(self.nulls.items())),
            "inferences": self.inferences,
            "skips": self.skips,
        }

    def render(self) -> str:
        lines = [f"projection report — {self.case_id}", "  written:"]
        for k, v in sorted(self.counts.items()):
            lines.append(f"    {k:<40} {v}")
        if self.nulls:
            lines.append("  null (field absent at source, written as null):")
            for k, v in sorted(self.nulls.items()):
                lines.append(f"    {k:<40} {v}")
        if self.inferences:
            lines.append("  inferred:")
            for i in self.inferences:
                lines.append(f"    {i}")
        if self.skips:
            lines.append("  skipped (this store has no place for it):")
            for s in self.skips:
                lines.append(f"    {s}")
        return "\n".join(lines)


# ------------------------------------------------------------------ helpers --

def _read_json(p: Path):
    return json.loads(p.read_text())


def _read_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _latest_work_session(case_root: Path) -> Path:
    """The latest session holding a COMPLETED run: work/tie/*.json *and* an
    approved plan.

    Both halves of that condition are load-bearing, and the second one is not
    obvious. `session-10` on chua-a-2026-02 has seven tie files and looks
    complete by count — but its plan is unapproved, it never produced
    `xtie-001`, and it carries tie-002 instead. Selecting on work/tie alone
    picks it, and the count check still passes at 7 because the *number* of
    files coincides. An approved plan is what distinguishes a finished run
    from an abandoned one.

    Numeric sort, not lexical — session-10 must not sort before session-9.
    """
    candidates = []
    for d in (case_root / "p3").iterdir():
        if not (d.is_dir() and d.name.startswith("session-") and (d / "work" / "tie").is_dir()):
            continue
        plan_path = d / "plan.json"
        if not plan_path.exists():
            continue
        if not (_read_json(plan_path).get("approved") or {}).get("entries"):
            continue
        candidates.append(d)
    if not candidates:
        raise FileNotFoundError(
            f"no completed p3 session under {case_root} "
            f"(need work/tie/*.json AND plan.json:approved.entries)"
        )
    return max(candidates, key=lambda d: int(d.name.split("-")[1]))


def _recon_id(legacy: str) -> str:
    """tie-004 -> recon-004 (number preserved, so a human can read the legacy
    session alongside the new records); xtie-001 -> recon-x01."""
    if legacy.startswith("xtie-"):
        return f"recon-x{int(legacy.split('-')[1]):02d}"
    if legacy.startswith("tie-"):
        return f"recon-{int(legacy.split('-')[1]):03d}"
    raise ValueError(f"unrecognised legacy recon id {legacy!r}")


# ------------------------------------------------------------------ the run --

def _anchor_ts(work_session: Path, manifest: dict) -> str:
    """The timestamp stamped on records whose source carries none.

    It must not be wall-clock. `test_projection_is_idempotent` asserts
    byte-identical output across runs, and a `datetime.now()` default would
    make every re-run differ in a way that hides the thing the test is actually
    for — ids being assigned from something unstable. The approved plan's
    `approved_at` is a real, stable, case-scoped instant: the moment the run
    this data came from was blessed.
    """
    approved = (_read_json(work_session / "plan.json").get("approved") or {})
    if approved.get("approved_at"):
        return approved["approved_at"]

    # The period is optional on `case_metadata` now, but this fallback needs a stable
    # case-scoped instant and the period end is the only one a manifest offers. Refuse
    # loudly rather than substitute `now()`: that would satisfy the caller and break
    # `test_projection_is_idempotent` on the next run, which is the failure this whole
    # function exists to avoid. Both archive manifests carry a period, so nothing in the
    # repo hits this — a new period-less case would have to bring an approved plan.
    period_end = (manifest.get("period") or {}).get("end")
    if not period_end:
        raise ValueError(
            "cannot anchor timestamps: the work session has no approved plan and the "
            "manifest has no period end. One or the other must supply a stable instant — "
            "a wall-clock default would make the projection non-idempotent."
        )
    return f"{period_end}T00:00:00+00:00"


def run(src_case_root: Path, store: Store, case_id: str) -> ProjectionReport:
    rep = ProjectionReport(case_id=case_id)
    manifest = _read_json(src_case_root / "case.json")
    work_session = _latest_work_session(src_case_root)
    rep.anchor = _anchor_ts(work_session, manifest)

    _project_config(store, manifest, rep)
    _project_raw(store, src_case_root, manifest, case_id, rep)
    file_ids, mnemonics = _project_file_profiles(store, src_case_root, manifest, case_id, rep)
    _project_metadata(store, manifest, case_id, file_ids, rep)
    _project_transactions(store, src_case_root, case_id, rep)
    _project_recons(store, src_case_root, work_session, case_id, mnemonics, rep)
    _project_plan(store, src_case_root, work_session, case_id, rep)
    _project_questions(store, src_case_root, case_id, rep)
    _project_working_notes(store, src_case_root, work_session, case_id, rep)
    _project_append_notes(store, src_case_root, manifest, case_id, file_ids, rep)
    _project_transaction_groups(store, case_id, rep)
    _project_recon_report(store, case_id, rep)
    return rep


def _fs_root(store: Store) -> Path | None:
    """The store's filesystem root, or None if it does not have one.

    Three projections below are file copies, not artifacts: the config
    snapshot, the raw workbooks, and an empty directory. They have no row form
    and `table2.md` gives them no table, so against a Postgres store they are
    skipped and reported rather than faked. Duck-typed on purpose — the Store
    protocol has no `root`, and an `isinstance(JsonStore)` here would make the
    projection care which adapter it holds.
    """
    return getattr(store, "root", None)


def _project_config(store: Store, manifest: dict, rep: ProjectionReport) -> None:
    """Copy the registry into sandbox/config/, snapshotted by version. B2
    already specifies that a case snapshots it at creation; this is what lets a
    run read against the rules that were in force when it ran."""
    config_root = getattr(store, "config_root", None)
    if config_root is None:
        # `routing.md` T-14 is the open question this sits on: whether the
        # registry is ever organization-scoped. Today it is a global input
        # file, so a database-backed store has nowhere to put it and the case
        # reads it from `input/` as before.
        rep.skipped("config/registry",
                    "store has no config_root (T-14: this is still a global file)")
        return
    reg_version = manifest.get("registry_version", "acct-1.0")
    for kind, version, src in (
        ("registry", reg_version, config.REGISTRY_DIR / f"{reg_version}.json"),
    ):
        dest = config_root / kind / version / f"{version}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        rep.wrote(f"config/{kind}")


def _project_raw(store: Store, src: Path, manifest: dict, case_id: str,
                 rep: ProjectionReport) -> None:
    """B1 — the manifest verbatim, and the workbooks copied so the case root is
    self-contained. No entity may write B1; see `ingest_raw`."""
    try:
        store.ingest_raw("case_manifest", manifest, case_id=case_id)
        rep.wrote("case_manifest")
    except StoreError as e:
        # `table2.md` B1 is deliberate here: the manifest is "an ingest input
        # on disk, not a row" — every field it carries is already projected
        # into B2 by `_project_metadata` / `_project_file_profiles` below.
        rep.skipped("case_manifest", str(e).split(" — ")[-1] or "no table")

    # The workbooks themselves are ingested by `_project_file_profiles`, through
    # the port, keyed by `file_id`. This used to be a `shutil.copyfile` into
    # `b1-raw/input/<filename>` that only ran when the store had a filesystem
    # root — so a database-backed projection produced a case whose workbooks
    # were nowhere, and a file-backed one produced copies no `Store` call could
    # find (they were keyed by filename; `case_workbooks` is keyed by file_id).
    # One path now, and both adapters get the same bytes.


def _project_file_profiles(store: Store, src: Path, manifest: dict, case_id: str,
                           rep: ProjectionReport) -> tuple[dict[str, str], dict[str, str]]:
    """p3/case-memory/profiles/*.json -> b2-derived/file_profiles/<file_id>.json.

    The PROFILER's output, not p1's. ⓪'s audit corrects `dashboard.md P-02` on
    this: `sha256` *is* `content_hash`, and the per-sheet `header_row`,
    `data_row_start/end`, `date_axis` and `anomaly_notes` are all here, while
    p1's artifacts carry none of it.

    Returns (file_name -> file_id, mnemonic -> file_id).
    """
    prof_dir = src / "p3" / "case-memory" / "profiles"
    money = _money_columns_by_mnemonic(case_id)
    file_ids: dict[str, str] = {}
    mnemonics: dict[str, str] = {}

    # file-001..004 in MANIFEST order, not directory order — directory order
    # varies by filesystem and would make the projection non-reproducible.
    for i, entry in enumerate(manifest["files"], start=1):
        name = entry["file"]
        file_id = f"file-{i:03d}"
        file_ids[name] = file_id

        pf = prof_dir / f"{name}.json"
        profile = _read_json(pf) if pf.exists() else {}
        sheets = profile.get("sheets", {})
        # A profile's sheets do not agree on what to call their file: the CCR
        # profile labels some sheets "CCR" and others with the full .xlsx name.
        # Map EVERY alias to the file_id, and take the short one as the key —
        # picking whichever came first silently mapped the wrong string and
        # left `side_a.file` holding a mnemonic instead of a file_id.
        aliases = {s.get("file_name") for s in sheets.values() if s.get("file_name")}
        for alias in aliases:
            mnemonics[alias] = file_id
        short = sorted((a for a in aliases if not a.endswith(".xlsx")), key=len)
        mnemonic = short[0] if short else None
        if not mnemonic:
            rep.null("file_profiles.key")

        raw = REPO / "tests" / "fixtures" / "input" / name
        content_hash = profile.get("sha256") or (_sha256(raw) if raw.exists() else None)
        if not content_hash:
            rep.null("file_profiles.content_hash")

        # The WORKBOOK ITSELF into Bucket 1, not just its profile.
        #
        # Without this the projection produced a case that could be read about
        # but not re-derived: `file_profiles` described four workbooks whose
        # bytes existed only in the checkout, so anything needing the real cells
        # — the recon runtime's CellStore, `ensure_file_profiled`'s hash — had to
        # reach back to `tests/fixtures/input/`. That is the last thing keeping
        # case data on disk, and B1 is where the bytes belong.
        #
        # `ingest_raw`, because Bucket 1 takes no entity: a workbook is an
        # external source, not something anything in here authored.
        if raw.exists():
            blob = raw.read_bytes()
            store.ingest_raw("case_workbooks", {
                "file_id": file_id,
                "filename": name,
                "content_hash": content_hash,
                "byte_size": len(blob),
                "uploaded_at": entry.get("uploaded_at"),
                "content": blob,
            }, case_id=case_id)
            rep.wrote("case_workbooks")
        else:
            rep.null("case_workbooks.content")

        record = {
            "file_id": file_id,
            "key": mnemonic,
            "file_name": name,
            "outlet": entry.get("outlet"),
            "content_hash": content_hash,
            "uploaded_at": None,          # no source: intake time was never recorded
            "supersedes": None,
            "superseded_by": None,
            "money_columns": money.get(mnemonic, []),
            "sheets": {
                sname: {
                    "header_row": s.get("header_row"),
                    "data_row_start": s.get("data_row_start"),
                    "data_row_end": s.get("data_row_end"),
                    "date_axis": s.get("date_axis"),
                    "junk_rows": s.get("junk_rows", []),
                    "anomaly_notes": s.get("anomaly_notes", []),
                }
                for sname, s in sheets.items()
            },
            "_legacy_id": mnemonic,
        }
        rep.null("file_profiles.uploaded_at")
        if not record["money_columns"]:
            rep.null("file_profiles.money_columns")
        store.write("file_profiles", rep.stamp(record), case_id=case_id, by_entity="profiler", id=file_id)
        rep.wrote("file_profiles")

    return file_ids, mnemonics


def _money_columns_by_mnemonic(case_id: str) -> dict[str, list[str]]:
    """`money_columns` is the one field neither source names. Derive it from
    the case's recon specs — the columns they reference are money by
    construction, since a tie is what makes two columns comparable.

    A case with no spec pack yields `{}`, and every profile is written with no
    money columns. That is right: nothing has said which columns are money
    yet.
    """
    from contracts.recon_spec import money_columns  # noqa: PLC0415
    from pipeline.recon_specs import load_specs  # noqa: PLC0415

    return money_columns(load_specs(case_id))


def _project_metadata(store: Store, manifest: dict, case_id: str,
                      file_ids: dict, rep: ProjectionReport) -> None:
    """case.json -> case_metadata + client_metadata (P-04), with the config
    snapshot folded into case_metadata (P-03's routing decision)."""
    reg_version = manifest.get("registry_version", "acct-1.0")
    registry = config.load_registry(reg_version)

    # ONE write, not two. `client_metadata` is a DEPRECATED_ALIAS of
    # `case_metadata` (`layout.py`: the identity table was merged, then
    # un-merged back onto the case row), so the second write below used to land
    # on this same document — and on a JsonStore, which stores a singleton as a
    # whole document, it REPLACED it. Every field on this dict survived exactly
    # until the client fields were written a few lines later: `period`,
    # `measures`, all of it, gone on the disk adapter and present
    # on Postgres, where an upsert only touches the columns it names. Merged
    # here so both adapters end up with the one row the schema describes.
    client = {
        "client_id": manifest.get("client_id"),
        "entity_type": manifest.get("entity_type"),
        "country": manifest.get("country"),
        "client_notes": manifest.get("client_notes", []),
    }
    store.write("case_metadata", rep.stamp({
        "case_id": case_id,
        **client,
        # `case_metadata.name` is `not null`. Legacy disk manifests predate the column
        # and have no name — for them the id WAS the label, so falling back to `case_id`
        # restates a fact rather than inventing one. A manifest that carries a name wins.
        "name": manifest.get("name") or case_id,
        "mode": manifest.get("mode"),
        # P-03: period is load-bearing — every recon is period-scoped — so it
        # extends the spec's shape rather than being dropped for lack of a home.
        "period": manifest.get("period"),
        "registry_version": registry.get("registry_version"),
        "measures": registry.get("measures"),
        "files": [{"file_id": fid, "file_name": n} for n, fid in file_ids.items()],
    }), case_id=case_id, by_entity=SYSTEM)
    rep.wrote("case_metadata")

    # P-04: the client fields — entity_type, country, client_notes — are facts
    # about the entity and are folded into the write above, on the row the
    # alias points at. Still reported under their own name, because
    # `get_client_metadata` is still how they are read.
    rep.wrote("client_metadata")


def _project_transactions(store: Store, src: Path, case_id: str,
                          rep: ProjectionReport) -> None:
    doc = _read_json(src / "p2a2" / "5_case_all_transactions.json")
    rows = doc["records"]
    for r in rows:
        if r.get("measure") is None:
            rep.null("case_all_transactions.measure")
        if r.get("number_format") is None:
            rep.null("case_all_transactions.number_format")
    store.write("case_all_transactions", rep.stamp({"case_id": case_id, "records": rows}),
                case_id=case_id, by_entity=SYSTEM)
    rep.wrote("case_all_transactions", len(rows))


def _project_recons(store: Store, src: Path, work_session: Path, case_id: str,
                    mnemonics: dict[str, str], rep: ProjectionReport) -> None:
    """The case's recon specs + work/tie/*.json -> recon_data/<id>/{definition,results}.

    The split is `database.md`'s own distinction made physical: definition
    immutable, results an append-only time series.

    A legacy session on a case with no spec pack still migrates: the ROUNDS are
    the history and they are all in `work/tie/*.json`. What such a row loses is
    its sides and its `spec` — it is a record of a recon that ran, not one that
    can be re-run — and `rep.null` counts exactly that.
    """
    from pipeline.recon_specs import load_specs  # noqa: PLC0415

    specs = load_specs(case_id)
    session_id = work_session.name
    # findings.jsonl is the only place a tie outcome carries a timestamp — the
    # round records themselves have no `ts`, so created_at comes from here.
    outcome_ts: dict[tuple[str, str], str] = {}
    for row in _read_jsonl(work_session / "findings.jsonl"):
        if row.get("type") == "tie_outcome":
            outcome_ts[(row.get("proposal"), str(row.get("attempt", "a1")))] = row.get("ts")

    tie_files = sorted((work_session / "work" / "tie").glob("*.json"))
    for tf in tie_files:
        legacy = tf.stem
        recon_id = _recon_id(legacy)
        cat = specs.get(legacy, {})
        rounds = _read_json(tf)

        # One shape per kind, tried in the same fallback order the live
        # seeder (`db_runner.run_p3_for_case`) uses — a two-sided `Tie`, a
        # single-file `targets` check, a two-file `lag` rule, an eight-way
        # `per_tender` check, then an N-way cross-recon. Historical rows used
        # to stop at `_sides`, so recon-002 / 006 / 007 / x01 carried null
        # sides here even after the live path started populating them — this
        # closes that gap for the migration too, not just for a fresh upload.
        side_a, side_b = _sides(cat, mnemonics)
        if side_a is None:
            side_a, side_b = _target_sides(cat, mnemonics)
        if side_a is None:
            side_a, side_b = _lag_sides(cat, mnemonics)
        if side_a is None:
            side_a, side_b = _per_tender_sides(cat, mnemonics)
        if side_a is None:
            side_a, side_b = _xtie_sides(cat)
        if side_a is None:
            rep.null(f"recon_data.side_a[{recon_id}]")
        store.write("recon_data_definition", rep.stamp({
            "id": recon_id,
            "recon_type": "cross-recon" if legacy.startswith("xtie-") else "primary-recon",
            "about": cat.get("family"),
            "kind": cat.get("kind"),
            "sheets": cat.get("sheets", []),
            "side_a": side_a,
            "side_b": side_b,
            "spec": cat or None,
            "_legacy_id": legacy,
        }), case_id=case_id, by_entity=SYSTEM, id=recon_id)
        rep.wrote("recon_data_definition")

        for rnd in rounds:
            out = rnd.get("3_outcome", {})
            gate = rnd.get("2.5_gate", {})
            attempt = out.get("attempt", rnd.get("round", 1))
            produced_by = out.get("produced_by")
            entity = _ENTITY_OF.get(produced_by, SYSTEM)
            created_at = outcome_ts.get((legacy, f"a{attempt}")) or outcome_ts.get(
                (legacy, str(attempt)))
            if created_at is None:
                rep.null("recon_data.results.created_at")

            entry = {
                "attempt": attempt,
                "verdict": out.get("verdict"),
                # NOTE the rename: legacy `match` -> canonical `matched`.
                "matched": out.get("match"),
                "lhs_sum": out.get("lhs_sum"),
                "rhs_sum": out.get("rhs_sum"),
                "residuals": out.get("residuals", []),
                "explained": out.get("explained", []),
                "cell_refs": out.get("cell_refs", []),
                "day_grid": out.get("day_grid"),
                "session_id": session_id,
                # gate inline on each result (R-56). Historical rounds persisted
                # only the exit name; project checks: [] with the migration note
                # preserved and do NOT synthesise a passing check — the
                # difference from a real gate result must stay visible.
                "gate": {
                    "exit": gate.get("exit"),
                    "checks": gate.get("checks", []),
                    "note": gate.get("note"),
                },
                "_legacy_id": legacy,
            }
            if created_at:
                entry["created_at"] = created_at
            for f in ("matched", "lhs_sum", "rhs_sum"):
                if entry[f] is None:
                    rep.null(f"recon_data.results.{f}")
            # `narrative` has no canonical home and is dropped: prose does not
            # cross a layer boundary (R-22), and a result is a measurement.
            store.append("recon_data_results", rep.stamp(entry), case_id=case_id,
                         by_entity=entity, id=recon_id)
            rep.wrote("recon_data_results")


def _sides(cat: dict, mnemonics: dict[str, str]) -> tuple[dict | None, dict | None]:
    """Parse a spec's two-sided `tie` into side_a / side_b. `file` becomes a
    file_id, not the SS mnemonic.

    Reads the spec's JSON shape rather than a built `Tie`: the spec is what the
    recon row carries, and rebuilding dataclasses only to read five fields back
    off them would put `contracts.dispatch` in the path of a projection that
    executes nothing.
    """
    tie = cat.get("tie")
    if not tie:
        return None, None

    def one(side):
        # `file` becomes a file_id, never the SS mnemonic. An unmapped name is
        # written as null and counted, not silently replaced with the mnemonic —
        # a plausible-looking wrong value here is what makes a broken reference
        # survive all the way to the gate.
        return {
            "file": mnemonics.get(side["file"]),
            "sheet": side["sheet"],
            "columns": list(side["columns"]),
            "rows": {"start": side["rows"]["start"], "end": side["rows"]["end"]},
            "date_column": side.get("date_column", ""),
        }

    return one(tie["lhs"]), one(tie["rhs"])


_CELL_RE = re.compile(r"^([A-Z]+)([0-9]+)$")


def _cell_ref(ref: str) -> tuple[str, int] | None:
    """`"E22"` -> `("E", 22)`; anything else -> None."""
    m = _CELL_RE.match(str(ref).strip().upper())
    return (m.group(1), int(m.group(2))) if m else None


def _target_sides(cat: dict, mnemonics: dict[str, str]) -> tuple[dict | None, dict | None]:
    """The `internal_consistency` counterpart to `_sides`: parse a catalogue
    entry's `targets` into side_a / side_b.

    An internal-consistency check has no counterpart *file* — it asks whether
    a hardcoded cell agrees with the range it claims to summarise, inside one
    sheet. So the two sides are the target cells (side_a) and their declared
    sources (side_b), both in the same file:

        targets [("E22", "D5-D21", "SUMMARY "), ("E13", "D5-D12", "SUMMARY ")]
          -> side_a  E13:E22   side_b  D5:D21

    This is a bounding box, deliberately: the exact per-cell pairing lives in
    the spec's own `targets`, and the dispatcher reads it from there. What the row has to carry is (a) a shape `recon_data_j_side`
    accepts and (b) the `file` that `recon_adapter._files_in` profiles — not a
    second, drifting copy of the target list.

    Returns `(None, None)` — meaning "not an internal-consistency entry, or
    not parseable" — rather than a half-built side, for the same reason
    `match_file_roles` drops an ambiguous role: a plausible-looking wrong
    range here would survive all the way to the gate.
    """
    targets = cat.get("targets")
    sheets = cat.get("sheets") or []
    if not targets or not sheets:
        return None, None

    file_mnemonic, _, default_sheet = sheets[0].partition("!")
    file_id = mnemonics.get(file_mnemonic)
    if file_id is None:
        return None, None

    a_cols: set[str] = set()
    b_cols: set[str] = set()
    a_rows: list[int] = []
    b_rows: list[int] = []
    sheet = default_sheet

    for target in targets:
        cell, expected_source, sheet_name = (list(target) + [None, None, None])[:3]
        parsed = _cell_ref(cell)
        if parsed is None:
            return None, None
        a_cols.add(parsed[0])
        a_rows.append(parsed[1])
        # "D5-D21" is a range; a bare "D5" is a single cell. Both parse the
        # same way once split.
        for end in str(expected_source).split("-"):
            parsed_end = _cell_ref(end)
            if parsed_end is None:
                return None, None
            b_cols.add(parsed_end[0])
            b_rows.append(parsed_end[1])
        if sheet_name:
            sheet = sheet_name

    def side(columns: set[str], rows: list[int]) -> dict:
        return {
            "file": file_id,
            "sheet": sheet,
            "columns": sorted(columns),
            "rows": {"start": min(rows), "end": max(rows)},
            "date_column": None,
        }

    return side(a_cols, a_rows), side(b_cols, b_rows)


def _per_tender_sides(cat: dict, mnemonics: dict[str, str]) -> tuple[dict | None, dict | None]:
    """The `per_tender` counterpart to `_sides` / `_lag_sides`.

    Genuinely two files, like `lag`, and for the same reason lacks a `Tie`:
    eight independent day-level comparisons, one per tender column, never a
    single combined sum (`Transform(combine=[...])` would net an AMEX
    overstatement against a CASH understatement and hide both). The row
    records the full column set on each side; the per-tender pairing itself
    stays in the catalogue, where `recon_adapter._dispatch_per_tender` reads
    it directly — same division of labour as `_lag_sides`.
    """
    spec = cat.get("per_tender")
    if not spec:
        return None, None
    lhs, rhs, tenders = spec.get("lhs") or {}, spec.get("rhs") or {}, spec.get("tenders") or {}
    if not lhs or not rhs or not tenders:
        return None, None

    lhs_file = mnemonics.get(lhs.get("file"))
    rhs_file = mnemonics.get(rhs.get("file"))
    if lhs_file is None or rhs_file is None:
        return None, None

    lhs_cols = sorted({pair[0] for pair in tenders.values()})
    rhs_cols = sorted({pair[1] for pair in tenders.values()})
    return (
        {"file": lhs_file, "sheet": lhs["sheet"], "columns": lhs_cols,
         "rows": {"start": lhs["row_start"], "end": lhs["row_end"]},
         "date_column": lhs.get("date_column")},
        {"file": rhs_file, "sheet": rhs["sheet"], "columns": rhs_cols,
         "rows": {"start": rhs["row_start"], "end": rhs["row_end"]},
         "date_column": rhs.get("date_column")},
    )


def _lag_sides(cat: dict, mnemonics: dict[str, str]) -> tuple[dict | None, dict | None]:
    """The `lag` counterpart to `_sides` / `_target_sides`.

    A lag tie has two real files, so unlike `internal_consistency` the sides
    are genuinely a pair — what it lacks is a `Tie`, because its RHS is a sum
    over several columns at DIFFERENT day offsets and a `Selector` has nowhere
    to record an offset. The offsets stay in `cat["lag"]["components"]`, which
    is what `recon_adapter._dispatch_lag` executes; what lands in the row is
    the addressable extent, so `_files_in` can profile both workbooks and the
    orch can see which columns are in play.
    """
    lag = cat.get("lag")
    if not lag:
        return None, None
    lhs, rhs = lag.get("lhs") or {}, lag.get("rhs") or {}
    components = lag.get("components") or []
    if not lhs or not rhs or not components:
        return None, None

    lhs_file = mnemonics.get(lhs.get("file"))
    rhs_file = mnemonics.get(rhs.get("file"))
    if lhs_file is None or rhs_file is None:
        return None, None

    side_a = {
        "file": lhs_file, "sheet": lhs["sheet"], "columns": [lhs["column"]],
        "rows": {"start": lhs["row_start"], "end": lhs["row_end"]},
        "date_column": lhs.get("date_column"),
    }
    side_b = {
        "file": rhs_file, "sheet": rhs["sheet"],
        "columns": sorted({c["column"] for c in components}),
        # The lookahead the largest offset needs is part of the extent this
        # side actually reads — recording the nominal window would understate
        # it by exactly the rows the rule depends on.
        "rows": {"start": rhs["row_start"],
                 "end": rhs["row_end"] + max(c["offset_days"] for c in components)},
        "date_column": None,
    }
    return side_a, side_b


def _xtie_sides(cat: dict) -> tuple[dict | None, dict | None]:
    """The `cross-recon` counterpart to `_sides` / `_target_sides` / `_lag_sides`.

    Needs no `mnemonics` — a cross-recon's sides reference other RECONS, not
    files, so the only translation is legacy tie id -> `recon-NNN`, which
    `_recon_id` already does.

    `database.md`'s own schema for this shape is `{recon_ids[], measure,
    days[]}`, illustrated there with a strictly TWO-SIDED example (swap-
    netting: side_a = ["recon-004"], side_b = ["recon-005"]). `xtie-001` is
    not two-sided — it is an N-way correlation across three families
    (`net_residuals`' whole point is finding a pattern no single pair would
    show), so there is no non-arbitrary way to split its members into a
    side_a/side_b pair. table2.md's own "Still open" section flags this
    exact gap (recon-x01's sides "simply never populated") as a real decision,
    not a bug.

    The decision made here: both sides carry the FULL member list. That keeps
    the row schema-valid (`recon_data_j_side` requires both sides non-null)
    without inventing a split the data does not support. `days` stays empty —
    it is not known until the members actually run and their residuals net;
    populating it here would put a result inside an immutable definition.
    """
    members = cat.get("members")
    if not members:
        return None, None
    recon_ids = [_recon_id(m) for m in members]
    # Two SEPARATE dicts, each with its OWN list — a shallow `dict(side)`
    # copy would still share the `recon_ids` list object between sides, so a
    # caller mutating one (or a store that mutates in place before
    # serializing) would silently corrupt the other.
    return ({"recon_ids": list(recon_ids), "measure": "residual", "days": []},
            {"recon_ids": list(recon_ids), "measure": "residual", "days": []})


def _project_plan(store: Store, src: Path, work_session: Path, case_id: str,
                  rep: ProjectionReport) -> None:
    """plan.json:approved.entries + the session snapshot's plan_status ->
    b3-state/recon_plan/<plan_id>.json. `status` becomes `phase`."""
    plan = _read_json(work_session / "plan.json")
    approved = plan.get("approved") or {}
    entries = approved.get("entries", [])
    snap = src / "p3" / "session-0" / "snapshot" / "session.json"
    status_by_plan = _read_json(snap).get("plan_status", {}) if snap.exists() else {}

    for e in entries:
        pid = e["id"]
        live = status_by_plan.get(pid, {})
        legacy_tie = live.get("proposal")
        rec = {
            "id": pid,
            "about": e.get("family"),
            # status -> phase (the enum rename), taking the terminal status from
            # the session snapshot where the draft entry still says "proposed".
            "phase": live.get("status", e.get("status")),
            "source": e.get("source"),
            "counterpart": e.get("counterpart"),
            "recon_id": _recon_id(legacy_tie) if legacy_tie else None,
            "rationale": e.get("rationale") or e.get("note"),
            "exception": live.get("exception"),
            "_legacy_id": pid,
        }
        if rec["recon_id"] is None:
            rep.null("recon_plan.recon_id")
        if rec["rationale"] is None:
            rep.null("recon_plan.rationale")
        store.write("recon_plan", rep.stamp(rec), case_id=case_id, by_entity="orchestrator", id=pid)
        rep.wrote("recon_plan")


def _project_questions(store: Store, src: Path, case_id: str,
                       rep: ProjectionReport) -> None:
    """From a session snapshot, not a log."""
    snap = src / "p3" / "session-0" / "snapshot" / "session.json"
    for q in _read_json(snap).get("pending_questions", []):
        qid = q["question_id"]
        origin = q.get("origin")
        text = q.get("text", "")
        # kind is not in the source: infer `fact` unless the text asks for a
        # choice. The inference is recorded rather than hidden.
        kind = "decision" if (" or " in text.lower() and "?" in text) else "fact"
        rep.inferred(f"questions.{qid}.kind = {kind} (not present at source)")
        rec = {
            "id": qid,
            "text": text,
            "status": q.get("status"),
            "kind": kind,
            # blocks points at the RECON, never at a gap: questions are
            # case-scoped and outlive the thread-scoped gap that would dangle.
            "blocks": [{"ref_type": "recon", "ref_id": _recon_id(origin)}] if origin else [],
            "session_id": None,
            "asked_at": None,
            # None, not `{}`: `questions_j_answer` requires text/answered_at/by_entity,
            # so an empty object is a malformed answer rather than an absent one. Only
            # SQL NULL says "unanswered" — and `questions_answer_status` is written
            # against exactly that.
            "answer": None,
            "_legacy_id": qid,
        }
        for f in ("session_id", "asked_at"):
            rep.null(f"questions.{f}")
        store.write("questions", rep.stamp(rec), case_id=case_id, by_entity="orchestrator", id=qid)
        rep.wrote("questions")


def _project_working_notes(store: Store, src: Path, work_session: Path, case_id: str,
                           rep: ProjectionReport) -> None:
    """hypotheses.jsonl -> typed working notes.

    `notes.jsonl` is run narrative ("Battery complete. Open questions: q-02.")
    and does NOT promote — R-46's filter applied retroactively; it belongs to a
    run that is over. `findings.jsonl` rows of type `tie_outcome` are already
    recon_data.results and must not be duplicated here.
    """
    rows = _read_jsonl(work_session / "hypotheses.jsonl")
    merged: dict[str, dict] = {}
    order: list[str] = []
    for r in rows:
        hid = r.get("id")
        if not hid:
            continue
        if hid not in merged:
            merged[hid] = {}
            order.append(hid)
        merged[hid].update(r)

    residual_by_hyp = {}
    for f in _read_jsonl(work_session / "findings.jsonl"):
        if f.get("type") == "hypothesis_result" and f.get("id"):
            residual_by_hyp[f["id"]] = f.get("residual_gap")

    # wn ids assigned in created_at order across all sources, so a re-run
    # produces identical ids.
    for n, hid in enumerate(sorted(order, key=lambda h: merged[h].get("ts", "")), start=1):
        h = merged[hid]
        wn_id = f"wn-{n:03d}"
        entry = {
            "id": wn_id,
            "note_type": "hypothesis",
            "created_at": h.get("ts"),
            "session_id": work_session.name,
            "pointed_id": h.get("proposed_by"),
            "note_content": {
                "hypothesis": h.get("statement"),
                "test_spec": h.get("test_spec"),
                "status": h.get("status"),
            },
            "findings": [{"support": h.get("support"), "days": h.get("days", [])}],
            "residual_gap": residual_by_hyp.get(hid),
            "_legacy_id": hid,
        }
        if entry["residual_gap"] is None:
            rep.null("case_state_working_notes.residual_gap")
        store.append("case_state_working_notes", rep.stamp(entry), case_id=case_id,
                     by_entity="agent-recon", id=wn_id)
        rep.wrote("case_state_working_notes")

    skipped = len(_read_jsonl(work_session / "notes.jsonl"))
    if skipped:
        rep.inferred(f"notes.jsonl: {skipped} run-narrative rows not promoted (R-46)")


def _project_append_notes(store: Store, src: Path, manifest: dict, case_id: str,
                          file_ids: dict[str, str], rep: ProjectionReport) -> None:
    """append_note_accrued has a producer after all — the profiler.

    ⓪'s audit found the anomaly_notes across the four profiles, which is
    exactly what B3 describes: "profiler data-quality findings (E22 bug) ->
    append-notes (correction / general_note) on the case-data artifact."
    Emitting this empty would silently make ⑩'s acceptance test unpassable.
    """
    prof_dir = src / "p3" / "case-memory" / "profiles"
    n = 0
    for entry in manifest["files"]:
        name = entry["file"]
        pf = prof_dir / f"{name}.json"
        if not pf.exists():
            continue
        profile = _read_json(pf)
        file_id = file_ids[name]
        for sheet_name, sheet in profile.get("sheets", {}).items():
            for note in sheet.get("anomaly_notes", []):
                n += 1
                cell = note.get("cell")
                defect_class = note.get("defect_class", "")
                store.append("append_note_accrued", rep.stamp({
                    "append_note_id": f"note-{n:03d}",
                    "note_type": "correction" if "formula" in defect_class
                                 or "suspect" in defect_class else "general_note",
                    "pointed_at": {"ref_type": "cell",
                                   "ref_id": f"{file_id}!{sheet_name}!{cell}"},
                    "defect_class": defect_class,
                    "severity": note.get("severity"),
                    "note_content": note.get("detail_text"),
                    "formula": note.get("formula"),
                    "_legacy_id": f"{name}!{sheet_name}!{cell}",
                }), case_id=case_id, by_entity="profiler")
                rep.wrote("append_note_accrued")


def _project_transaction_groups(store: Store, case_id: str, rep: ProjectionReport) -> None:
    """Empty but PRESENT, so case_overview() returns a real zero rather than
    failing. Blocked on `measure`, which the projection does not assign — this
    reshapes a legacy tree, and the legacy tree has no measures in it.
    `pipeline/measures.py` is what assigns them on a case that runs the
    pipeline; grouping transactions BY measure is the step after that, and
    still out of scope here."""
    root = _fs_root(store)
    if root is None:
        # A relational store needs no empty directory to return zero: the
        # `case_overview` view already counts an absent table as 0.
        rep.wrote("transaction_group", 0)
        return
    (root / "cases" / case_id / "b2-derived" / "transaction_group").mkdir(
        parents=True, exist_ok=True)
    rep.wrote("transaction_group", 0)


def _project_recon_report(store: Store, case_id: str, rep: ProjectionReport) -> None:
    """A projection over recon_data — regenerated whole, never hand-edited."""
    if spec_for("recon_data_report").read_only:
        # In Postgres it IS the projection: `table2.md` B2 made it a view over
        # recon_data + recon_data_results rather than a stored second copy, so
        # writing it here would be writing a derived relation.
        # `read_only` is a property of the ARTIFACT, not of this store, so this
        # branch is taken on disk too — which is why `query_recons` derives the
        # rows through `recon_report.build_recon_report` instead of reading a
        # file nothing writes.
        rep.skipped("recon_data_report", "derived as a view, never projected")
        return
    rows = build_recon_report(store, case_id)
    store.write("recon_data_report", rep.stamp({"case_id": case_id, "recons": rows}),
                case_id=case_id, by_entity=SYSTEM)
    rep.wrote("recon_data_report")


# --------------------------------------------------------------------- CLI --

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="project pipeline stage files into canonical artifacts")
    ap.add_argument("--case", required=True)
    ap.add_argument("--root", required=True, help="the sandbox root; never a module constant")
    ap.add_argument("--src", default=None, help="source case dir (default: cases/<case>)")
    args = ap.parse_args(argv)

    src = Path(args.src) if args.src else REPO / "cases" / args.case
    store = JsonStore(Path(args.root))
    rep = run(src, store, args.case)

    print(rep.render())
    out = Path(args.root) / "runs"
    out.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    (out / f"projection-{stamp}.json").write_text(json.dumps(rep.as_dict(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
