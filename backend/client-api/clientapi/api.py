"""FastAPI app — thin routes over joins.py. No endpoint hand-codes a
pipeline path; every path goes through resolve.py via joins.py."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException

from . import joins
from .resolve import find_cases_root, freshness_token, list_cases
from .status_split import read_or_regenerate_status_split, write_status_split

app = FastAPI(title="tax audit client-api")


def _case_dir(case_id: str) -> Path:
    root = find_cases_root()
    case_dir = root / "cases" / case_id
    if not case_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"no such case: {case_id!r}")
    return case_dir


@app.get("/cases")
def get_cases():
    return {"cases": list_cases()}


@app.get("/cases/{case_id}/freshness")
def get_freshness(case_id: str):
    case_dir = _case_dir(case_id)
    return {"token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/patterns")
def get_patterns(
    case_id: str,
    file: str | None = None,
    status: str | None = None,
    hinted: bool | None = None,
    has_suggestion: bool | None = None,
    measure: str | None = None,
    q: str | None = None,
):
    case_dir = _case_dir(case_id)
    rows = joins.build_join1(case_dir)

    if file is not None:
        rows = [r for r in rows if r["source_file_name"] == file]
    if status is not None:
        rows = [r for r in rows if r["bucket"] == status]
    if hinted is not None:
        rows = [r for r in rows if r["hinted"] == hinted]
    if has_suggestion is not None:
        rows = [r for r in rows if r["has_suggestion"] == has_suggestion]
    if measure is not None:
        rows = [r for r in rows if r["measure"] and measure.lower() in r["measure"].lower()]
    if q is not None:
        needle = q.lower()
        rows = [
            r for r in rows
            if needle in r["template"].lower() or needle in r["pattern_id"].lower()
        ]

    return {"patterns": rows, "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/patterns/{pattern_id}")
def get_pattern_detail(case_id: str, pattern_id: str):
    case_dir = _case_dir(case_id)
    detail = joins.build_pattern_detail(case_dir, pattern_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"no such pattern: {pattern_id!r}")
    return {**detail, "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/measures")
def get_measures(case_id: str):
    case_dir = _case_dir(case_id)
    result = joins.build_measures(case_dir)
    return {**result, "token": freshness_token(case_dir)}


@app.get("/cases/{case_id}/status-split")
def get_status_split(case_id: str):
    case_dir = _case_dir(case_id)
    return read_or_regenerate_status_split(case_dir)


@app.get("/cases/{case_id}/case-summary")
def get_case_summary(case_id: str):
    case_dir = _case_dir(case_id)
    result = joins.build_case_summary(case_dir)
    return {**result, "token": freshness_token(case_dir)}


@app.post("/cases/{case_id}/refresh")
def post_refresh(case_id: str):
    """Regenerates client/status/* unconditionally (unlike GET /status-split's
    stale-check). client/audit/* regeneration lands in Phase ⑦ once
    findings.py exists."""
    case_dir = _case_dir(case_id)
    split = write_status_split(case_dir)
    return {**split, "token": freshness_token(case_dir)}
