// Types for the NEW p3-recon session routes (/cases/{id}/recon/*),
// mirroring backend/contracts/*.py. Kept separate from lib/types.ts's
// existing p3 (categorization) / p4 (reconciliation) types, which describe
// the OLD pre-flip pipeline's shapes (now served from /recon-legacy/*).

export interface PlanStatusEntry {
  family: string;
  status:
    | "proposed"
    | "tied"
    | "tied_with_open_exception"
    | "waived"
    | "missing_document"
    | "open_exception";
  proposal?: string;
  confirmed_at?: string | null;
  exception?: { days: string[]; question_id: string; client_followup_pending: boolean };
  note?: string;
}

export interface PendingQuestion {
  question_id: string;
  text: string;
  status: "open" | "answered" | "answered_partial" | "stale";
  origin?: string;
}

export interface FindingsSummary {
  warning: number;
  cosmetic: number;
  blocking: number;
  total: number;
}

export interface P3ReconSession {
  case_id: string;
  revision: number;
  phase: "profiling" | "planning" | "running" | "closed";
  started_at: string;
  closed_at: string | null;
  plan_status: Record<string, PlanStatusEntry>;
  confirmed: string[];
  rejected: string[];
  pending_questions: PendingQuestion[];
  findings_summary: FindingsSummary;
  wake_count: number;
  token: number | null;
}

export interface PlanEntry {
  id: string;
  family: string;
  source: string;
  counterpart: string | null;
  status: PlanStatusEntry["status"];
  note?: string;
  rationale?: string;
}

export interface P3ReconPlan {
  revision: number;
  approved_at: string | null;
  approved_by: string | null;
  entries: PlanEntry[];
}

export interface DayGridRow {
  day: string;
  lhs: number | null;
  rhs: number | null;
}

export interface TieOutcome {
  proposal_id: string;
  attempt: number;
  verdict: string;
  match?: string;
  lhs_sum?: number;
  rhs_sum?: number;
  residuals?: { day: string; diff: number }[];
  explained?: { day: string; diff: number; explained_by: string }[];
  narrative?: string;
  cell_refs?: { lhs: string[]; rhs: string[] };
  day_grid?: DayGridRow[];
  scoped_question?: string;
  question?: string;
  partial_call_log?: Record<string, unknown>;
}

export interface TieDispatch {
  // "<file-abbrev>!<sheet name>" per side, e.g. ["SS!Sheet1", "CIH!CASH
  // COLLECTION"] — byte-for-byte what the tie worker was actually pointed
  // at (verified against cases/chua-a-2026-02/p3/session-0/work/tie/tie-001/a1/1_dispatch.json).
  sheets?: string[];
  guidance?: string;
  objective?: string;
  context?: { case_map?: { files?: string[] } };
  [key: string]: unknown;
}

export interface P3ReconTie {
  proposal_id: string;
  attempt: string;
  outcome: TieOutcome;
  dispatch: TieDispatch;
  attempts: string[];
}

export interface Finding {
  seq: number;
  ts: string;
  type: string;
  source?: string;
  file?: string;
  cell?: string;
  defect_class?: string;
  severity?: "blocking" | "warning" | "cosmetic";
  status?: string;
  detail_text?: string;
  dedup_key?: string[];
}

export interface P3ReconFollowups {
  escalations: PendingQuestion[];
  missing_documents: PlanEntry[];
  open_exceptions: (PlanStatusEntry & { plan_id: string })[];
  findings: Finding[];
  token: number | null;
}

export interface ChatRow {
  row?: string;
  ts: string;
  speaker?: string;
  text?: string;
  event_id?: string;
  /** server-side: event durably in inbox.jsonl but no turns.jsonl row yet */
  pending?: boolean;
  /** client-side only: optimistic echo, POST not yet confirmed by a poll */
  _pending?: boolean;
  [key: string]: unknown;
}
