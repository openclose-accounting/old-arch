// Mirrors the backend's response shapes.
//
// The source of truth for every shape here is `notes/table2.md` — these are the
// wire projections of those tables and views, not a second model. When a shape
// here and a column there disagree, table2.md wins.
//
// Superseded shapes (p3 categorization, p4 tie-board, the disk-backed p3recon
// session) live in `archive/frontend/lib/`.

// --- shared -----------------------------------------------------------------

/** `{ref_type, ref_id}` — `assembler.md`'s Reference. Everything the agent points
 *  at travels as one of these; the UI resolves it, never a copy of the record. */
export interface Reference {
  ref_type: RefType;
  ref_id: string;
}

// `transaction-group` -> `file-relationship` (T13): the value pipeline
// removed `transaction_group` outright; a task's `produced[]` and a
// `match_review` question's `blocks[]` both name a relationship instead.
export type RefType =
  | "recon" | "recon-plan" | "transaction" | "file-relationship"
  | "working-note" | "append-note" | "defect" | "file" | "column" | "cell"
  | "objective" | "gap" | "task" | "question" | "turn" | "reply"
  | "software-improvement" | "case";

export type EntityRef = string;

// --- dashboard --------------------------------------------------------------

export type CaseMode = "accounting" | "tax";

export interface CaseRow {
  case_id: string;
  // The label the user typed, distinct from the minted `case_id`. Render THIS; the id is
  // what history points at and is not meant to be read.
  name: string;
  mode: CaseMode;
  // Nullable, and both-or-neither: `case_metadata` dropped `not null` on the period, and
  // `/case/new` no longer collects it. Render sites must handle absence.
  period_start: string | null;
  period_end: string | null;
  created_at: string;
  overview: CaseOverview;
}

export interface CasesResponse {
  cases: CaseRow[];
}

/** The `case_overview` view. Counts only, computed on call — every non-zero
 *  count is a pointer to something worth fetching, a zero says don't bother. */
export interface CaseOverview {
  recons: { total: number; by_phase: Record<string, number> };
  files: { total: number; superseded: number; with_append_note: number };
  questions: { open: number; answered: number };
  append_notes: { total: number; corrections: number };
  software_defects: { total: number };
  transactions: { rows: number; with_append_note: number };
  prior_replies: number;
}

export interface CaseDetail {
  case_id: string;
  name: string;
  mode: CaseMode;
  /** The client this case is about. Nullable — cases written before this
   *  moved off a singleton organization-level row predate the columns. */
  entity_type: string | null;
  country: string | null;
  client_notes: string[];
  period_start: string | null;
  period_end: string | null;
  registry_version: string;
  overview: CaseOverview;
}

// --- files ------------------------------------------------------------------

/** `file_profiles`. `file_id` is `file-NNN`; `key` is the mnemonic it replaces. */
export interface CaseFileRow {
  file_id: string;
  key: string;
  filename: string;
  outlet: string | null;
  uploaded_at: string;
  superseded_by: string | null;
  sheets: string[];
  prepped: boolean;
}

/** What `POST /cases/:id/files` echoes back — the ids it minted, so the caller can
 *  kick extraction per file without re-listing. */
export interface UploadedFile {
  file_id: string;
  filename: string;
  byte_size: number;
}

export interface CaseFilesResponse {
  files: CaseFileRow[];
}

export interface FileDemoCell {
  value: string | number | null;
  value_formatted: string | null;
  source_cell: string | null;
}

export interface FileDemoRow {
  key: string;
  cells: Record<string, FileDemoCell>;
  /** The row label's OWN cell (p1's `ind_var_cell`) — e.g. "A684" for a row
   *  whose date/label lived in column A. Separate from `cells`, which only
   *  ever covers the VALUE columns; this is what lets the coordinate frame
   *  show a letter for the row-label column too, not just the value ones. */
  source_cell: string | null;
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
}

// --- sessions ---------------------------------------------------------------

export type SessionPhase = "active-last-24-hr" | "inactive" | "deleted";

/** `session_metadata`. A case has many; Bucket 4 is scoped to one. */
export interface SessionRow {
  session_id: string;
  title: string;
  phase: SessionPhase;
  created_at: string;
}

export interface SessionsResponse {
  sessions: SessionRow[];
}

// --- workspace: reconciliation ----------------------------------------------

export type ReconPhase =
  | "proposed" | "confirmed" | "tied" | "tied_with_open_exception"
  | "waived" | "missing_document" | "open_exception";

/** Computed per relationship (`reAct.md` § 9.7), never stored — `recon_verdict`. */
export type ReconVerdict =
  | "MATCHED" | "MATCHED_WITH_EXPLANATIONS" | "GENUINE_VARIANCE"
  | "PARKED" | "INVALID_OUTCOME";

/** `recon_plan`. `file_relationship_id` is nullable — a proposed plan can
 *  precede any relationship (T13, replacing the pre-value-recon `recon_id`). */
export interface ReconPlanRow {
  id: string;
  file_relationship_id: string | null;
  about: string;
  phase: ReconPhase;
}

/** DEMO-VIDEO BRANCH ONLY — the real API never sends this. One unmatched
 *  transaction, structured (not prose) so a card can show its own value
 *  rather than a formatted sentence. */
export interface UnmatchedItem {
  transaction_id: string;
  date: string;
  amount: number;
  description: string;
}

/** One row of the `file_relationship_report` view, verdict computed alongside
 *  it (T14, replacing the old `recon_data_report`-shaped `ReconRow`). */
export interface RelationshipRow {
  id: string;
  relationship_type: "value";
  about: string | null;
  lhs: string[];
  rhs: string[];
  phase: ReconPhase | null;
  runs: number;
  matched: number;
  unmatched: { lhs: number; rhs: number };
  /** DEMO-VIDEO BRANCH ONLY, optional — see `UnmatchedItem`. Revert alongside
   *  `lib/demo/mock-workspace.ts`. */
  unmatched_items?: { lhs: UnmatchedItem[]; rhs: UnmatchedItem[] };
  /** DEMO-VIDEO BRANCH ONLY, optional — dollar total tied out vs. dollar
   *  total possible on this relationship, shown alongside the transaction
   *  count. Revert alongside `lib/demo/mock-workspace.ts`. */
  value?: { matched: number; total: number };
  pending_review: number;
  verdict: ReconVerdict;
}

export interface MatchMember {
  transaction_id: string;
  side: "lhs" | "rhs";
}

export interface MatchGateCheck {
  check: string;
  result: "pass" | "fail" | "skipped" | "not_applicable" | "blocked";
  note?: string;
  errors?: string[];
}

export interface RelationshipRun {
  run: number;
  created_at: string;
  session_id: string;
  by_entity: EntityRef;
  batches: number;
  gate: { gate_function?: string; exit: string; exit_code?: number;
    checks: MatchGateCheck[] } | null;
}

/** `recon_data` — one match agent-recon or a human made, live or undone. */
export interface ReconMatch {
  id: string;
  file_relationship_id: string;
  status: "live" | "undone";
  reason: "exact" | "rounding" | "merge-split" | "fee" | "identical";
  arithmetic_done: { lhs_total: number; rhs_total: number; delta: number };
  evidence: Array<"amount" | "date" | "name" | "show-only">;
  confidence: "high" | "medium" | "low" | null;
  runner_up: { ids: string[]; why: string } | null;
  review: "pending" | "accepted" | null;
  run: number | null;
  created_at: string;
  by_entity: EntityRef;
  by_user_id: string | null;
  reviewed_by_user_id: string | null;
  members: MatchMember[];
}

export interface AmbiguousFlag {
  id: string;
  transaction_ids: string[];
  note: string;
  resolution: string | null;
  resolved: boolean;
  created_at: string;
  by_entity: EntityRef;
}

/** One `file_relationship` in full (T14) — files, params, every run with its
 *  gate, its live matches (the review card's data), and its computed verdict. */
export interface RelationshipDetail {
  id: string;
  relationship_type: "value";
  lhs: { file_id: string; sheets: string[] }[];
  rhs: { file_id: string; sheets: string[] }[];
  params: { columns: Record<string, Record<string, string | string[]>>; [k: string]: unknown };
  created_at: string;
  by_entity: EntityRef;
  by_user_id: string | null;
  runs: RelationshipRun[];
  matches: ReconMatch[];
  unmatched: { lhs: number; rhs: number };
  /** DEMO-VIDEO BRANCH ONLY, optional — the real API never sends this; the
   *  demo fixtures (`lib/demo/mock-workspace.ts`) do, so the sheet can list
   *  the unmatched lines (each linking to its transaction) instead of just
   *  their count. Revert alongside that file. */
  unmatched_items?: { lhs: UnmatchedItem[]; rhs: UnmatchedItem[] };
  /** DEMO-VIDEO BRANCH ONLY, optional — see `RelationshipRow.value`. Revert
   *  alongside `lib/demo/mock-workspace.ts`. */
  value?: { matched: number; total: number };
  ambiguous_flags: AmbiguousFlag[];
  verdict: ReconVerdict;
}

export interface WorkspaceResponse {
  plan: ReconPlanRow[];
  relationships: RelationshipRow[];
}

// --- workspace: questions & notes -------------------------------------------

export type QuestionStatus = "open" | "answered" | "withdrawn";

/** One `recon_plan` entry, verbatim — what `plan-approval-card.tsx` fetches
 *  per step to show the files on each side and the params. `proposal` is
 *  set while `phase === "proposed"` and null once approved
 *  (`file_relationship_id` takes over as the pointer). */
export interface ReconPlanEntry {
  id: string;
  file_relationship_id: string | null;
  about: string;
  phase: string;
  proposal: {
    relationship_type: "value";
    lhs: { file_id: string; sheets: string[] }[];
    rhs: { file_id: string; sheets: string[] }[];
    params: { columns: Record<string, Record<string, string | string[]>>; [k: string]: unknown };
  } | null;
}

/** The structured body of a `plan_approval` question: which `recon_plan`
 *  entries agent-recon intends to run, in order. Present on that kind and
 *  null on every other. `plan_id` is a `recon_plan` id (`plan-NN`) — this
 *  question exists before any `file_relationship` does (T5, D1). */
export interface ProposedPlan {
  summary: string;
  steps: { plan_id: string; about: string | null; why: string }[];
}

/** `questions`. Answering is a chat turn with `answers_question` set — never a
 *  mutation on this record. */
export interface QuestionRow {
  id: string;
  question: string;
  kind: "fact" | "decision" | "plan_approval" | "match_review";
  status: QuestionStatus;
  asked_at: string | null;
  blocks: Reference[];
  /** Non-null exactly when `kind === "plan_approval"`. */
  proposal: ProposedPlan | null;
  answer: {
    text: string;
    answered_at: string;
    by_entity: EntityRef;
    /** D4, R-66 — recorded, never inferred. Only meaningful on a
     *  `plan_approval` answer. */
    verdict?: "approved" | "amended";
  } | null;
}

export interface QuestionsResponse {
  questions: QuestionRow[];
}

export type AppendNoteType =
  | "question_queued" | "user_input" | "correction" | "general_note";

/** `append_note_accrued`. */
export interface AppendNoteRow {
  append_note_id: string;
  created_at: string;
  by_entity: EntityRef;
  appended_to: Reference[];
  type: AppendNoteType;
  message: string;
  status: "current" | "superseded-or-inaccurate";
}

// --- workspace: findings ----------------------------------------------------

/** The `orch_findings_log` view. `restates` is the previous seq for the same
 *  reference — factual only, no correctness claim: a later reading is not
 *  automatically the right one, and a contradiction between rounds is
 *  information. */
export interface FindingRow {
  seq: number;
  created_at: string;
  by_entity: EntityRef;
  source: string;
  ref_type: RefType;
  ref_id: string;
  headline: Record<string, unknown>;
  restates: number | null;
}

export interface FindingsResponse {
  findings: FindingRow[];
}

// --- chat -------------------------------------------------------------------

export type TurnType = "user" | "assistant" | "event";
export type TurnEvent = "plan_accept" | "user_answer" | "recon_accept" | "recon_reject";

/** `turns`, discriminated by `type` exactly as the table's own CHECK does. */
export interface TurnRow {
  turn_id: string;
  created_at: string;
  type: TurnType;
  by_entity: EntityRef;
  by_user_id: string | null;
  // type = 'user'
  text: string | null;
  answers_question: string | null;
  // type = 'assistant' — a Reference, never the prose
  reply_id: string | null;
  // type = 'event'
  event: TurnEvent | null;
}

/** `orch_submitTo_user`. `reply` is the fold of the streaming chunks, stored
 *  because the fold happens once, at close-out — and it is the fold the critic
 *  passed, so a closed reply must render this and not re-concatenate chunks. */
export interface ReplyRow {
  reply_id: string;
  created_at: string;
  answers_turn: string;
  reply: string;
  references: Reference[];
}

export interface ChatResponse {
  session_id: string;
  turns: TurnRow[];
  replies: Record<string, ReplyRow>;
  compaction: CompactionRow | null;
  /** Set while a reply is still streaming — render chunks, not `reply`. */
  streaming: StreamingReply | null;
  /** Set while the orchestrator is working the plan, before there is any
   *  reply to stream — `orch_state.orch_plan` for whichever thread is
   *  unclaimed right now. Null once that turn is handled. */
  progress: Progress | null;
  /** True from the moment a turn is posted until `handled_by` lands — a
   *  strictly WIDER window than `streaming`/`progress` being non-null (both
   *  stay null until the orchestrator's first round actually commits). Poll
   *  on THIS, not on the other two: polling on them leaves a gap right after
   *  posting where nothing is in flight yet by their definition, and once the
   *  client stops polling nothing tells it work has started. */
  working: boolean;
}

export interface StreamingReply {
  reply_id: string;
  chunks: Array<{ seq: number; text: string }>;
  done: boolean;
}

export interface Progress {
  gaps: Array<{ id: string; description: string; status: string }>;
  /** The live feed, oldest first — one entry per tool call (or reasoning note)
   *  as `loop.py` makes it, not folded once a round ends. `category` is
   *  `"think"` for reasoning text with no tool attached (`tool` is null then)
   *  and one of `"retrieve" | "plan" | "dispatch" | "ask" | "reply"`
   *  otherwise. */
  activity: Array<{ category: string; tool: string | null; description: string }>;
}

/** `chat_compaction` — marks where the verbatim tail begins. */
export interface CompactionRow {
  compaction_id: string;
  created_at: string;
  covers_turns: string[];
}

// --- transactions -----------------------------------------------------------

/** `case_all_transactions` — one SOURCE ROW of a table p1 mapped (`rows.py`),
 *  every column of it keyed by its header text. Replaces the old
 *  one-record-per-cell shape (`value`, `source_cell`, `dims`, `measure`). */
export interface TransactionRow {
  transaction_id: string;
  file_id: string;
  sheet: string;
  source_row: number;
  columns: Record<string, string | number | boolean | null>;
  // The spreadsheet cell (e.g. "B9") each `columns` entry came from, same
  // keys as `columns`. `{}` on a row extracted before this existed — the
  // Auto-Navigate cross-highlight (`transactions-list.tsx`) just has nothing
  // to send `file-demo-grid.tsx` for that row.
  cell_addrs: Record<string, string>;
  note: string | null;
}

export interface TransactionDetail extends TransactionRow {
  edit_log: unknown[];
  notes: AppendNoteRow[];
}

export interface TransactionsResponse {
  transactions: TransactionRow[];
}

// --- audit ------------------------------------------------------------------

/** The `audit_trail` view. `by_entity` and `by_user_id` travel together —
 *  reading one without the other turns every human action into an anonymous
 *  `human`, which is the question an audit trail exists to answer. */
export interface AuditRow {
  created_at: string;
  by_entity: EntityRef;
  by_user_id: string | null;
  ref_type: RefType;
  ref_id: string;
}

export interface AuditResponse {
  entries: AuditRow[];
}

// --- settings ---------------------------------------------------------------

/** `name` is control-plane routing metadata (`organizations.name`) — Clerk owns
 *  it, read-only here. Nothing else lives at the organization level: entity
 *  type / country / client notes are per-case now (`case/new`'s form), not
 *  organization-wide. */
export interface OrganizationSettings {
  organization_id: string;
  name: string;
}

export interface MemberRow {
  user_id: string;
  email: string | null;
  first_name: string | null;
  last_name: string | null;
  last_active_at: string | null;
}

export interface WorkspaceHealth {
  schema_version: string | null;
  db_status: string;
  region_id: string;
  provisioned_at: string | null;
}

export interface SettingsResponse {
  organization: OrganizationSettings;
  members: MemberRow[];
  health: WorkspaceHealth;
}

// --- onboarding -------------------------------------------------------------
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
  // "failed" only: whether "try again" can work. False when a retry would
  // stand a fresh, empty database in for one that went missing.
  retryable?: boolean;
}
