// Mirrors backend/client-api/clientapi/api.py response shapes.

export type Token = Array<[string, number]>;

export interface CasesResponse {
  cases: string[];
}

export interface FreshnessResponse {
  token: Token;
}

export interface CaseSummaryFileRow {
  source_file_name: string;
  record_count: number;
  assigned_pct: number;
  low_assignment: boolean;
}

export interface CaseSummary {
  records: number;
  files: number;
  review_complete: boolean | null;
  assigned: { count: number; pct: number };
  flagged: { count: number; pct: number; by_type: Record<string, number> };
  skipped: { count: number; pct: number };
  by_file: CaseSummaryFileRow[];
  token: Token;
}

export interface StatusSplitBucketRow {
  pattern_id: string;
  template: string;
  source_file_name: string;
  source_tab: string;
  leaf_count: number;
  hinted: boolean;
  decided_by: string | null;
  has_suggestion: boolean;
  measure?: string;
  flag_type?: string;
  flag_description?: string;
}

export interface StatusSplitResponse {
  summary: {
    counts: { assigned: number; flagged: number; skipped: number };
    source_mtimes: Token;
  };
  assigned: StatusSplitBucketRow[];
  flagged: StatusSplitBucketRow[];
  skipped: StatusSplitBucketRow[];
}

// --- Phase ③: p3 boards ---

export type Bucket = "assigned" | "flagged" | "skipped";
export type StatusDot = "hinted" | "flagged" | "skip" | "clean" | "suggested";

export interface DimsCoverage {
  grain: string;
  period_min: string;
  period_max: string;
  outlet: string | null;
}

export interface PatternHypothesis {
  basis: string;
  related_pattern_id: string;
  evidence: string;
}

export interface PatternHint {
  pattern_id: string;
  template: string;
  junk_signals: string[];
  hypotheses: PatternHypothesis[];
  confidence: string;
}

export interface SuggestionEvidenceRow {
  member_path: string;
  value: number;
  matched: string;
  diff: number;
}

export interface PatternSuggestion {
  pattern_id: string;
  template: string;
  suggested_measure: string;
  confidence: string;
  evidence: SuggestionEvidenceRow[];
  status?: "proposed" | "accepted" | "rejected";
}

export interface PatternRow {
  pattern_id: string;
  template: string;
  source_file_name: string;
  source_tab: string;
  leaf_count: number;
  dims_coverage: DimsCoverage | null;
  member_ids: string[];
  samples: string[] | null;
  measure: string | null;
  flag_type: string | null;
  flag_description: string | null;
  decided_by: string | null;
  hinted: boolean;
  bucket: Bucket;
  has_suggestion: boolean;
  status_dots: StatusDot[];
  hint?: PatternHint;
  suggestion?: PatternSuggestion;
}

export interface PatternsResponse {
  patterns: PatternRow[];
  token: Token;
}

export interface EditLogEntry {
  by: string;
  at: string;
  action: string;
}

export interface TransactionRecord {
  transaction_id: string;
  source_file_name: string;
  source_tab: string;
  source_infile_path: string;
  dims: Record<string, string | null>;
  dim_segment_index: number;
  dim_flags: string[];
  value: number;
  value_formatted: string | null;
  source_cell: string | null;
  number_format: string | null;
  measure: string | null;
  pattern_id: string;
  flag_type: string | null;
  flag_description: string | null;
  note: string | null;
  edit_log: EditLogEntry[];
  created_at: string;
  updated_at: string;
  usable?: boolean;
  unusable_reason?: string | null;
  in_period?: boolean;
  node_role?: string;
}

export interface PatternDetail extends PatternRow {
  member_leaves: TransactionRecord[];
  token: Token;
}

export interface MeasureRow {
  measure: string;
  pattern_count: number;
  leaf_count: number;
  patterns: string[];
  kind: string | null;
  normal_side: string | null;
  value_sum?: number;
}

export interface PinnedRow {
  status: "flagged" | "skipped";
  leaf_count: number;
}

export interface MeasuresResponse {
  measures: MeasureRow[];
  pinned: PinnedRow[];
  token: Token;
}

// --- Phase ④: p4 recon (Join 3) ---

export type TieStatus = "confirmed" | "rejected" | "insufficient";
export type TieType =
  | "completeness"
  | "cash_custody"
  | "balance_roll"
  | "banking"
  | "settlement"
  | "aggregation";
export type InstanceStatus = "match" | "within_tolerance" | "mismatch" | "one_sided";

export interface TieSide {
  source_file_name: string;
  measures: string[];
  agg: string | null;
  period_shift_days: number;
}

export interface UnmatchedMeasure {
  source_file_name: string;
  measure: string;
  reason: string;
}

export interface ResolvedFact {
  transaction_id: string;
  source_infile_path: string;
  value: number | null;
}

export interface TieInstanceResult {
  dims: Record<string, string | null>;
  lhs_value: number | null;
  rhs_value: number | null;
  diff: number | null;
  status: InstanceStatus;
  explained_by: string | null;
  lhs_ids: string[];
  rhs_ids: string[];
  lag_offset: number;
  lhs_facts?: ResolvedFact[];
  rhs_facts?: ResolvedFact[];
}

export interface TieRow {
  tie_id: string;
  tie_type: TieType;
  lhs: TieSide;
  rhs: TieSide;
  align_on: string[];
  tolerance: { policy: string };
  rationale: string;
  status: TieStatus | null;
  checked: number;
  matched: number;
  within_tolerance: number;
  mismatched: number;
  one_sided: number;
  score: number;
  retry: string | null;
  exception_count: number;
}

export interface TiesResponse {
  ties: TieRow[];
  unmatched_measures: UnmatchedMeasure[];
  rejected_at_validation: unknown[];
  token: Token;
}

export interface TieDetail extends TieRow {
  instances: TieInstanceResult[];
  tolerance_label: string | null;
  exceptions: ExceptionRow[];
  token: Token;
}

export interface DetectorHit {
  detector: string;
  confidence: string;
  evidence: string;
}

export interface ExceptionRow {
  exception_id: string;
  tie_id: string;
  dims: Record<string, string | null>;
  diff: number | null;
  isolated_to: { lhs_ids: string[]; rhs_ids: string[] };
  detector_hits: DetectorHit[];
  status: string;
  cluster_id: string | null;
  resolution: "explained" | null;
  flag_type: string | null;
  flag_description: string | null;
  client_question: string | null;
  evidence: string[];
  cluster_signature: string | null;
  session_id: string | null;
  session_status: string | null;
}

export interface ExceptionsResponse {
  exceptions: ExceptionRow[];
  current_session_ids: string[];
  token: Token;
}

export interface ReconSummary {
  status: string | null;
  facts: {
    total: number;
    unusable: number;
    unusable_by_reason: Record<string, number>;
    out_of_period: number;
    reconcilable: number;
    reconcilable_pct: number;
  };
  ties: { confirmed: number; rejected: number; insufficient: number };
  instances: { matched: number; within_tolerance: number; mismatched: number; rejected_mismatched: number };
  exceptions: { needs_human: number; auto_explained: number };
  coverage: {
    unmatched_measures: number;
    unplaced_aggregates: number;
    empty_graphs: number;
    total_graphs: number;
  };
  token: Token;
}

export interface CoverageResponse {
  unmatched_measures: UnmatchedMeasure[];
  unplaced_by_file: { source_file_name: string; count: number }[];
  unusable_by_reason: Record<string, number>;
  out_of_period: number;
  insufficient_tie_ids: string[];
  token: Token;
}

export interface SessionDetail {
  session_id: string;
  report: Record<string, unknown> | null;
  transcript: unknown[] | null;
  dispatch: Record<string, unknown> | null;
}
