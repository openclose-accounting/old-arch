import Link from "next/link";

import { ExceptionLink } from "@/components/journey/exception-link";
import { JourneyPatternLink } from "@/components/journey/pattern-link";
import { TieLink } from "@/components/journey/tie-link";
import { TxnLink } from "@/components/journey/txn-link";
import type { Journey } from "@/lib/types";
import { hrefClosingTxn, type QueryParams } from "@/lib/url";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="border-t border-border pt-3">
      <div className="mb-2 text-xs font-medium tracking-wide text-muted-foreground uppercase">{title}</div>
      {children}
    </div>
  );
}

// LLM-authored text vs code-derived text — same voice-separation rule as
// p3's flag_description / p4's rationale. Rendered verbatim, dict-repr
// leaks and all: the fix belongs in the generating pipeline stage's
// prompt/template (a findings-feed item, phase ⑦), never UI patching.
function LlmText({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="rounded border border-blue-200 bg-blue-50 px-2 py-1.5 text-sm text-blue-900 dark:border-blue-900 dark:bg-blue-950 dark:text-blue-200">
      <span className="mr-1 text-xs font-medium uppercase text-blue-600 dark:text-blue-400">{label}</span>
      &ldquo;{children}&rdquo;
    </div>
  );
}

function Stage({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-3 text-sm">
      <span className="w-32 shrink-0 text-muted-foreground">{label}</span>
      <div className="flex-1">{children}</div>
    </div>
  );
}

export function JourneyPanel({ journey, params }: { journey: Journey; params: QueryParams }) {
  const c = journey.current;
  const ranP4 = c.usable !== undefined;

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <Link href={hrefClosingTxn(params)} aria-label="close" className="absolute inset-0 bg-black/30" />
      <div className="relative flex h-full w-full max-w-2xl flex-col overflow-y-auto border-l border-border bg-background p-4 shadow-xl">
        <div className="mb-1 flex items-start justify-between gap-4">
          <div>
            <div className="text-sm text-muted-foreground">Transaction {journey.transaction_id}</div>
            <div className="text-lg font-semibold">
              {c.value_formatted ?? c.value} · {c.measure ?? c.flag_type ?? "(unassigned)"}
            </div>
            <div className="text-xs text-muted-foreground">
              {Object.entries(c.dims)
                .map(([k, v]) => `${k}=${v}`)
                .join(" · ")}
            </div>
            {c.flag_type && (
              <div className="mt-1 text-xs font-medium text-destructive">⚑ {c.flag_type}</div>
            )}
          </div>
          <Link href={hrefClosingTxn(params)} className="text-sm text-muted-foreground hover:text-foreground">
            [× close]
          </Link>
        </div>

        <Section title="Where it lives">
          <div className="space-y-0.5 text-sm">
            <div>
              <span className="text-muted-foreground">file </span>
              {c.source_file_name}
            </div>
            <div>
              <span className="text-muted-foreground">tab </span>
              {c.source_tab} <span className="text-muted-foreground">cell</span> {c.source_cell ?? "—"}
            </div>
            <div>
              <span className="text-muted-foreground">path </span>
              {c.source_infile_path}
            </div>
          </div>
        </Section>

        <Section title="Timeline (one card per pipeline stage)">
          <div className="space-y-2">
            <Stage label="p1 extracted">
              {journey.p1 ? (
                <>
                  <span className="font-mono text-xs">{journey.p1.ref}</span>
                  {journey.p1.cell && (
                    <div className="text-xs text-muted-foreground">
                      {journey.p1.cell.label}: {journey.p1.cell.value_formatted ?? journey.p1.cell.value}
                    </div>
                  )}
                </>
              ) : (
                <span className="text-muted-foreground">no p1 output found</span>
              )}
            </Stage>

            {journey.p2a2_identity && <Stage label="p2a2 §1 identity">minted</Stage>}

            {journey.p2a2_dims && (
              <Stage label="p2a2 §2 dims">
                {Object.entries(journey.p2a2_dims.dims ?? {})
                  .map(([k, v]) => `${k}=${v}`)
                  .join(" ")}
              </Stage>
            )}

            {journey.p2a2_value && (
              <Stage label="p2a2 §3 value">
                {journey.p2a2_value.value} (&ldquo;{journey.p2a2_value.value_formatted}&rdquo;)
              </Stage>
            )}

            {journey.pattern && (
              <Stage label="p2a2 §4 folded">
                pattern{" "}
                <JourneyPatternLink patternId={journey.pattern.pattern_id} params={params} className="underline">
                  {journey.pattern.pattern_id}
                </JourneyPatternLink>
              </Stage>
            )}

            {journey.pattern && (
              <Stage label="p3 categorized">
                {journey.pattern.measure ?? `flag_type=${journey.pattern.flag_type}`}, by{" "}
                {journey.pattern.decided_by ?? "—"}
                {journey.pattern.hint && (
                  <div className="mt-1 rounded border border-border bg-muted px-2 py-1 font-mono text-xs">
                    §2 hint: {journey.pattern.hint.hypotheses.length} hypothes
                    {journey.pattern.hint.hypotheses.length === 1 ? "is" : "es"} at{" "}
                    {journey.pattern.hint.confidence} confidence
                  </div>
                )}
                {journey.pattern.suggestion && (
                  <div className="mt-1 text-xs text-muted-foreground">
                    §5 suggestion: {journey.pattern.suggestion.suggested_measure} (
                    {journey.pattern.suggestion.confidence})
                  </div>
                )}
              </Stage>
            )}

            {ranP4 && (
              <Stage label="p4 fact table">
                usable {c.usable ? "✓" : `✕ (${c.unusable_reason})`} · in_period {c.in_period ? "✓" : "✕"} ·
                role: {c.node_role ?? "—"}
              </Stage>
            )}

            {ranP4 && (
              <Stage label="p4 derivation graph">
                {journey.graph_summary && journey.graph_summary.edge_count === 0 ? (
                  <span>no edges (this file&apos;s graph is empty)</span>
                ) : (
                  <div className="space-y-0.5">
                    {journey.graph_hits.length === 0 && <span className="text-muted-foreground">no edges touch this id</span>}
                    {journey.graph_hits.map((hit, i) => (
                      <div key={i}>
                        {hit.role === "parent" ? (
                          <>
                            parent of{" "}
                            {hit.children?.map((cid, j) => (
                              <span key={cid}>
                                {j > 0 && ", "}
                                <TxnLink txnId={cid} params={params} className="underline">
                                  {cid}
                                </TxnLink>
                              </span>
                            ))}
                          </>
                        ) : (
                          <>
                            child of{" "}
                            <TxnLink txnId={hit.parent!} params={params} className="underline">
                              {hit.parent}
                            </TxnLink>
                          </>
                        )}{" "}
                        ({hit.op})
                      </div>
                    ))}
                  </div>
                )}
              </Stage>
            )}

            {ranP4 && journey.ties.length > 0 && (
              <Stage label="p4 ties">
                <div className="space-y-0.5">
                  {journey.ties.map((tie) => (
                    <div key={tie.tie_id}>
                      {tie.side} of{" "}
                      <TieLink tieId={tie.tie_id} params={params} className="underline">
                        {tie.tie_id}
                      </TieLink>{" "}
                      ({tie.tie_type}, {tie.status} {tie.matched}/{tie.checked})
                    </div>
                  ))}
                </div>
              </Stage>
            )}

            {ranP4 &&
              journey.exceptions.map((exc) => (
                <Stage key={exc.exception_id} label="p4 exception">
                  <ExceptionLink exceptionId={exc.exception_id} params={params} className="underline">
                    {exc.exception_id}
                  </ExceptionLink>
                  : {exc.status} on {exc.side} side — tie {exc.tie_id}
                </Stage>
              ))}

            {ranP4 && c.flag_type && (
              <Stage label="p4 flagged">
                {c.flag_type}
                {c.flag_description && <LlmText label="agent says">{c.flag_description}</LlmText>}
              </Stage>
            )}

            {journey.exceptions.some((e) => e.client_question) && (
              <Stage label="client question">
                <LlmText label="client question">
                  {journey.exceptions.find((e) => e.client_question)?.client_question}
                </LlmText>
              </Stage>
            )}
          </div>
        </Section>

        <Section title="Edit log (verbatim)">
          <div className="space-y-0.5 font-mono text-xs">
            {c.edit_log.map((entry, i) => (
              <div key={i}>
                {entry.by} · {entry.at} · {entry.action}
              </div>
            ))}
          </div>
        </Section>
      </div>
    </div>
  );
}
