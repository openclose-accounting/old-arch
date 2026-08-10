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
  session_turns: number | null;
  lhs_facts: ResolvedFact[];
  rhs_facts: ResolvedFact[];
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

// --- Phase ⑤: Transaction Journey (Join 4) ---

export interface P1RowHit {
  matched: boolean;
  table_title: string | null;
  row_key: string | null;
  label: string | null;
  value: number | null;
  value_formatted: string | null;
  source_cell: string | null;
  captured_labels: string[];
}

export interface P1Stage {
  ref: string;
  row: P1RowHit | null;
}

export interface P2a2RecordStage {
  transaction_id: string;
  source_file_name: string;
  source_tab: string;
  source_infile_path: string;
  dims?: Record<string, string | null>;
  dim_segment_index?: number;
  dim_flags?: string[];
  value?: number;
  value_formatted?: string | null;
  source_cell?: string | null;
}

export interface GraphHit {
  role: "parent" | "child";
  source_file_name: string;
  children?: string[];
  parent?: string;
  op: string;
}

export interface JourneyTieHit {
  tie_id: string;
  side: "lhs" | "rhs";
  tie_type: TieType;
  status: TieStatus | null;
  checked: number;
  matched: number;
}

export interface JourneyExceptionHit extends ExceptionRow {
  side: "lhs" | "rhs";
}

export interface JourneyMeasureInfo {
  status: "assigned" | "suggested" | "unassigned";
  measure: string | null;
  kind?: string | null;
  normal_side?: string | null;
  pattern_count?: number;
  leaf_count?: number;
  patterns?: string[];
  value_sum?: number;
}

export interface Journey {
  transaction_id: string;
  current: TransactionRecord;
  pattern: PatternRow | null;
  measure: JourneyMeasureInfo;
  p1: P1Stage | null;
  p2a2_identity: P2a2RecordStage | null;
  p2a2_dims: P2a2RecordStage | null;
  p2a2_value: P2a2RecordStage | null;
  graph_hits: GraphHit[];
  graph_summary: { edge_count: number } | null;
  ties: JourneyTieHit[];
  exceptions: JourneyExceptionHit[];
  token: Token;
}

// --- Phase ⑦: findings feed (audit-ui-shared.md §Findings Feed) ---

export type FindingSeverity = "high" | "medium" | "info";
export type FindingPhase = "p3" | "p4";

export interface Finding {
  finding_id: string;
  phase: FindingPhase;
  kind: string;
  severity: FindingSeverity;
  title: string;
  description: string;
  refs: {
    files: string[];
    pattern_ids: string[];
    tie_ids: string[];
    transaction_ids: string[];
  };
  for_agent: {
    read: string[];
    suspect_code: string[];
  };
  suggested_action: string;
}

export interface FindingsSummary {
  counts: Record<FindingPhase, Record<FindingSeverity, number>>;
  total: number;
  generated_at: string | null;
  source_mtimes: Token;
}

export interface FindingsResponse {
  summary: FindingsSummary;
  p3_findings: Finding[];
  p4_findings: Finding[];
  findings: Finding[];
  token: Token;
}

// --- Files (docs/frontend/specs.md) — case file listing + p1 demo grid ---

export interface CaseFileRow {
  file: string;
  outlet: string | null;
  prepped: boolean;
}

export interface CaseFilesResponse {
  files: CaseFileRow[];
  token: Token;
}

export interface FileDemoCell {
  value: number | string | null;
  value_formatted: string | null;
  source_cell: string | null;
}

export interface FileDemoRow {
  key: string | null;
  cells: Record<string, FileDemoCell>;
}

export interface FileDemoTable {
  table_title: string | null;
  columns: string[];
  rows: FileDemoRow[];
}

export interface FileDemoSheet {
  sheet: string | null;
  tables: FileDemoTable[];
}

export interface FileDemoResponse {
  file: string;
  sheets: FileDemoSheet[];
  token: Token;
}

// --- Phase ⑧: Bug Board (p3 spec §Bug Board, refs generalized) ---

export type BugCategory =
  | "wrong_measure"
  | "missing_registry_measure"
  | "bad_hint"
  | "bad_suggestion"
  | "structural"
  | "wrong_pairing"
  | "catalogue_gap"
  | "extraction_gap"
  | "other";

export type BugStatus = "open" | "closed";

export interface BugRefs {
  pattern_id?: string;
  tie_id?: string;
  exception_id?: string;
}

export interface Bug {
  bug_id: string;
  refs: BugRefs;
  category: BugCategory;
  title: string;
  description: string;
  // frozen board-row copies keyed by ref kind, plus taken_at
  snapshot: Record<string, unknown>;
  status: BugStatus;
  created_by: string;
  created_at: string;
  exported_at: string | null;
}

export interface BugsResponse {
  case_id: string;
  bugs: Bug[];
  categories: BugCategory[];
}

export interface BugExportResponse {
  markdown: string;
  path: string;
  bug_ids: string[];
}

// --- onboarding -----------------------------------------------------------
// Mirrors backend/store/onboarding.py's `onboarding_status()`.
//
// `absent` is a normal answer, not an error: it describes a Clerk user who has
// signed up but not finished the wizard, and the root route branches on it.

export type OnboardingStatusKind = "absent" | "provisioning" | "ready" | "failed";

export interface OnboardingStatus {
  status: OnboardingStatusKind;
  organization_id: string | null;
  name?: string;
  schema_version?: string | null;
  // the last provisioning step reported — 1..5, see routing.md § Onboarding
  step?: number | null;
  message?: string | null;
  // set only when status is "failed"
  detail?: string | null;
}
