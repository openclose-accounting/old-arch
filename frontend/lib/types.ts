// Mirrors the backend's response shapes.
//
// The database schema is `backend/store/schema/organization.sql` — these are the
// wire projections of those tables and views, not a second model. When a shape
// here and a column there disagree, the database schema wins.
//
// Earlier categorization, matching-board, and disk-backed session shapes are
// not part of the current API.

// --- shared -----------------------------------------------------------------

/** A reference identifies a record by its type and id. The agent sends these
 *  references; the UI fetches the record instead of copying it into the message. */
export interface Reference {
  ref_type: RefType;
  ref_id: string;
}

// Reconciliation tasks and match-review questions refer to a file relationship
// directly. They do not use the earlier transaction-group record.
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
  /** Spreadsheet or immutable document import. Historical rows may omit it. */
  source_type?: "spreadsheet" | "pdf";
  /** File-profile state; workflow-job queue state is stored separately. */
  processing_status?:
    | "uploaded"
    | "processing"
    | "imported"
    | "failed"
    | "failed_retryable"
    | "canceled";
  canonical_document_id?: string | null;
  /** Explicit Stackifier profile for a PDF; null means an older unclassified upload. */
  document_profile?: "bank_statement" | "invoice" | null;
  /** Optional review projection fields. Older file-list responses may omit them. */
  review_status?: "unreviewed" | "needs_review" | "accepted" | "rejected" | string;
  unresolved_count?: number | null;
}

/** What `POST /cases/:id/files` echoes back — the ids it minted, so the caller can
 *  kick extraction per file without re-listing. */
export interface UploadedFile {
  file_id: string;
  filename: string;
  byte_size: number;
}

export interface UploadedDocument {
  document_id: string;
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
  /** The spreadsheet cell that contains the row label (for example, "A684") —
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

// --- document review --------------------------------------------------------

export interface DocumentReviewLocator {
  source_type: "pdf";
  document_id: string;
  page: number;
  token_ids: string[];
  bbox: [number, number, number, number] | null;
  coordinate_space?: string | null;
  page_width?: number | null;
  page_height?: number | null;
  rotation?: number | null;
}

export interface DocumentReviewEvidence {
  evidence_id: string;
  document_id: string;
  payload: {
    evidence_id?: string;
    locator?: DocumentReviewLocator;
    raw_text?: string | null;
    normalized_value?: unknown;
    confidence?: string | null;
    review_state?: string;
  };
}

export interface DocumentReviewFieldEvidence {
  evidence_id?: string;
  locator?: DocumentReviewLocator | null;
  raw_text?: string | null;
  normalized_value?: unknown;
  confidence?: string | null;
  page_url?: string | null;
  crop_url?: string | null;
}

export interface DocumentReviewFieldReview {
  document_id: string;
  row_id: string;
  field_name: string;
  current_value: unknown;
  raw_text: string | null;
  evidence_ids: string[];
  evidence: DocumentReviewFieldEvidence[];
  confidence: string | null;
  validation_issues: string[];
  status: "unreviewed" | "needs_review" | "accepted" | "rejected" | string;
  review_history: DocumentReviewEvent[];
}

export interface DocumentReviewRow {
  row_id: string;
  document_id: string;
  payload: {
    row_id?: string;
    fields?: Record<string, unknown>;
    money_fields?: Record<string, { amount: string; currency: string }>;
    evidence_ids?: string[];
    source_locators?: DocumentReviewLocator[];
    field_reviews?: Record<string, {
      current_value?: unknown;
      status?: string;
    }>;
    validation_issues?: string[];
    review_state?: string;
    review_version?: number;
  };
}

export interface DocumentReviewPage {
  page: number;
  width: number;
  height: number;
  thumbnail: string;
}

export interface DocumentReviewEvent {
  event_id: string;
  document_id: string;
  row_id: string;
  action: "accept" | "reject" | "correct" | "defer";
  reviewer_id: string;
  reason: string;
  source_version: number;
  field_name?: string | null;
  evidence_id?: string | null;
  before_value?: unknown;
  after_value?: unknown;
  created_at: string;
}

export interface DocumentReviewResponse {
  document: {
    document_id: string;
    filename: string;
    content_hash: string;
    byte_size: number;
    status: string;
    metadata: Record<string, unknown>;
  };
  pages: DocumentReviewPage[];
  evidence: DocumentReviewEvidence[];
  rows: DocumentReviewRow[];
  field_reviews: DocumentReviewFieldReview[];
  review_events: DocumentReviewEvent[];
}

export interface DocumentReviewRequest {
  row_id: string;
  action: "accept" | "reject" | "correct" | "defer";
  reason: string;
  expected_version: number;
  idempotency_key: string;
  field_name?: string;
  corrected_value?: unknown;
  evidence_id?: string;
}

export interface DocumentReviewMutationResponse {
  row: DocumentReviewRow;
  event: DocumentReviewEvent;
  idempotent: boolean;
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

/** Computed for each relationship; it is not stored as a separate record. */
export type ReconVerdict =
  | "MATCHED" | "MATCHED_WITH_EXPLANATIONS" | "GENUINE_VARIANCE"
  | "PARKED" | "INVALID_OUTCOME";

/** A proposed reconciliation step. `file_relationship_id` is empty until a
 *  relationship has been created. */
export interface ReconPlanRow {
  id: string;
  file_relationship_id: string | null;
  about: string;
  phase: ReconPhase;
}

/** One reconciliation summary row, including its computed result. */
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

/** Full reconciliation relationship details: the files, settings, run history,
 *  proposed matches, and current result. */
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

/** The ordered reconciliation steps proposed for approval. This is present on
 *  plan-approval questions and empty on other question types. The plan exists
 *  before the relationships are created. */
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
  /** Written as `null` by every producer except the intent classifier when it
   *  asks the user to clarify a message. Order by `created_at`
   *  (which the API already sorts on), never by this. */
  asked_at: string | null;
  blocks: Reference[];
  /** The working notes used to assemble this question. Questions created by
   *  one request share the same references. `null` when the
   *  orchestrator asked on its own account, which is not part of any set. */
  raised_by: Reference[] | null;
  /** Non-null exactly when `kind === "plan_approval"`. */
  proposal: ProposedPlan | null;
  answer: {
    text: string;
    answered_at: string;
    by_entity: EntityRef;
    /** The reviewer selected this verdict; it is never inferred from the answer
     *  text. Used only for a plan-approval answer. */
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

/** One extracted spreadsheet row. Each column is keyed by its header text.
 *  This replaces the earlier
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
// Organization setup status returned by the backend.
//
// `absent` is a normal answer, not an error: it describes a Clerk user who has
// signed up but not finished the wizard, and the root route branches on it.

export type OnboardingStatusKind = "absent" | "provisioning" | "ready" | "failed";

export interface OnboardingStatus {
  status: OnboardingStatusKind;
  organization_id: string | null;
  name?: string;
  schema_version?: string | null;
  // The latest setup step reported, from 1 to 5.
  step?: number | null;
  message?: string | null;
  // set only when status is "failed"
  detail?: string | null;
  // "failed" only: whether "try again" can work. False when a retry would
  // stand a fresh, empty database in for one that went missing.
  retryable?: boolean;
}
