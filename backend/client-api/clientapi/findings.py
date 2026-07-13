"""Findings feed schema + merge/write — goal 3's output files
(audit-ui-shared.md §Findings Feed). A pure function of the pipeline
artifacts: no state, no LLM, no resolve-workflow. The kind taxonomies live
with their screens (`findings_p3.py`, `findings_p4.py`); this module owns
only the shared schema, the deterministic id, and where the merged result
lives on disk.

cases/<case_id>/client/audit/
  summary.json        ← counts by phase x severity + generated_at + source mtimes
  p3_findings.json    ← categorization findings
  p4_findings.json    ← reconciliation findings
  findings.json        ← the merge, sorted severity-first
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .resolve import freshness_token

SEVERITY_ORDER = {"high": 0, "medium": 1, "info": 2}


def make_finding(
    *,
    phase: str,
    kind: str,
    primary_ref: str,
    severity: str,
    title: str,
    description: str,
    refs: dict | None = None,
    read: list[str] | None = None,
    suspect_code: list[str] | None = None,
    suggested_action: str,
) -> dict:
    """Builds one finding per the shared schema. `finding_id` is
    deterministic (`<phase>:<kind>:<primary_ref>`) so two Refreshes of the
    same state produce byte-identical findings and a rerun that fixes
    something makes its finding disappear rather than change shape."""
    if severity not in SEVERITY_ORDER:
        raise ValueError(f"unknown severity: {severity!r}")
    base_refs = {"files": [], "pattern_ids": [], "tie_ids": [], "transaction_ids": []}
    return {
        "finding_id": f"{phase}:{kind}:{primary_ref}",
        "phase": phase,
        "kind": kind,
        "severity": severity,
        "title": title,
        "description": description,
        "refs": {**base_refs, **(refs or {})},
        "for_agent": {"read": read or [], "suspect_code": suspect_code or []},
        "suggested_action": suggested_action,
    }


def _sort_key(finding: dict) -> tuple:
    return (SEVERITY_ORDER[finding["severity"]], finding["finding_id"])


def _summary(p3_findings: list[dict], p4_findings: list[dict], case_dir: Path) -> dict:
    counts: dict[str, dict[str, int]] = {"p3": {"high": 0, "medium": 0, "info": 0}, "p4": {"high": 0, "medium": 0, "info": 0}}
    for finding in p3_findings:
        counts["p3"][finding["severity"]] += 1
    for finding in p4_findings:
        counts["p4"][finding["severity"]] += 1
    # lists, not tuples, so the in-memory dict equals its JSON round-trip
    token = [list(pair) for pair in freshness_token(case_dir)]
    # derived from the newest source artifact, not wallclock, so two runs over
    # the same state stay byte-identical (the determinism contract)
    newest_ns = max((mtime for _, mtime in token), default=0)
    generated_at = datetime.fromtimestamp(newest_ns / 1e9, tz=timezone.utc).isoformat() if newest_ns else None
    return {
        "counts": counts,
        "total": len(p3_findings) + len(p4_findings),
        "generated_at": generated_at,
        "source_mtimes": token,
    }


def _repo_relative_reads(findings: list[dict], case_dir: Path) -> list[dict]:
    """Generators emit case-relative read paths; the feed publishes them
    repo-relative (`cases/<id>/…`, per the shared spec's worked example) so a
    cold Claude Code session at the repo root can act on them verbatim."""
    for finding in findings:
        finding["for_agent"]["read"] = [
            p if p.startswith("cases/") else f"cases/{case_dir.name}/{p}"
            for p in finding["for_agent"]["read"]
        ]
    return findings


def compute_findings(case_dir: Path) -> dict:
    # imported lazily to avoid a hard import cycle at module load time
    # (findings_p3/p4 import back from joins.py/recon.py, not from here)
    from . import findings_p3, findings_p4

    p3_findings = _repo_relative_reads(sorted(findings_p3.generate(case_dir), key=_sort_key), case_dir)
    p4_findings = _repo_relative_reads(sorted(findings_p4.generate(case_dir), key=_sort_key), case_dir)
    merged = sorted([*p3_findings, *p4_findings], key=_sort_key)
    summary = _summary(p3_findings, p4_findings, case_dir)
    return {"summary": summary, "p3_findings": p3_findings, "p4_findings": p4_findings, "findings": merged}


def write_findings(case_dir: Path) -> dict:
    result = compute_findings(case_dir)
    audit_dir = case_dir / "client" / "audit"
    audit_dir.mkdir(parents=True, exist_ok=True)
    (audit_dir / "summary.json").write_text(json.dumps(result["summary"], indent=2))
    (audit_dir / "p3_findings.json").write_text(json.dumps(result["p3_findings"], indent=2))
    (audit_dir / "p4_findings.json").write_text(json.dumps(result["p4_findings"], indent=2))
    (audit_dir / "findings.json").write_text(json.dumps(result["findings"], indent=2))
    return result


def read_or_regenerate_findings(case_dir: Path) -> dict:
    """Serves GET /findings: regenerates when the recorded token is stale,
    otherwise reads straight off disk — the same safety-net pattern as
    status_split's GET /status-split."""
    summary_path = case_dir / "client" / "audit" / "summary.json"
    if not summary_path.exists():
        return write_findings(case_dir)

    summary = json.loads(summary_path.read_text())
    recorded_token = [tuple(pair) for pair in summary.get("source_mtimes", [])]
    current_token = list(freshness_token(case_dir))
    if recorded_token != current_token:
        return write_findings(case_dir)

    audit_dir = case_dir / "client" / "audit"
    return {
        "summary": summary,
        "p3_findings": json.loads((audit_dir / "p3_findings.json").read_text()),
        "p4_findings": json.loads((audit_dir / "p4_findings.json").read_text()),
        "findings": json.loads((audit_dir / "findings.json").read_text()),
    }


def main(argv: list[str] | None = None) -> None:
    """`python -m client_audit cases/<id>` — the serverless post-`make run`
    workflow (audit-ui-shared.md §Findings Feed); same shape as
    status_split's __main__."""
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1:
        print("usage: python -m client_audit cases/<case_id>", file=sys.stderr)
        raise SystemExit(2)
    result = write_findings(Path(args[0]))
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
