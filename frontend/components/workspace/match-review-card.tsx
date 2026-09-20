"use client";

import { useEffect, useState, useTransition } from "react";

import {
  fetchRelationship,
  fetchTransaction,
  resolveFlagAction,
  reviewMatchAction,
} from "@/app/case/[id]/actions";
import type {
  AmbiguousFlag,
  QuestionRow,
  ReconMatch,
  RelationshipDetail,
  TransactionDetail,
} from "@/lib/types";

// agent-recon made these matches itself in Phase 3 (`recon-crux.md` § 5) —
// every one of them carries `review: "pending"` until a human looks at it.
// This card is that look: one relationship's pending matches, Accept/Reject
// per match. The question closes itself (`run.py`'s `_handle_event_turn`)
// once nothing on the relationship is left pending — there is no "done"
// button here, just fewer rows each time one is answered.

function MemberRow({ txn, side }: { txn: TransactionDetail | undefined; side: string }) {
  if (!txn) {
    return (
      <div className="flex justify-between text-xs text-muted-foreground">
        <span>{side}</span>
        <span>loading…</span>
      </div>
    );
  }
  const fields = Object.entries(txn.columns).filter(([, v]) => v !== null);
  return (
    <div className="flex flex-col gap-0.5 rounded-md border border-border/60 p-2 text-xs">
      <div className="flex justify-between text-muted-foreground">
        <span>{side}</span>
        <span>
          {txn.file_id} · {txn.sheet}
        </span>
      </div>
      <div className="flex flex-wrap gap-x-3 gap-y-0.5">
        {fields.map(([k, v]) => (
          <span key={k}>
            <span className="text-muted-foreground">{k}: </span>
            {String(v)}
          </span>
        ))}
      </div>
    </div>
  );
}

function MatchCard({
  match,
  txns,
  caseId,
  sessionId,
}: {
  match: ReconMatch;
  txns: Record<string, TransactionDetail | undefined>;
  caseId: string;
  sessionId: string;
}) {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<"accept" | "reject" | null>(null);

  function act(action: "accept" | "reject") {
    setError(null);
    startTransition(async () => {
      const res = await reviewMatchAction(caseId, sessionId, match.id, action);
      if (!res.ok) {
        setError(res.error);
        return;
      }
      setDone(action);
    });
  }

  if (done) {
    return (
      <div className="rounded-lg border border-border/60 p-3 text-xs text-muted-foreground">
        {match.id}: {done === "accept" ? "accepted" : "rejected"}.
      </div>
    );
  }

  const lhs = match.members.filter((m) => m.side === "lhs");
  const rhs = match.members.filter((m) => m.side === "rhs");
  const evidence = normalizeEvidence(match.evidence);

  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="rounded-md bg-foreground/10 px-1.5 py-0.5">{match.reason}</span>
        {match.confidence && (
          <span className="text-muted-foreground">confidence: {match.confidence}</span>
        )}
        <span className="text-muted-foreground">
          Δ {match.arithmetic_done.delta} ({match.arithmetic_done.lhs_total} vs{" "}
          {match.arithmetic_done.rhs_total})
        </span>
        <span className="text-muted-foreground">by {match.by_entity}</span>
      </div>

      <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
        <div className="flex flex-col gap-1">
          {lhs.map((m) => (
            <MemberRow key={m.transaction_id} txn={txns[m.transaction_id]} side="lhs" />
          ))}
        </div>
        <div className="flex flex-col gap-1">
          {rhs.map((m) => (
            <MemberRow key={m.transaction_id} txn={txns[m.transaction_id]} side="rhs" />
          ))}
        </div>
      </div>

      {evidence.length > 0 && (
        <p className="text-xs text-muted-foreground">
          evidence: {evidence.join(", ")}
        </p>
      )}
      {match.runner_up && (
        <p className="text-xs text-muted-foreground">
          runner-up {match.runner_up.ids.join(", ")} — {match.runner_up.why}
        </p>
      )}

      <div className="flex items-center gap-2">
        <button
          type="button"
          disabled={pending}
          onClick={() => act("accept")}
          className="rounded-md bg-foreground px-2.5 py-1 text-xs text-background disabled:opacity-50"
        >
          {pending ? "sending…" : "Accept"}
        </button>
        <button
          type="button"
          disabled={pending}
          onClick={() => act("reject")}
          className="rounded-md border border-border px-2.5 py-1 text-xs disabled:opacity-50"
        >
          Reject
        </button>
      </div>
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}

function normalizeEvidence(value: unknown): string[] {
  if (Array.isArray(value)) return value.map(String);
  if (typeof value !== "string") return [];
  const trimmed = value.trim();
  if (trimmed.startsWith("{") && trimmed.endsWith("}")) {
    return trimmed.slice(1, -1).split(",").map((item) => item.trim()).filter(Boolean);
  }
  return trimmed ? [trimmed] : [];
}

function FlagRow({
  flag,
  caseId,
  relationshipId,
}: {
  flag: AmbiguousFlag;
  caseId: string;
  relationshipId: string;
}) {
  const [pending, startTransition] = useTransition();
  const [resolved, setResolved] = useState(false);

  if (resolved) return null;

  return (
    <div className="flex items-center justify-between gap-2 text-xs">
      <p className="text-muted-foreground">
        {flag.transaction_ids.join(", ")} — {flag.note}
      </p>
      <button
        type="button"
        disabled={pending}
        onClick={() =>
          startTransition(async () => {
            const res = await resolveFlagAction(caseId, relationshipId, flag.id);
            if (res.ok) setResolved(true);
          })
        }
        className="shrink-0 rounded-md border border-border px-2 py-0.5 disabled:opacity-50"
      >
        {pending ? "resolving…" : "Resolve"}
      </button>
    </div>
  );
}

export function MatchReviewCard({
  q,
  caseId,
  sessionId,
}: {
  q: QuestionRow;
  caseId: string;
  sessionId: string;
}) {
  const relationshipId = q.blocks.find((b) => b.ref_type === "file-relationship")?.ref_id;
  const [relationship, setRelationship] = useState<RelationshipDetail | null | undefined>(
    undefined,
  );
  const [txns, setTxns] = useState<Record<string, TransactionDetail | undefined>>({});

  useEffect(() => {
    if (!relationshipId) return;
    let cancelled = false;
    fetchRelationship(caseId, relationshipId).then((res) => {
      if (!cancelled) setRelationship(res.ok ? res.data : null);
    });
    return () => {
      cancelled = true;
    };
  }, [caseId, relationshipId]);

  const pending = relationship?.matches.filter((m) => m.review === "pending") ?? [];

  useEffect(() => {
    const ids = new Set<string>();
    for (const m of pending) for (const mem of m.members) ids.add(mem.transaction_id);
    const missing = [...ids].filter((id) => !(id in txns));
    if (missing.length === 0) return;
    let cancelled = false;
    Promise.all(missing.map((id) => fetchTransaction(caseId, id))).then((results) => {
      if (cancelled) return;
      setTxns((prev) => {
        const next = { ...prev };
        missing.forEach((id, i) => {
          const res = results[i];
          next[id] = res.ok && res.data ? res.data : undefined;
        });
        return next;
      });
    });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId, relationship]);

  if (!relationshipId) return null;

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border bg-muted/30 p-3">
      <div className="flex items-center gap-2">
        <span className="rounded-md bg-foreground/10 px-1.5 py-0.5 text-xs">match review</span>
        <span className="text-xs text-muted-foreground">{q.id}</span>
      </div>
      <p className="text-sm">{q.question}</p>

      {relationship === undefined ? (
        <p className="text-xs text-muted-foreground">Loading…</p>
      ) : relationship === null ? (
        <p className="text-xs text-destructive">Could not load this relationship.</p>
      ) : q.status === "answered" ? (
        <p className="text-xs text-muted-foreground">Reviewed.</p>
      ) : pending.length === 0 ? (
        <p className="text-xs text-muted-foreground">
          Nothing left pending — this will close shortly.
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          {pending.map((m) => (
            <MatchCard key={m.id} match={m} txns={txns} caseId={caseId} sessionId={sessionId} />
          ))}
        </div>
      )}

      {relationship && relationshipId && (() => {
        const unresolved = relationship.ambiguous_flags.filter((f) => !f.resolved);
        return unresolved.length > 0 ? (
          <div className="flex flex-col gap-1 border-t border-border/60 pt-2">
            <h4 className="text-xs font-medium">Flagged ambiguous</h4>
            {unresolved.map((f) => (
              <FlagRow key={f.id} flag={f} caseId={caseId} relationshipId={relationshipId} />
            ))}
          </div>
        ) : null;
      })()}
    </div>
  );
}
