"""② extract_dims — parser chain + family consistency.

Per record, try each dot-segment against a fixed parser chain (spec §2):
ISO -> verbose GMT -> d/m/Y|m/d/Y (period-bounds disambiguated) -> month
token (`Feb-26` / `Feb'26` / `022026`). The first segment (by position) that
parses via any of them wins; its index becomes `dim_segment_index`.

Family consistency (design.md §②, forced by real CC-recon data): the month
token parser has its own internal day-vs-year ambiguity for `MMM-YY` /
`MMM'YY` tokens (is the trailing 2-digit number a day-of-month or a 2-digit
year?), resolved per-segment via period bounds. That per-segment rule can
mis-fire (`Feb-25` under a Feb-2026 case reads as day-25, since Feb 25 2026
is in-bounds) — sibling segments at the same tree position under the same
tab prove the family is a month column, so a post-pass re-forces the whole
family to the month reading whenever segments in the group disagree.

The case period is optional. Bounds are used ONLY by the two ambiguous parsers above, so
without them the chain still resolves every unambiguous shape and each ambiguous one falls
back to its documented default: `d/m/Y` flagged `ambiguous_date`, and `MMM-YY` read as a
month. A case with no period therefore prepares normally, with more flags and no bound
checks — see `extract_dims`.
"""

from __future__ import annotations

import calendar
import datetime as _dt
import re
from typing import Optional

_MONTH_ABBR = {name.lower(): i for i, name in enumerate(calendar.month_abbr) if name}

_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_VERBOSE_RE = re.compile(r"^[A-Za-z]{3} ([A-Za-z]{3}) (\d{2}) (\d{4})")
_SLASH_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_MMYYYY_RE = re.compile(r"^(\d{2})(\d{4})$")
_MONTH_TOKEN_RE = re.compile(r"^([A-Za-z]{3})[-'](\d{2})$")


def _month_end(year: int, month: int) -> _dt.date:
    return _dt.date(year, month, calendar.monthrange(year, month)[1])


def _parse_iso(segment: str, period) -> Optional[dict]:
    if not _ISO_RE.match(segment):
        return None
    try:
        d = _dt.date.fromisoformat(segment)
    except ValueError:
        return None
    return {"period": d.isoformat(), "grain": "day", "flag": None, "parser": "iso"}


def _parse_verbose(segment: str, period) -> Optional[dict]:
    m = _VERBOSE_RE.match(segment)
    if not m:
        return None
    try:
        d = _dt.datetime.strptime(" ".join(m.groups()), "%b %d %Y").date()
    except ValueError:
        return None
    return {"period": d.isoformat(), "grain": "day", "flag": None, "parser": "verbose"}


def _parse_slash(segment: str, period) -> Optional[dict]:
    m = _SLASH_RE.match(segment)
    if not m:
        return None
    a, b, year = int(m.group(1)), int(m.group(2)), int(m.group(3))

    def _try(month, day):
        try:
            return _dt.date(year, month, day)
        except ValueError:
            return None

    dmy = _try(b, a)  # d/m/Y: a=day, b=month
    mdy = _try(a, b)  # m/d/Y: a=month, b=day
    candidates = []
    for d, mode in ((dmy, "dmy"), (mdy, "mdy")):
        if d is not None and not any(d == c[0] for c in candidates):
            candidates.append((d, mode))

    if not candidates:
        return None
    if len(candidates) == 1:
        winner, flag = candidates[0][0], None
    elif period is None:
        # No bounds to disambiguate with (the case has no period — it is optional).
        # Same outcome as bounds that admit BOTH readings, and for the same reason:
        # default d/m/Y and flag it, because the choice was not evidence-based.
        winner, flag = candidates[0][0], "ambiguous_date"
    else:
        in_bounds = [c for c in candidates if period["start"] <= c[0] <= period["end"]]
        if len(in_bounds) == 1:
            winner, flag = in_bounds[0][0], None
        elif len(in_bounds) == 2:
            winner, flag = candidates[0][0], "ambiguous_date"  # both fit — default d/m/Y, flagged
        else:
            winner, flag = candidates[0][0], None  # neither fits — default d/m/Y, unflagged

    return {"period": winner.isoformat(), "grain": "day", "flag": flag, "parser": "slash"}


def _parse_month_token(segment: str, period) -> Optional[dict]:
    m = _MMYYYY_RE.match(segment)
    if m:
        month, year = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12:
            return {"period": f"{year:04d}-{month:02d}", "grain": "month", "flag": None,
                     "parser": "month_token", "month_meta": {"year": year, "month": month}}

    m = _MONTH_TOKEN_RE.match(segment)
    if not m:
        return None
    month = _MONTH_ABBR.get(m.group(1).lower())
    if not month:
        return None
    yy = int(m.group(2))
    year_candidate = 2000 + yy

    # With no bounds there is nothing to test the day-vs-year reading against, so take the
    # MONTH reading below. That is the right default rather than a coin flip: `Feb-26` in a
    # column header is a month far more often than a day, and the day reading only ever
    # wins here when bounds positively rule the month out.
    if period is None:
        return {"period": f"{year_candidate:04d}-{month:02d}", "grain": "month", "flag": None,
                "parser": "month_token", "month_meta": {"year": year_candidate, "month": month}}

    day_candidate = None
    try:
        day_candidate = _dt.date(period["start"].year, month, yy)
    except ValueError:
        pass
    month_start = _dt.date(year_candidate, month, 1)
    month_end = _month_end(year_candidate, month)

    day_in_bounds = day_candidate is not None and period["start"] <= day_candidate <= period["end"]
    month_in_bounds = month_start <= period["end"] and month_end >= period["start"]

    if day_in_bounds and not month_in_bounds:
        return {"period": day_candidate.isoformat(), "grain": "day", "flag": None,
                 "parser": "month_token", "month_meta": {"year": year_candidate, "month": month}}
    return {"period": f"{year_candidate:04d}-{month:02d}", "grain": "month", "flag": None,
             "parser": "month_token", "month_meta": {"year": year_candidate, "month": month}}


_CHAIN = (_parse_iso, _parse_verbose, _parse_slash, _parse_month_token)


def _resolve_segment(segment: str, period) -> Optional[dict]:
    for parser in _CHAIN:
        result = parser(segment, period)
        if result is not None:
            return result
    return None


def extract_dims(records: list, case: dict) -> tuple[list, dict]:
    # The period is OPTIONAL (`case_metadata.period_start/end` are nullable, and
    # `/case/new` does not collect them). `None` here means "no bounds": the parser chain
    # still resolves every unambiguous shape, and the two ambiguous ones take their
    # documented default — `_parse_slash` flags what it guesses, `_parse_month_token`
    # reads a month. Nothing is dropped and nothing raises for want of a period.
    #
    # Both-or-neither is a schema constraint (`case_metadata_period_pair`), so a
    # half-specified period cannot reach here from the database; a hand-written manifest
    # that carries one bound is treated as unbounded rather than trusted halfway.
    raw_period = case.get("period") or {}
    if raw_period.get("start") and raw_period.get("end"):
        period = {
            "start": _dt.date.fromisoformat(raw_period["start"]),
            "end": _dt.date.fromisoformat(raw_period["end"]),
        }
    else:
        period = None

    outlet_by_file = {f["file"]: f.get("outlet") for f in case.get("files") or []}

    resolutions: dict[str, Optional[dict]] = {}
    for rec in records:
        rec.dims["outlet"] = outlet_by_file.get(rec.source_file_name)
        resolution = None
        for idx, segment in enumerate(rec.path_segments):
            resolution = _resolve_segment(segment, period)
            if resolution is not None:
                rec.dim_segment_index = idx
                break
        resolutions[rec.transaction_id] = resolution

    _apply_family_consistency(records, resolutions)

    stats = {"with_period": 0, "without_period": 0, "ambiguous_date": 0, "out_of_period": 0}
    for rec in records:
        resolution = resolutions[rec.transaction_id]
        if resolution is None:
            rec.dims["period"] = None
            rec.dims["grain"] = None
            stats["without_period"] += 1
            continue
        rec.dims["period"] = resolution["period"]
        rec.dims["grain"] = resolution["grain"]
        if resolution["flag"]:
            rec.dim_flags.append(resolution["flag"])
            stats["ambiguous_date"] += 1
        stats["with_period"] += 1
        if _is_out_of_period(resolution["period"], resolution["grain"], period):
            stats["out_of_period"] += 1

    return records, stats


def _is_out_of_period(period_str: str, grain: str, bounds: Optional[dict]) -> bool:
    # No bounds, so nothing can fall outside them. The `out_of_period` stat stays 0 rather
    # than counting every record — "outside the period" is not a fact about a case that
    # has no period.
    if bounds is None:
        return False
    if grain == "day":
        d = _dt.date.fromisoformat(period_str)
        return not (bounds["start"] <= d <= bounds["end"])
    year, month = (int(x) for x in period_str.split("-"))
    month_start = _dt.date(year, month, 1)
    month_end = _month_end(year, month)
    return not (month_start <= bounds["end"] and month_end >= bounds["start"])


def _apply_family_consistency(records: list, resolutions: dict) -> None:
    groups: dict[tuple, list] = {}
    for rec in records:
        resolution = resolutions[rec.transaction_id]
        if resolution is None or resolution.get("parser") != "month_token":
            continue
        key = (rec.source_tab, rec.dim_segment_index)
        groups.setdefault(key, []).append(rec)

    for members in groups.values():
        grains = {resolutions[m.transaction_id]["grain"] for m in members}
        if len(grains) <= 1:
            continue  # family already agrees — nothing to correct
        for m in members:
            meta = resolutions[m.transaction_id]["month_meta"]
            resolutions[m.transaction_id] = {
                "period": f"{meta['year']:04d}-{meta['month']:02d}",
                "grain": "month",
                "flag": None,
                "parser": "month_token",
                "month_meta": meta,
            }
