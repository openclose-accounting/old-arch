"""④ fold — template substitution.

`template` = `source_infile_path` with the segment at `dim_segment_index`
replaced by `{period}` (null index -> path verbatim, i.e. identity fold).
Group by `(source_file_name, source_tab, template)`; `pattern_id` is a
stable short hash of that group key. `member_ids` partitions the case's
transaction_ids by construction — every record contributes to exactly one
group (p2a2-spec.md §4 invariant).
"""

from __future__ import annotations

from .ids import pattern_id as _pattern_id
from .models import Pattern
from .records import _escape_segment

_PLACEHOLDER = "{period}"


def _template_for(record) -> str:
    if record.dim_segment_index is None:
        return record.source_infile_path
    segments = list(record.path_segments)
    segments[record.dim_segment_index] = _PLACEHOLDER
    # keep the same escaping records.py used, so a template is directly
    # comparable to source_infile_path with one segment swapped
    return ".".join(_escape_segment(s) if s != _PLACEHOLDER else s for s in segments)


def fold(records: list) -> dict:
    groups: dict[tuple, list] = {}
    for rec in records:
        template = _template_for(rec)
        key = (rec.source_file_name, rec.source_tab, template)
        groups.setdefault(key, []).append(rec)

    patterns = []
    singletons = 0
    for (file_name, tab, template), members in groups.items():
        pid = _pattern_id(file_name, tab, template)
        periods = [m.dims["period"] for m in members if m.dims["period"] is not None]
        grains = [m.dims["grain"] for m in members if m.dims["grain"] is not None]
        outlets = {m.dims["outlet"] for m in members}
        dims_coverage = {
            "grain": grains[0] if grains else None,
            "period_min": min(periods) if periods else None,
            "period_max": max(periods) if periods else None,
            "outlet": outlets.pop() if len(outlets) == 1 else None,
        }
        if len(members) == 1:
            singletons += 1
        patterns.append(Pattern(
            pattern_id=pid,
            source_file_name=file_name,
            source_tab=tab,
            template=template,
            leaf_count=len(members),
            dims_coverage=dims_coverage,
            member_ids=[m.transaction_id for m in members],
            samples=[m.source_infile_path for m in members[:2]],
        ))

    stats = {
        "patterns": len(patterns),
        "leaves_covered": sum(p.leaf_count for p in patterns),
        "singletons": singletons,
    }
    return {"patterns": patterns, "stats": stats}
