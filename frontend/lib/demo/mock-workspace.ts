// mock-workspace.ts — hardcoded recon + chat fixtures for the demo-video branch.
//
// DEMO ONLY, this branch only. `case/[id]/page.tsx` renders these in place of
// `getWorkspace` / `listQuestions` / `getChat` / `getRelationship` so the
// centre and right panes show a finished-looking case regardless of what the
// left file pane has genuinely had uploaded to it. The Findings feed is
// dropped from the workspace pane rather than mocked. Revert this wiring
// before merging demo-video-sep12 anywhere real.

import type {
  ChatResponse,
  RelationshipDetail,
  TransactionDetail,
  WorkspaceResponse,
} from "@/lib/types";

const HOUR = 60 * 60 * 1000;
const now = Date.now();
const at = (msAgo: number) => new Date(now - msAgo).toISOString();

// rel-003's unmatched lines — shared between the list row (`ReconCard`) and
// the detail sheet (`ReconSheet`) so the two never drift, and matching
// `DEMO_TRANSACTIONS` below so opening one shows the same numbers.
const REL_003_UNMATCHED = {
  lhs: [
    { transaction_id: "txn-demo-a", date: "2026-03-22", amount: 145.0, description: "Card settlement batch #4502" },
    { transaction_id: "txn-demo-b", date: "2026-03-29", amount: 58.3, description: "Card settlement batch #4519" },
  ],
  rhs: [
    { transaction_id: "txn-demo-c", date: "2026-03-14", amount: -482.0, description: "Merchant processing fee" },
  ],
};

export const DEMO_WORKSPACE: WorkspaceResponse = {
  plan: [
    { id: "plan-01", file_relationship_id: "rel-001", about: "Sales Summary ↔ Payment Processor Settlement", phase: "tied" },
    { id: "plan-02", file_relationship_id: "rel-002", about: "Cash on Hand ↔ Bank Deposit Log", phase: "tied" },
    { id: "plan-03", file_relationship_id: "rel-003", about: "Credit Card Settlement ↔ Merchant Statement", phase: "open_exception" },
  ],
  relationships: [
    {
      id: "rel-001",
      relationship_type: "value",
      about: "Sales Summary ↔ Payment Processor Settlement",
      lhs: ["Sales Summary.xlsx"],
      rhs: ["Payment Processor Settlement.xlsx"],
      phase: "tied",
      runs: 1,
      matched: 26,
      unmatched: { lhs: 0, rhs: 0 },
      value: { matched: 49410.5, total: 49410.5 },
      pending_review: 0,
      verdict: "MATCHED",
    },
    {
      id: "rel-002",
      relationship_type: "value",
      about: "Cash on Hand ↔ Bank Deposit Log",
      lhs: ["Cash on Hand Report.xlsx"],
      rhs: ["Bank Deposit Log.xlsx"],
      phase: "tied",
      runs: 1,
      matched: 30,
      unmatched: { lhs: 0, rhs: 0 },
      value: { matched: 96500, total: 96500 },
      pending_review: 0,
      verdict: "MATCHED",
    },
    {
      id: "rel-003",
      relationship_type: "value",
      about: "Credit Card Settlement ↔ Merchant Statement",
      lhs: ["Credit Card Settlement.xlsx"],
      rhs: ["Merchant Statement.xlsx"],
      phase: "open_exception",
      runs: 2,
      matched: 22,
      unmatched: { lhs: 2, rhs: 1 },
      unmatched_items: REL_003_UNMATCHED,
      value: { matched: 17938, total: 18420 },
      pending_review: 0,
      verdict: "GENUINE_VARIANCE",
    },
  ],
};

export const DEMO_RELATIONSHIPS: Record<string, RelationshipDetail> = {
  "rel-001": {
    id: "rel-001",
    relationship_type: "value",
    lhs: [{ file_id: "file-001", sheets: ["Sheet1"] }],
    rhs: [{ file_id: "file-002", sheets: ["Sheet1"] }],
    params: { columns: {} },
    created_at: at(11 * 60 * 1000),
    by_entity: "agent-recon",
    by_user_id: null,
    runs: [
      {
        run: 1,
        created_at: at(11 * 60 * 1000),
        session_id: "demo-session",
        by_entity: "agent-recon",
        batches: 2,
        gate: {
          gate_function: "recon-job-gate",
          exit: "pass",
          checks: [
            { check: "totals reconcile", result: "pass" },
            { check: "no duplicate matches", result: "pass" },
          ],
        },
      },
    ],
    matches: [
      {
        id: "match-001",
        file_relationship_id: "rel-001",
        status: "live",
        reason: "exact",
        arithmetic_done: { lhs_total: 48210.5, rhs_total: 48210.5, delta: 0 },
        evidence: ["amount", "date"],
        confidence: "high",
        runner_up: null,
        review: "accepted",
        run: 1,
        created_at: at(11 * 60 * 1000),
        by_entity: "agent-recon",
        by_user_id: null,
        reviewed_by_user_id: "usr-demo",
        members: [],
      },
      {
        id: "match-002",
        file_relationship_id: "rel-001",
        status: "live",
        reason: "fee",
        arithmetic_done: { lhs_total: 1200, rhs_total: 1200, delta: 0 },
        evidence: ["amount", "name"],
        confidence: "high",
        runner_up: null,
        review: "accepted",
        run: 1,
        created_at: at(11 * 60 * 1000),
        by_entity: "agent-recon",
        by_user_id: null,
        reviewed_by_user_id: "usr-demo",
        members: [],
      },
    ],
    unmatched: { lhs: 0, rhs: 0 },
    value: { matched: 49410.5, total: 49410.5 },
    ambiguous_flags: [],
    verdict: "MATCHED",
  },
  "rel-002": {
    id: "rel-002",
    relationship_type: "value",
    lhs: [{ file_id: "file-003", sheets: ["Sheet1"] }],
    rhs: [{ file_id: "file-004", sheets: ["Sheet1"] }],
    params: { columns: {} },
    created_at: at(12 * 60 * 1000),
    by_entity: "agent-recon",
    by_user_id: null,
    runs: [
      {
        run: 1,
        created_at: at(12 * 60 * 1000),
        session_id: "demo-session",
        by_entity: "agent-recon",
        batches: 1,
        gate: {
          gate_function: "recon-job-gate",
          exit: "pass",
          checks: [{ check: "totals reconcile", result: "pass" }],
        },
      },
    ],
    matches: [
      {
        id: "match-003",
        file_relationship_id: "rel-002",
        status: "live",
        reason: "identical",
        arithmetic_done: { lhs_total: 96500, rhs_total: 96500, delta: 0 },
        evidence: ["amount", "date"],
        confidence: "high",
        runner_up: null,
        review: "accepted",
        run: 1,
        created_at: at(12 * 60 * 1000),
        by_entity: "agent-recon",
        by_user_id: null,
        reviewed_by_user_id: "usr-demo",
        members: [],
      },
    ],
    unmatched: { lhs: 0, rhs: 0 },
    value: { matched: 96500, total: 96500 },
    ambiguous_flags: [],
    verdict: "MATCHED",
  },
  "rel-003": {
    id: "rel-003",
    relationship_type: "value",
    lhs: [{ file_id: "file-005", sheets: ["Sheet1"] }],
    rhs: [{ file_id: "file-006", sheets: ["Sheet1"] }],
    params: { columns: {} },
    created_at: at(6 * 60 * 1000),
    by_entity: "agent-recon",
    by_user_id: null,
    runs: [
      {
        run: 1,
        created_at: at(9 * 60 * 1000),
        session_id: "demo-session",
        by_entity: "agent-recon",
        batches: 2,
        gate: {
          gate_function: "recon-job-gate",
          exit: "pass",
          checks: [{ check: "totals reconcile", result: "pass" }],
        },
      },
      {
        run: 2,
        created_at: at(6 * 60 * 1000),
        session_id: "demo-session",
        by_entity: "agent-recon",
        batches: 1,
        gate: {
          gate_function: "recon-job-gate",
          exit: "pass",
          checks: [
            { check: "totals reconcile", result: "fail", note: "merchant fee not broken out in either file" },
          ],
        },
      },
    ],
    matches: [
      {
        id: "match-004",
        file_relationship_id: "rel-003",
        status: "live",
        reason: "rounding",
        arithmetic_done: { lhs_total: 18420, rhs_total: 17938, delta: -482 },
        evidence: ["amount"],
        confidence: "low",
        runner_up: { ids: ["txn-demo-a", "txn-demo-b"], why: "same date, split across two merchant lines" },
        review: "pending",
        run: 2,
        created_at: at(6 * 60 * 1000),
        by_entity: "agent-recon",
        by_user_id: null,
        reviewed_by_user_id: null,
        members: [],
      },
    ],
    unmatched: { lhs: 2, rhs: 1 },
    unmatched_items: REL_003_UNMATCHED,
    value: { matched: 17938, total: 18420 },
    ambiguous_flags: [
      {
        id: "flag-001",
        transaction_ids: ["txn-demo-a", "txn-demo-b"],
        note: "Merchant fee (-482.00) isn't itemised in either the settlement export or the bank statement — flagging rather than guessing at a split.",
        resolution: null,
        resolved: false,
        created_at: at(6 * 60 * 1000),
        by_entity: "agent-recon",
      },
    ],
    verdict: "GENUINE_VARIANCE",
  },
};

// The three unmatched lines behind rel-003's "Unmatched" section — opening one
// (via its transaction_id) shows this instead of hitting the real backend,
// which has no row for a transaction id that was never actually extracted.
export const DEMO_TRANSACTIONS: Record<string, TransactionDetail> = {
  "txn-demo-a": {
    transaction_id: "txn-demo-a",
    file_id: "file-005",
    sheet: "Settlement",
    source_row: 47,
    columns: { Date: "2026-03-22", Amount: 145.0, Batch: "4502", Card: "VISA" },
    cell_addrs: { Date: "A47", Amount: "D47", Batch: "B47", Card: "C47" },
    note: "No counterpart found in Merchant Statement.xlsx for this batch.",
    edit_log: [],
    notes: [],
  },
  "txn-demo-b": {
    transaction_id: "txn-demo-b",
    file_id: "file-005",
    sheet: "Settlement",
    source_row: 54,
    columns: { Date: "2026-03-29", Amount: 58.3, Batch: "4519", Card: "MASTERCARD" },
    cell_addrs: { Date: "A54", Amount: "D54", Batch: "B54", Card: "C54" },
    note: "No counterpart found in Merchant Statement.xlsx for this batch.",
    edit_log: [],
    notes: [],
  },
  "txn-demo-c": {
    transaction_id: "txn-demo-c",
    file_id: "file-006",
    sheet: "Statement",
    source_row: 12,
    columns: { Date: "2026-03-14", Amount: -482.0, Description: "Processing fee" },
    cell_addrs: { Date: "A12", Amount: "C12", Description: "B12" },
    note: "Not itemised anywhere in the card settlement export.",
    edit_log: [],
    notes: [],
  },
};

export function demoChat(sessionId: string): ChatResponse {
  return {
    session_id: sessionId,
    turns: [
      {
        turn_id: "turn-001",
        created_at: at(12 * 60 * 1000 + HOUR * 0),
        type: "user",
        by_entity: "human",
        by_user_id: "usr-demo",
        text: "Can you reconcile the files I just uploaded?",
        answers_question: null,
        reply_id: null,
        event: null,
      },
      {
        turn_id: "turn-002",
        created_at: at(11 * 60 * 1000),
        type: "assistant",
        by_entity: "orch",
        by_user_id: null,
        text: null,
        answers_question: null,
        reply_id: "reply-001",
        event: null,
      },
      {
        turn_id: "turn-003",
        created_at: at(6 * 60 * 1000 + 30 * 1000),
        type: "user",
        by_entity: "human",
        by_user_id: "usr-demo",
        text: "What's going on with the credit card settlement — it looks off.",
        answers_question: null,
        reply_id: null,
        event: null,
      },
      {
        turn_id: "turn-004",
        created_at: at(6 * 60 * 1000),
        type: "assistant",
        by_entity: "orch",
        by_user_id: null,
        text: null,
        answers_question: null,
        reply_id: "reply-002",
        event: null,
      },
    ],
    replies: {
      "reply-001": {
        reply_id: "reply-001",
        created_at: at(11 * 60 * 1000),
        answers_turn: "turn-001",
        reply:
          "Started on the three file pairs I can see. Sales Summary ties out exactly against the payment processor settlement, and cash on hand matches the bank deposit log exactly too. The credit card settlement against the merchant statement has a real variance I'm still digging into.",
        references: [
          { ref_type: "file-relationship", ref_id: "rel-001" },
          { ref_type: "file-relationship", ref_id: "rel-002" },
        ],
      },
      "reply-002": {
        reply_id: "reply-002",
        created_at: at(6 * 60 * 1000),
        answers_turn: "turn-003",
        reply:
          "Confirmed — variance detected, not a matching error. 22 of 25 settlement lines tie out; the remaining three are a merchant fee that isn't broken out in either file. I've flagged it rather than guessing at a split.",
        references: [{ ref_type: "file-relationship", ref_id: "rel-003" }],
      },
    },
    compaction: null,
    streaming: null,
    progress: null,
    working: false,
  };
}
