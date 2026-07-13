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
