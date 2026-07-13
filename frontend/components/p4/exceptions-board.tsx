"use client";

import { useState } from "react";

import { FlagBugButton } from "@/components/bugs/flag-bug-button";
import { TieLink } from "@/components/journey/tie-link";
import { TxnLink } from "@/components/journey/txn-link";
import { TranscriptLink } from "@/components/p4/transcript-link";
import { whatHappened } from "@/lib/p4";
import type { ExceptionRow } from "@/lib/types";
import type { QueryParams } from "@/lib/url";

function firstFactId(exc: ExceptionRow): string | null {
  return exc.lhs_facts[0]?.transaction_id ?? exc.rhs_facts[0]?.transaction_id ?? null;
}

function CopyAllButton({ questions }: { questions: string[] }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      onClick={async () => {
        await navigator.clipboard.writeText(questions.map((q, i) => `${i + 1}. ${q}`).join("\n\n"));
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      }}
      className="text-xs underline"
    >
      {copied ? "copied!" : "[ copy all ]"}
    </button>
  );
}

// Screen R3 — the human-judgment residue: everything §5/§6 could not
// auto-explain, joined exceptions ⋈ outcome_maps ⋈ clusters ⋈ current
// sessions (already merged server-side by recon.build_exception_join).
export function ExceptionsBoard({
  caseId,
  exceptions,
  params,
}: {
  caseId: string;
  exceptions: ExceptionRow[];
  params: QueryParams;
}) {
  const focused = params.exception;
  const questionRows = exceptions.filter((e) => e.client_question);

  return (
    <div className="rounded-lg border border-border p-4">
      <div className="mb-3 text-sm text-muted-foreground">Exceptions ({exceptions.length})</div>

      <div className="space-y-4">
        {exceptions.map((exc) => {
          const txnId = firstFactId(exc);
          return (
            <div
              key={exc.exception_id}
              className={
                "rounded border p-3 text-sm " +
                (focused === exc.exception_id ? "border-foreground" : "border-border")
              }
            >
              <div className="mb-1 font-medium">
                {exc.exception_id} · tie{" "}
                <TieLink tieId={exc.tie_id} params={params} className="underline">
                  {exc.tie_id}
                </TieLink>{" "}
                · {Object.values(exc.dims).filter(Boolean).join(" · ")}
              </div>
              <div className="mb-1">
                <span className="text-muted-foreground">what: </span>
                {whatHappened(exc)}
              </div>
              <div className="mb-1 text-xs text-muted-foreground">
                detectors:{" "}
                {exc.detector_hits.length === 0
                  ? "none fired"
                  : exc.detector_hits.map((d) => `${d.detector} (${d.confidence})`).join(", ")}
              </div>
              {exc.session_id && (
                <div className="mb-1 text-xs">
                  Sub-R ({exc.session_id}
                  {exc.session_turns !== null && `, ${exc.session_turns} turn${exc.session_turns === 1 ? "" : "s"}`}
                  {exc.session_status && (
                    <span
                      className={
                        exc.session_status === "force_flagged"
                          ? " text-amber-700 dark:text-amber-400"
                          : ""
                      }
                    >
                      , {exc.session_status}
                      {exc.session_status === "force_flagged" && " ⚠"}
                    </span>
                  )}
                  ): flag {exc.flag_type ?? "—"}
                  {exc.flag_description && (
                    <span className="text-muted-foreground"> — &ldquo;{exc.flag_description}&rdquo;</span>
                  )}
                </div>
              )}
              {exc.evidence.length > 0 && (
                <div className="mb-1 text-xs text-muted-foreground">evidence: {exc.evidence.join(", ")}</div>
              )}
              {exc.client_question && (
                <div className="mb-2 rounded border border-blue-200 bg-blue-50 px-2 py-1 text-xs text-blue-900 dark:border-blue-900 dark:bg-blue-950 dark:text-blue-200">
                  <span className="mr-1 font-medium uppercase text-blue-600 dark:text-blue-400">
                    client question
                  </span>
                  &ldquo;{exc.client_question}&rdquo;
                </div>
              )}
              <div className="flex flex-wrap items-center gap-3 text-xs">
                {txnId && (
                  <TxnLink txnId={txnId} params={params} className="underline">
                    txn {txnId} journey →
                  </TxnLink>
                )}
                <TieLink tieId={exc.tie_id} params={params} className="underline">
                  tie {exc.tie_id} →
                </TieLink>
                {exc.session_id && (
                  <TranscriptLink caseId={caseId} kind="session" sessionId={exc.session_id} label={`session ${exc.session_id} →`} />
                )}
                <FlagBugButton caseId={caseId} refs={{ exception_id: exc.exception_id }} />
              </div>
            </div>
          );
        })}
        {exceptions.length === 0 && (
          <div className="text-sm text-muted-foreground">No exceptions — every checked instance resolved cleanly.</div>
        )}
      </div>

      {questionRows.length > 0 && (
        <div className="mt-4 border-t border-border pt-3">
          <div className="mb-2 flex items-center justify-between">
            <div className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
              Client questions ({questionRows.length}) — the case&apos;s deliverable to the client
            </div>
            <CopyAllButton questions={questionRows.map((e) => e.client_question!)} />
          </div>
          <ol className="list-decimal space-y-1 pl-5 text-sm">
            {questionRows.map((e) => (
              <li key={e.exception_id}>
                &ldquo;{e.client_question}&rdquo;{" "}
                <span className="text-xs text-muted-foreground">from: {e.exception_id}</span>
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  );
}
