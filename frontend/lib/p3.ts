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

// Screen 2c's grid demos a source_file_name+source_tab, full stop — it is
// NOT a per-pattern/per-click view, and must return the exact same columns
// for the same file+tab no matter which pattern was clicked to open or
// highlight it (Data List selection only ever drives visual highlighting,
// never which columns the grid shows). A single tab can hold multiple
// disjoint dims-coverage groups sharing source_file_name+source_tab (e.g. a
// day-grain report block alongside an unrelated "uncaptured cells"
// singleton, or a smaller side-table) — anchoring the grid on whichever
// pattern happened to be clicked last silently reshaped or collapsed it
// every time a different template was selected. Picking the LARGEST
// dims-coverage group deterministically avoids that: the grid always shows
// this file+tab's main table, and a clicked pattern outside it simply gets
// no highlight rather than swapping out the whole grid.
export function mainSiblingGroup(patterns: PatternRow[], fileName: string, tab: string): PatternRow[] {
  const inFileTab = patterns.filter((p) => p.source_file_name === fileName && p.source_tab === tab);
  const groups = new Map<string, PatternRow[]>();
  for (const p of inFileTab) {
    const key = dimsKeyExceptPeriod(p.dims_coverage);
    const group = groups.get(key);
    if (group) group.push(p);
    else groups.set(key, [p]);
  }
  let best: PatternRow[] = [];
  for (const group of groups.values()) {
    if (group.length > best.length) best = group;
  }
  return best;
}

// Source File Demo is a permanent fixture next to Data List, not a pop-up
// you open/close — it always needs a file+tab to show, even before any
// template has been clicked. Falls back to the first pattern's file+tab
// (stable given a stable `patterns` order) when nothing's been selected yet.
export function defaultFileTab(patterns: PatternRow[]): { fileName: string; tab: string } | null {
  const first = patterns[0];
  return first ? { fileName: first.source_file_name, tab: first.source_tab } : null;
}
