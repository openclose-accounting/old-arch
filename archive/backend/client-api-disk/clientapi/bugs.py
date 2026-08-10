"""Bug Board CRUD + export — `client/bugs.json` (p3 spec §Bug Board, refs
generalized to pattern|tie|exception per audit-ui-shared.md §App shell).

Human-authored judgments with a server-side snapshot frozen at flag time —
the durable complement to the derived findings feed. Pipeline reruns must
never invalidate a ticket: the snapshot is captured here, at create time,
from the same joins the boards render, so it still renders after the
underlying case files change (the d2019620 lesson in the p3 spec).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import joins, recon

# closed enum so the export can group bugs: the p3 set plus p4's failure
# taxonomy (wrong pairing = the T-COM-001 CBSB-as-LHS case; catalogue gap =
# a tie_type the planner needed and didn't have; extraction gap = empty
# derivation graphs / p2a2 §3 misses)
CATEGORIES = (
    "wrong_measure",
    "missing_registry_measure",
    "bad_hint",
    "bad_suggestion",
    "structural",
    "wrong_pairing",
    "catalogue_gap",
    "extraction_gap",
    "other",
)

STATUSES = ("open", "closed")

REF_KEYS = ("pattern_id", "tie_id", "exception_id")


def _bugs_path(case_dir: Path) -> Path:
    return case_dir / "client" / "bugs.json"


def read_bugs(case_dir: Path) -> dict:
    path = _bugs_path(case_dir)
    if not path.exists():
        return {"case_id": case_dir.name, "bugs": []}
    return json.loads(path.read_text())


def _write(case_dir: Path, doc: dict) -> None:
    path = _bugs_path(case_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2))


def _snapshot(case_dir: Path, refs: dict) -> dict:
    """Frozen copy of what the boards showed at flag time, keyed by ref
    kind — the board row, not the full drill-down (a pattern's 3,000 member
    leaves don't belong in a ticket)."""
    snapshot: dict = {"taken_at": datetime.now(timezone.utc).isoformat()}
    if refs.get("pattern_id"):
        row = next(
            (r for r in joins.build_join1(case_dir) if r["pattern_id"] == refs["pattern_id"]),
            None,
        )
        snapshot["pattern"] = row
    if refs.get("tie_id"):
        tie = next(
            (t for t in recon.build_tie_join(case_dir)["ties"] if t["tie_id"] == refs["tie_id"]),
            None,
        )
        snapshot["tie"] = tie
    if refs.get("exception_id"):
        exc = next(
            (
                e
                for e in recon.build_exception_join(case_dir)["exceptions"]
                if e["exception_id"] == refs["exception_id"]
            ),
            None,
        )
        snapshot["exception"] = exc
    return snapshot


def create_bug(
    case_dir: Path,
    *,
    refs: dict,
    category: str,
    title: str,
    description: str,
    created_by: str = "local",
) -> dict:
    if category not in CATEGORIES:
        raise ValueError(f"unknown category: {category!r} (allowed: {', '.join(CATEGORIES)})")
    clean_refs = {k: refs[k] for k in REF_KEYS if refs.get(k)}
    if not clean_refs:
        raise ValueError(f"refs must carry at least one of {', '.join(REF_KEYS)}")
    if not title.strip():
        raise ValueError("title must be non-empty")

    doc = read_bugs(case_dir)
    next_n = 1 + max(
        (int(b["bug_id"].removeprefix("bug-")) for b in doc["bugs"]), default=0
    )
    bug = {
        "bug_id": f"bug-{next_n}",
        "refs": clean_refs,
        "category": category,
        "title": title.strip(),
        "description": description.strip(),
        "snapshot": _snapshot(case_dir, clean_refs),
        "status": "open",
        "created_by": created_by,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "exported_at": None,
    }
    doc["bugs"].append(bug)
    _write(case_dir, doc)
    return bug


def update_bug(case_dir: Path, bug_id: str, patch: dict) -> dict | None:
    """Only status/title/description/category are patchable — refs and
    snapshot are frozen at flag time by design."""
    doc = read_bugs(case_dir)
    bug = next((b for b in doc["bugs"] if b["bug_id"] == bug_id), None)
    if bug is None:
        return None
    if "status" in patch:
        if patch["status"] not in STATUSES:
            raise ValueError(f"unknown status: {patch['status']!r}")
        bug["status"] = patch["status"]
    if "category" in patch:
        if patch["category"] not in CATEGORIES:
            raise ValueError(f"unknown category: {patch['category']!r}")
        bug["category"] = patch["category"]
    for key in ("title", "description"):
        if key in patch:
            bug[key] = str(patch[key]).strip()
    _write(case_dir, doc)
    return bug


def _ref_line(case_id: str, bug: dict) -> tuple[str, str]:
    """(bold ref phrase, trailing See-line) for one export item."""
    refs = bug["refs"]
    snap = bug.get("snapshot", {})
    if refs.get("pattern_id"):
        row = snap.get("pattern") or {}
        context = ", ".join(
            str(x)
            for x in (
                f"`{row['source_file_name']}`" if row.get("source_file_name") else None,
                f"`{row['template']}`" if row.get("template") else None,
                f"{row['leaf_count']} leaves" if row.get("leaf_count") is not None else None,
            )
            if x
        )
        phrase = f"**pattern `{refs['pattern_id']}`**" + (f" ({context})" if context else "")
        see = f"See `cases/{case_id}/p3/4_pattern_decisions.json` (pattern_id={refs['pattern_id']})."
    elif refs.get("tie_id"):
        tie = snap.get("tie") or {}
        context = ", ".join(
            str(x)
            for x in (
                f"`{tie['tie_type']}`" if tie.get("tie_type") else None,
                f"{tie['lhs']['source_file_name']} ⇄ {tie['rhs']['source_file_name']}"
                if tie.get("lhs")
                else None,
            )
            if x
        )
        phrase = f"**tie `{refs['tie_id']}`**" + (f" ({context})" if context else "")
        see = f"See `cases/{case_id}/p4/3_tie_plan.json` + `4_tie_results.json` (tie_id={refs['tie_id']})."
    else:
        exc = snap.get("exception") or {}
        context = f"tie {exc['tie_id']}" if exc.get("tie_id") else ""
        phrase = f"**exception `{refs['exception_id']}`**" + (f" ({context})" if context else "")
        see = f"See `cases/{case_id}/p4/5_exceptions.json` + `6_outcome_maps.json` (exception_id={refs['exception_id']})."
    return phrase, see


def export_markdown(case_dir: Path, bug_ids: list[str] | None = None) -> dict:
    """Returns {markdown, path, bug_ids} and (a) persists the checklist to
    client/exports/<timestamp>-bugs.md, (b) stamps exported_at on each
    exported bug. bug_ids=None exports every open bug."""
    doc = read_bugs(case_dir)
    if bug_ids is None:
        selected = [b for b in doc["bugs"] if b["status"] == "open"]
    else:
        wanted = set(bug_ids)
        selected = [b for b in doc["bugs"] if b["bug_id"] in wanted]
    if not selected:
        raise ValueError("no bugs selected for export")

    case_id = case_dir.name
    lines = [f"## bugs — {case_id} ({len(selected)} selected)", ""]
    for bug in selected:
        phrase, see = _ref_line(case_id, bug)
        lines.append(f"- [ ] {phrase} — category: {bug['category']}. ({bug['bug_id']})")
        if bug["description"]:
            lines.append(f"  {bug['title']} — {bug['description']}")
        else:
            lines.append(f"  {bug['title']}")
        lines.append(f"  {see} Snapshot frozen at flag time in `cases/{case_id}/client/bugs.json`.")
        lines.append("")
    markdown = "\n".join(lines)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    export_path = case_dir / "client" / "exports" / f"{stamp}-bugs.md"
    export_path.parent.mkdir(parents=True, exist_ok=True)
    export_path.write_text(markdown)

    exported_at = datetime.now(timezone.utc).isoformat()
    exported_ids = {b["bug_id"] for b in selected}
    for bug in doc["bugs"]:
        if bug["bug_id"] in exported_ids:
            bug["exported_at"] = exported_at
    _write(case_dir, doc)

    return {
        "markdown": markdown,
        "path": str(export_path.relative_to(case_dir)),
        "bug_ids": sorted(exported_ids),
    }
