"""Label Repair — pre-agent hints (p3-spec.md §2, new code, no p2b ancestor).

Pure code, runs after p2a2's fold. Detects junk-labeled patterns (extraction
artifacts with no semantic content: `(J16)`, `(C2)`, `(uncaptured cells).*`)
and works out what they probably are from structure (complementary_coverage,
using p2a2's dims_coverage/member fold) and numbers (numeric_identity, using
case_all_transactions values) — a sidecar the Sub-C harness attaches to a
file's dispatch packet. Nothing here mutates a p2a2 artifact, and no evidence
string carries a raw amount (the agent never sees a value).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Optional

_EXACT_TOL = 0.01
_CASH_ROUNDING_TOL = 0.05
_DEFAULT_MIN_INSTANCES = 2

_STRUCTURAL_ANOMALY_MARKER = "(uncaptured cells)"

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Segment tokens with no categorization signal — excluded when comparing two
# hypotheses' related patterns for "both bases agree".
_STOPWORDS = {
    "period", "total", "subtotal", "grand", "difference", "amount", "local",
    "tender", "trans", "count", "col_b", "col_c", "col_d", "col_e", "col_f",
    "date", "dates", "business", "uncaptured", "cells", "filters", "status",
    "active", "printed", "on", "from", "to", "and", "equal",
}


# ---------------------------------------------------------------------------
# §2.1 — Junk detection
# ---------------------------------------------------------------------------

_GATING_SIGNALS = {"paren_wrapped", "structural_anomaly"}


def junk_signals(template: str, member_records: Optional[list[dict]] = None) -> list[str]:
    """Signals present on this template's final label segment, plus any
    p1-flagged structural anomaly. Empty list -> not a junk candidate.

    `paren_wrapped` and `structural_anomaly` are the gating signals — a real
    (if short) label like `AMEX` or `TNG` must not be mistaken for junk just
    for being <=4 chars. `short_label`/`no_alpha_core` only ever appear
    alongside a gating signal, as corroborating detail for the hint's
    evidence."""
    signals: list[str] = []

    if _STRUCTURAL_ANOMALY_MARKER in template:
        signals.append("structural_anomaly")

    for record in member_records or []:
        if any("anomaly" in str(f).lower() or "structural" in str(f).lower()
               for f in (record.get("dim_flags") or [])):
            if "structural_anomaly" not in signals:
                signals.append("structural_anomaly")
            break

    final = template.rsplit(".", 1)[-1].strip()
    inner = final[1:-1] if final.startswith("(") and final.endswith(")") else final
    if final.startswith("(") and final.endswith(")"):
        signals.append("paren_wrapped")

    if not (_GATING_SIGNALS & set(signals)):
        return []  # not paren-wrapped, no structural anomaly -> a real label, however short

    if inner and len(inner) <= 4:
        signals.append("short_label")
    alpha_core = "".join(ch for ch in inner if ch.isalpha())
    if inner and len(alpha_core) <= 2:
        signals.append("no_alpha_core")

    return signals


def is_junk(template: str, member_records: Optional[list[dict]] = None) -> bool:
    return bool(junk_signals(template, member_records))


# ---------------------------------------------------------------------------
# helpers over folded_shape + case_all_transactions
# ---------------------------------------------------------------------------

def _template_shape(template: str) -> str:
    """Template with its final label segment stripped — siblings share this."""
    return template.rsplit(".", 1)[0] if "." in template else ""


def _member_dims(pattern: dict, records_by_id: dict) -> list[dict]:
    return [records_by_id[m]["dims"] for m in pattern["member_ids"] if m in records_by_id]


def _member_values(pattern: dict, records_by_id: dict) -> list[tuple[str, Optional[float]]]:
    out = []
    for m in pattern["member_ids"]:
        r = records_by_id.get(m)
        if r is None:
            continue
        v = r.get("value")
        out.append((m, float(v) if isinstance(v, (int, float)) else None))
    return out


def _periods(pattern: dict, records_by_id: dict) -> set[str]:
    return {d["period"] for d in _member_dims(pattern, records_by_id) if d.get("period")}


def _parse_period(period: str, grain: Optional[str]) -> Optional[date]:
    try:
        if grain == "day" or period.count("-") == 2:
            y, mo, d = period.split("-")
            return date(int(y), int(mo), int(d))
        if grain == "month" or period.count("-") == 1:
            y, mo = period.split("-")
            return date(int(y), int(mo), 1)
    except (ValueError, TypeError):
        return None
    return None


def _month_label(period: str) -> str:
    try:
        y, mo = period.split("-")
        return f"{_MONTHS[int(mo) - 1]}-{y[2:]}"
    except (ValueError, IndexError):
        return period


def _is_adjacent(candidate_period: str, sibling_periods: set[str], grain: Optional[str]) -> bool:
    cand = _parse_period(candidate_period, grain)
    if cand is None or not sibling_periods:
        return False
    sib_dates = sorted(d for d in (_parse_period(p, grain) for p in sibling_periods) if d is not None)
    if not sib_dates:
        return False
    lo, hi = sib_dates[0], sib_dates[-1]
    if lo <= cand <= hi:
        return True  # falls inside the sibling's known range but isn't covered by it -> a gap
    if grain == "month" or (grain is None and cand.day == 1):
        months_after_hi = (cand.year - hi.year) * 12 + (cand.month - hi.month)
        months_before_lo = (lo.year - cand.year) * 12 + (lo.month - cand.month)
        return months_after_hi == 1 or months_before_lo == 1
    delta_after = (cand - hi).days
    delta_before = (lo - cand).days
    return delta_after == 1 or delta_before == 1


def _tokens(template: str) -> set[str]:
    words = re.split(r"[^A-Za-z]+", template.lower())
    return {w for w in words if len(w) >= 3 and w not in _STOPWORDS}


# ---------------------------------------------------------------------------
# §2.2 — complementary_coverage hypothesis
# ---------------------------------------------------------------------------

def complementary_hypotheses(candidate: dict, file_patterns: list[dict], records_by_id: dict) -> list[dict]:
    shape = _template_shape(candidate["template"])
    if not shape:
        return []
    cand_periods = _periods(candidate, records_by_id)
    cand_grain = candidate.get("dims_coverage", {}).get("grain")

    hyps = []
    for sib in file_patterns:
        if sib["pattern_id"] == candidate["pattern_id"]:
            continue
        if _template_shape(sib["template"]) != shape:
            continue
        if is_junk(sib["template"]):
            continue  # a sibling must itself carry a real label to be a position match
        sib_periods = _periods(sib, records_by_id)
        if cand_periods & sib_periods:
            continue  # not disjoint

        adjacent = all(_is_adjacent(p, sib_periods, cand_grain) for p in cand_periods) if cand_periods else False
        if not adjacent:
            continue

        label = sib["template"].rsplit(".", 1)[-1]
        sib_period_str = ", ".join(_month_label(p) for p in sorted(sib_periods))
        cand_period_str = ", ".join(_month_label(p) for p in sorted(cand_periods))
        hyps.append({
            "basis": "complementary_coverage",
            "related_pattern_id": sib["pattern_id"],
            "evidence": (
                f"occupies the {label} row position; the {label} series covers "
                f"{sib_period_str} and is missing exactly this pattern's period ({cand_period_str})"
            ),
        })
    return hyps


# ---------------------------------------------------------------------------
# §2.3 — numeric_identity hypothesis
# ---------------------------------------------------------------------------

def _matches(value: float, target: float) -> Optional[str]:
    if abs(value - target) <= _EXACT_TOL:
        return "exact"
    if abs(value - target) <= _CASH_ROUNDING_TOL:
        return "cash_rounding"
    return None


def numeric_hypotheses(candidate: dict, all_patterns: list[dict], records_by_id: dict,
                        *, min_instances: int = _DEFAULT_MIN_INSTANCES) -> list[dict]:
    cand_members = _member_values(candidate, records_by_id)
    cand_grain = candidate.get("dims_coverage", {}).get("grain")
    hyps = []

    for other in all_patterns:
        if other["pattern_id"] == candidate["pattern_id"]:
            continue
        if is_junk(other["template"]):
            continue

        other_members = _member_values(other, records_by_id)
        other_by_period: dict[Optional[str], list[float]] = {}
        for mid, v in other_members:
            if v is None:
                continue
            period = records_by_id[mid]["dims"].get("period")
            key = period[:7] if (period and cand_grain == "month" and len(period) > 7) else period
            other_by_period.setdefault(key, []).append(v)

        instance_matches: list[str] = []
        contradiction = False
        for mid, v in cand_members:
            if v is None:
                continue
            period = records_by_id[mid]["dims"].get("period")
            key = period[:7] if (period and cand_grain == "month" and len(period) > 7) else period

            found_tol = None
            for ov in other_by_period.get(key, []):
                tol = _matches(v, ov)
                if tol:
                    found_tol = tol
                    break
            if found_tol is None and key in other_by_period:
                group_sum = sum(other_by_period[key])
                found_tol = _matches(v, group_sum)
            if found_tol is None and None in other_by_period:
                for ov in other_by_period[None]:
                    tol = _matches(v, ov)
                    if tol:
                        found_tol = tol
                        break

            if found_tol:
                instance_matches.append(found_tol)
            else:
                contradiction = True

        if contradiction or not instance_matches:
            continue

        tol_label = "exact" if all(t == "exact" for t in instance_matches) else "cash_rounding"
        period_desc = _month_label(_periods(candidate, records_by_id).pop()) if _periods(candidate, records_by_id) else "this period"
        readable = " ".join(other["template"].replace("{period}.", "").split("."))
        file_stem = other["source_file_name"].rsplit(".", 1)[0]
        hyps.append({
            "basis": "numeric_identity",
            "related_pattern_id": other["pattern_id"],
            "evidence": (
                f"member value equals the {period_desc} sum of the {readable} column "
                f"({file_stem}), {tol_label}; {len(instance_matches)}/{len(cand_members)} "
                f"instances, no contradiction"
            ),
        })

    return hyps


# ---------------------------------------------------------------------------
# §2.4 — assemble + confidence
# ---------------------------------------------------------------------------

def _bases_agree(hyps: list[dict]) -> bool:
    structural = [h for h in hyps if h["basis"] == "complementary_coverage"]
    numeric = [h for h in hyps if h["basis"] == "numeric_identity"]
    for s in structural:
        s_label = s["related_pattern_id"]
        s_tokens = _tokens(s["evidence"])
        for n in numeric:
            if _tokens(n["evidence"]) & s_tokens:
                return True
    return False


def _confidence(hyps: list[dict], min_instances: int) -> str:
    numeric = [h for h in hyps if h["basis"] == "numeric_identity"]
    for h in numeric:
        if "/" in h["evidence"]:
            frac = h["evidence"].split(";")[-2] if h["evidence"].count(";") >= 2 else ""
        m = re.search(r"(\d+)/(\d+) instances", h["evidence"])
        if m and int(m.group(1)) >= min_instances:
            return "high"
    if _bases_agree(hyps):
        return "high"
    return "medium"


def build_hints(folded_shape: dict, case_all_transactions: dict,
                 *, min_instances: int = _DEFAULT_MIN_INSTANCES) -> dict:
    patterns = folded_shape["patterns"]
    records_by_id = {r["transaction_id"]: r for r in case_all_transactions["records"]}

    by_file_tab: dict[tuple[str, str], list[dict]] = {}
    for p in patterns:
        by_file_tab.setdefault((p["source_file_name"], p["source_tab"]), []).append(p)

    hints = []
    unhinted = []
    for p in patterns:
        member_records = [records_by_id[m] for m in p["member_ids"] if m in records_by_id]
        signals = junk_signals(p["template"], member_records)
        if not signals:
            continue

        tab_patterns = by_file_tab[(p["source_file_name"], p["source_tab"])]
        structural = complementary_hypotheses(p, tab_patterns, records_by_id)
        numeric = numeric_hypotheses(p, patterns, records_by_id, min_instances=min_instances)
        all_hyps = structural + numeric

        if not all_hyps:
            unhinted.append({"pattern_id": p["pattern_id"], "reason": "junk signals present, no hypothesis survived"})
            continue

        hints.append({
            "pattern_id": p["pattern_id"],
            "template": p["template"],
            "junk_signals": signals,
            "hypotheses": all_hyps,
            "confidence": _confidence(all_hyps, min_instances),
        })

    return {"hints": hints, "unhinted": unhinted}
