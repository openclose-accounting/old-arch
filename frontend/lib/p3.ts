// Pure helpers over the Join 1 pattern list — filtering, sorting, and the
// Screen 2c sibling-grouping heuristic. All client-side reshapes of data
// already fetched from GET /cases/{id}/patterns (client-design.md's "few
// joins, many views" rule — no new backend concept for any of this).
import type { DimsCoverage, PatternRow } from "./types";
import type { QueryParams } from "./url";

export function caseWideCounts(patterns: PatternRow[]) {
  return {
    patternCount: patterns.length,
    leafCount: patterns.reduce((sum, p) => sum + p.leaf_count, 0),
    clean: patterns.filter((p) => p.status_dots.includes("clean")).length,
    skip: patterns.filter((p) => p.bucket === "skipped").length,
    flagged: patterns.filter((p) => p.bucket === "flagged").length,
    hinted: patterns.filter((p) => p.hinted).length,
  };
}

// mirrors backend/client-api/clientapi/api.py's get_patterns filter semantics,
// applied client-side so the Pattern Board and its summary bar share one fetch
export function applyPatternFilters(patterns: PatternRow[], params: QueryParams): PatternRow[] {
  let rows = patterns;

  const file = params.file;
  if (file) rows = rows.filter((r) => r.source_file_name === file);

  const statuses = (params.status ?? "").split(",").filter(Boolean);
  if (statuses.length > 0) rows = rows.filter((r) => statuses.includes(r.bucket));

  // not a Pattern Board UI control — only reachable via the Coverage
  // Board's p4→p3 cross-tab deep link (p4-spec §Screen R4: "unusable
  // p3_flag rows deep-link to the Categorization tab pre-filtered to that
  // flag_type")
  if (params.flag_type) rows = rows.filter((r) => r.flag_type === params.flag_type);

  if (params.hinted === "yes") rows = rows.filter((r) => r.hinted);
  if (params.hinted === "no") rows = rows.filter((r) => !r.hinted);

  if (params.has_suggestion === "yes") rows = rows.filter((r) => r.has_suggestion);
  if (params.has_suggestion === "no") rows = rows.filter((r) => !r.has_suggestion);

  const measure = params.measure;
  if (measure) {
    const needle = measure.toLowerCase();
    rows = rows.filter((r) => r.measure?.toLowerCase().includes(needle));
  }

  const q = params.q;
  if (q) {
    const needle = q.toLowerCase();
    rows = rows.filter(
      (r) =>
        r.template.toLowerCase().includes(needle) ||
        r.pattern_id.toLowerCase().includes(needle) ||
        (r.samples ?? []).some((s) => s.toLowerCase().includes(needle)),
    );
  }

  return rows;
}

const BUCKET_RANK: Record<string, number> = { flagged: 0, skipped: 1, assigned: 2 };

// p3-spec §Screen 1: flagged-first, then hinted, then leaf_count desc
export function sortPatterns(patterns: PatternRow[]): PatternRow[] {
  return [...patterns].sort((a, b) => {
    const bucketDiff = BUCKET_RANK[a.bucket] - BUCKET_RANK[b.bucket];
    if (bucketDiff !== 0) return bucketDiff;
    if (a.hinted !== b.hinted) return a.hinted ? -1 : 1;
    return b.leaf_count - a.leaf_count;
  });
}

function dimsKeyExceptPeriod(dims: DimsCoverage | null): string {
  if (!dims) return "";
  return `${dims.grain}|${dims.outlet ?? ""}`;
}

// Screen 2c's selection rule: patterns sharing source_file_name + source_tab
// + dims_coverage except the period dim — a structural check over fields
// p2a2 already emits, not a new concept. Falls back to null (Screen 2's
// plain panel) when fewer than 2 patterns share the shape.
export function findSiblingGroup(patterns: PatternRow[], patternId: string): PatternRow[] | null {
  const target = patterns.find((p) => p.pattern_id === patternId);
  if (!target) return null;
  const key = dimsKeyExceptPeriod(target.dims_coverage);
  const siblings = patterns.filter(
    (p) =>
      p.source_file_name === target.source_file_name &&
      p.source_tab === target.source_tab &&
      dimsKeyExceptPeriod(p.dims_coverage) === key,
  );
  return siblings.length >= 2 ? siblings : null;
}

export function siblingGroupFor(patterns: PatternRow[], fileName: string, tab: string): PatternRow[] {
  const inFileTab = patterns.filter((p) => p.source_file_name === fileName && p.source_tab === tab);
  if (inFileTab.length === 0) return [];
  const key = dimsKeyExceptPeriod(inFileTab[0].dims_coverage);
  return inFileTab.filter((p) => dimsKeyExceptPeriod(p.dims_coverage) === key);
}
