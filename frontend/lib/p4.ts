// Pure helpers over the tie join — filtering and sort, mirroring lib/p3.ts.
import type { TieRow } from "./types";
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
