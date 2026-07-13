// Pure helpers over the tie join — filtering and sort, mirroring lib/p3.ts.
import type { ExceptionRow, TieRow, UnmatchedMeasure } from "./types";
import type { QueryParams } from "./url";

const STATUS_RANK: Record<string, number> = { rejected: 0, insufficient: 1, confirmed: 2 };

// p4-spec §Screen R1: rejected first, then insufficient, then confirmed —
// the broken thing is the reason you opened the tab.
export function sortTies(ties: TieRow[]): TieRow[] {
  return [...ties].sort((a, b) => {
    const rankA = STATUS_RANK[a.status ?? ""] ?? 3;
    const rankB = STATUS_RANK[b.status ?? ""] ?? 3;
    return rankA - rankB;
  });
}

export function applyTieFilters(ties: TieRow[], params: QueryParams): TieRow[] {
  let rows = ties;

  const statuses = (params.tie_status ?? "").split(",").filter(Boolean);
  if (statuses.length > 0) rows = rows.filter((t) => t.status && statuses.includes(t.status));

  if (params.tie_type) rows = rows.filter((t) => t.tie_type === params.tie_type);

  if (params.tie_file) {
    const file = params.tie_file;
    rows = rows.filter((t) => t.lhs.source_file_name === file || t.rhs.source_file_name === file);
  }

  if (params.has_exceptions === "yes") rows = rows.filter((t) => t.exception_count > 0);
  if (params.has_exceptions === "no") rows = rows.filter((t) => t.exception_count === 0);

  return rows;
}

// p4-spec §Screen R1: "<lhs measures> in <lhs file> should equal <rhs
// measures> in <rhs file>, per <align_on>" — client-side reshape of fields
// already fetched, no new backend field.
export function whatItChecks(tie: TieRow): string {
  const lhs = tie.lhs.measures.join(" + ");
  const rhs = tie.rhs.measures.join(" + ");
  return `${lhs} in ${tie.lhs.source_file_name} should equal ${rhs} in ${tie.rhs.source_file_name}, per ${tie.align_on.join("/")}`;
}

// --- Screen R3: Exceptions & Client Questions ---

export function prettyDims(dims: Record<string, string | null>): string {
  return Object.values(dims).filter(Boolean).join("/");
}

// p4-spec §Screen R3: "the 'what' line is composed, not copied" — never the
// raw dict-repr the pipeline's own generated text sometimes carries (that's
// exactly the unpolished_client_question failure mode, phase ⑦'s job to
// flag, not the UI's job to silently patch by re-parsing LLM strings).
export function whatHappened(exc: ExceptionRow): string {
  const dims = prettyDims(exc.dims);
  const oneSided = exc.lhs_facts.length === 0 || exc.rhs_facts.length === 0;

  if (oneSided) {
    const presentSide = exc.lhs_facts.length > 0 ? "lhs" : "rhs";
    const facts = presentSide === "lhs" ? exc.lhs_facts : exc.rhs_facts;
    const missingSide = presentSide === "lhs" ? "rhs" : "lhs";
    if (facts.length === 0) {
      return `one_sided at ${dims} — neither side resolved to a fact`;
    }
    const total = facts.reduce((sum, f) => sum + (f.value ?? 0), 0);
    return `one_sided — ${total.toLocaleString(undefined, { minimumFractionDigits: 2 })} recorded on the ${presentSide} side at ${dims}, no ${missingSide} counterpart found`;
  }

  return `mismatch — diff ${exc.diff !== null ? exc.diff.toFixed(2) : "?"} at ${dims}`;
}

// --- Screen R4: Coverage Board ---

// "the same measure exists in N files" escalation note — a mis-pairing the
// planner *could* have made but didn't propose, worth a second look.
export function measureFileCounts(unmatched: UnmatchedMeasure[]): Map<string, string[]> {
  const byMeasure = new Map<string, string[]>();
  for (const u of unmatched) {
    const files = byMeasure.get(u.measure) ?? [];
    if (!files.includes(u.source_file_name)) files.push(u.source_file_name);
    byMeasure.set(u.measure, files);
  }
  return byMeasure;
}
