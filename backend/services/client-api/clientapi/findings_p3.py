"""p3 findings — the 6 kinds per p3-audit-ui-spec.md §Findings feed. Every
kind is something Pattern Board / Measure Board already renders, serialized
into the shared schema (findings.py)."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .findings import make_finding
from .joins import LOW_FILE_ASSIGNMENT_THRESHOLD, build_case_summary, build_join1
from .resolve import resolve_artifact


def _flagged_pattern(join1: list[dict]) -> list[dict]:
    findings = []
    for row in join1:
        if not row["flag_type"]:
            continue
        action = f"Review pattern {row['pattern_id']} ({row['template']}) in {row['source_file_name']} — decide the correct registry measure or confirm the flag is warranted."
        if row["has_suggestion"]:
            action += " A §5 suggestion exists — verify it isn't vacuous before accepting."
        findings.append(
            make_finding(
                phase="p3",
                kind="flagged_pattern",
                primary_ref=row["pattern_id"],
                severity="high",
                title=f"Pattern flagged {row['flag_type']}: {row['template']}",
                description=row["flag_description"] or "",
                refs={"pattern_ids": [row["pattern_id"]], "files": [row["source_file_name"]]},
                read=["p3/4_pattern_decisions.json"],
                suspect_code=["archive/backend/p3-categorization"],
                suggested_action=action,
            )
        )
    return findings


def _hinted_still_flagged(join1: list[dict]) -> list[dict]:
    findings = []
    for row in join1:
        if row["hinted"] and row["flag_type"]:
            findings.append(
                make_finding(
                    phase="p3",
                    kind="hinted_still_flagged",
                    primary_ref=row["pattern_id"],
                    severity="high",
                    title=f"Hinted pattern still flagged: {row['template']}",
                    description=(
                        f"§2 repair hints existed for this pattern but the agent flagged it "
                        f"{row['flag_type']} anyway."
                    ),
                    refs={"pattern_ids": [row["pattern_id"]]},
                    read=["p3/2_repair_hints.json", "p3/4_pattern_decisions.json"],
                    suspect_code=["archive/backend/p3-categorization (categorize/agent.py, hint delivery)"],
                    suggested_action=(
                        "Check whether the hint evidence reached the categorization prompt clearly; "
                        "if the hint's hypothesis is correct, the registry may need the corresponding measure."
                    ),
                )
            )
    return findings


def _vacuous_suggestion(join1: list[dict]) -> list[dict]:
    findings = []
    for row in join1:
        suggestion = row.get("suggestion")
        if not suggestion:
            continue
        evidence = suggestion.get("evidence", [])
        if evidence and all(e.get("value") == 0 and e.get("diff") == 0 for e in evidence):
            findings.append(
                make_finding(
                    phase="p3",
                    kind="vacuous_suggestion",
                    primary_ref=row["pattern_id"],
                    severity="high",
                    title=f"§5 suggestion for {row['template']} is vacuous (0 == 0)",
                    description=(
                        f"suggested_measure {suggestion['suggested_measure']} at confidence "
                        f"{suggestion['confidence']}, but every member value is 0 and the match "
                        "is 0 == 0 — not evidence."
                    ),
                    refs={"pattern_ids": [row["pattern_id"]]},
                    read=["p3/5_repair_suggestions.json"],
                    suspect_code=["archive/backend/p3-categorization (categorize/residual.py)"],
                    suggested_action=(
                        "Discount or reject confidence scoring for suggestion matches where every "
                        "member value is zero."
                    ),
                )
            )
    return findings


def _low_file_assignment(case_dir: Path) -> list[dict]:
    summary = build_case_summary(case_dir)
    # assignment is a record-level count over case_all_transactions (a record
    # is assigned when it carries a measure), NOT derivable from pattern
    # decisions — the read path must say so or a cold agent can't verify it
    txn_path = resolve_artifact(case_dir, "case_all_transactions")
    findings = []
    for f in summary["by_file"]:
        if f["low_assignment"]:
            findings.append(
                make_finding(
                    phase="p3",
                    kind="low_file_assignment",
                    primary_ref=f["source_file_name"],
                    severity="medium",
                    title=f"{f['source_file_name']} only {f['assigned_pct']:.1f}% assigned",
                    description=(
                        f"{f['record_count']} records, {f['assigned_pct']:.1f}% assigned — below the "
                        f"{LOW_FILE_ASSIGNMENT_THRESHOLD:.0f}% floor. Assigned% counts records in "
                        "this file carrying a non-null measure and a null flag_type, out of all "
                        "the file's records in the case-all-transactions artifact."
                    ),
                    refs={"files": [f["source_file_name"]]},
                    read=[str(txn_path.relative_to(case_dir))],
                    suggested_action=(
                        f"Review {f['source_file_name']}'s flagged and skipped patterns on the "
                        "Categorization tab — this file is dragging the case-wide assignment rate down."
                    ),
                )
            )
    return findings


def _review_incomplete(case_dir: Path) -> list[dict]:
    summary = build_case_summary(case_dir)
    if summary["review_complete"] is False:
        # point at the file the join actually resolved (p4/7_ wins over p3/6_
        # when p4 has run) so for_agent.read is actionable as-is
        txn_path = resolve_artifact(case_dir, "case_all_transactions")
        return [
            make_finding(
                phase="p3",
                kind="review_incomplete",
                primary_ref=case_dir.name,
                severity="medium",
                title="Review not complete — p4 gate is closed",
                description="stats.review_complete is false; p4 reconciliation may be running against an incomplete review.",
                read=[str(txn_path.relative_to(case_dir))],
                suggested_action=(
                    "Resolve remaining flagged/skipped patterns on the Categorization tab, or confirm "
                    "the case is intentionally partial before treating p4's output as final."
                ),
            )
        ]
    return []


def _skipped_pattern(join1: list[dict]) -> list[dict]:
    by_file: dict[str, list[str]] = defaultdict(list)
    for row in join1:
        if row["bucket"] == "skipped":
            by_file[row["source_file_name"]].append(row["template"])

    findings = []
    for file_name, templates in sorted(by_file.items()):
        sample = ", ".join(templates[:10]) + ("…" if len(templates) > 10 else "")
        findings.append(
            make_finding(
                phase="p3",
                kind="skipped_pattern",
                primary_ref=file_name,
                severity="info",
                title=f"{len(templates)} deliberate skips in {file_name}",
                description=(
                    f"templates: {sample}. A skip is encoded as measure: null AND "
                    "flag_type: null on the pattern's decision row — there is no "
                    "explicit skip marker in the file."
                ),
                refs={"files": [file_name]},
                read=["p3/4_pattern_decisions.json"],
                suggested_action=(
                    "Deliberate, so no action required — but scan the listed templates for "
                    "anything that looks like real money (skips carry no LLM rationale, so a "
                    "wrongly-skipped monetary column would be silent)."
                ),
            )
        )
    return findings


def generate(case_dir: Path) -> list[dict]:
    join1 = build_join1(case_dir)
    return [
        *_flagged_pattern(join1),
        *_hinted_still_flagged(join1),
        *_vacuous_suggestion(join1),
        *_low_file_assignment(case_dir),
        *_review_incomplete(case_dir),
        *_skipped_pattern(join1),
    ]
