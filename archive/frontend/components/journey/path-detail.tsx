import { ExceptionLink } from "@/components/journey/exception-link";
import { JourneyPatternLink } from "@/components/journey/pattern-link";
import { TieLink } from "@/components/journey/tie-link";
import { TxnLink } from "@/components/journey/txn-link";
import { LlmText, Section, Stage } from "@/components/journey/ui";
import type { Journey } from "@/lib/types";
import type { QueryParams } from "@/lib/url";

// Transaction Information sub-component 1 of 3: where this transaction
// lives on disk and everything the pipeline did to it, stage by stage —
// applies regardless of status (assigned/flagged/skipped, p4-run or not);
// every stage renders its own "nothing happened here" state instead of
// disappearing, so the shape of the timeline itself is informative.
export function PathDetail({ journey, params }: { journey: Journey; params: QueryParams }) {
  const c = journey.current;
  const ranP4 = c.usable !== undefined;

  return (
    <>
      <Section title="Pipeline timeline (one card per stage)">
        <div className="space-y-2">
          <Stage label="p1 extracted">
            {journey.p1 ? (
              <>
                <div className="font-mono text-xs">{journey.p1.ref}</div>
                {journey.p1.row ? (
                  journey.p1.row.matched ? (
                    <div className="mt-0.5 space-y-0.5 text-xs text-muted-foreground">
                      <div>
                        matched cell <span className="font-mono">{journey.p1.row.source_cell}</span> under label{" "}
                        <span className="font-medium text-foreground">{journey.p1.row.label}</span>:{" "}
                        {journey.p1.row.value_formatted ?? journey.p1.row.value}
                      </div>
                      <div>
                        row_key {journey.p1.row.row_key}
                        {journey.p1.row.table_title && ` · table ${journey.p1.row.table_title}`}
                      </div>
                    </div>
                  ) : (
                    <div className="mt-0.5 space-y-0.5 text-xs">
                      <div className="text-destructive">
                        p1 extracted this row but never captured a cell under this leaf&apos;s column label —{" "}
                        {journey.current.unusable_reason === "null_value"
                          ? "explains why this fact is unusable (null_value)."
                          : "the value is null upstream, not a UI gap."}
                      </div>
                      <div className="text-muted-foreground">
                        row_key {journey.p1.row.row_key}
                        {journey.p1.row.table_title && ` · table ${journey.p1.row.table_title}`}
                      </div>
                      <div className="text-muted-foreground">
                        labels p1 <em>did</em> capture on this row:{" "}
                        {journey.p1.row.captured_labels.length > 0
                          ? journey.p1.row.captured_labels.join(", ")
                          : "(none)"}
                      </div>
                    </div>
                  )
                ) : (
                  <div className="mt-0.5 text-xs text-destructive">
                    p1&apos;s output has no row at all for this transaction&apos;s path — it was never extracted,
                    not just extracted-without-a-value.
                  </div>
                )}
              </>
            ) : (
              <span className="text-muted-foreground">no p1 output found for this file</span>
            )}
          </Stage>

          {journey.p2a2_identity && (
            <Stage label="p2a2 §1 identity">
              <div className="text-xs">
                minted transaction_id <span className="font-mono">{journey.p2a2_identity.transaction_id}</span> from
                path
              </div>
            </Stage>
          )}

          {journey.p2a2_dims && (
            <Stage label="p2a2 §2 dims">
              <div className="text-xs">
                {Object.entries(journey.p2a2_dims.dims ?? {})
                  .map(([k, v]) => `${k}=${v}`)
                  .join(" · ") || "(no dims)"}
                {(journey.p2a2_dims.dim_segment_index ?? 0) > 0 && ` · segment ${journey.p2a2_dims.dim_segment_index}`}
                {(journey.p2a2_dims.dim_flags?.length ?? 0) > 0 &&
                  ` · dim_flags: ${journey.p2a2_dims.dim_flags!.join(", ")}`}
              </div>
            </Stage>
          )}

          {journey.p2a2_value && (
            <Stage label="p2a2 §3 value">
              <div className="text-xs">
                {journey.p2a2_value.value ?? "null"} (&ldquo;{journey.p2a2_value.value_formatted ?? "—"}&rdquo;)
                {journey.p2a2_value.source_cell && (
                  <>
                    {" "}
                    from cell <span className="font-mono">{journey.p2a2_value.source_cell}</span>
                  </>
                )}
              </div>
            </Stage>
          )}

          {journey.pattern ? (
            <Stage label="p2a2 §4 folded">
              folded into pattern{" "}
              <JourneyPatternLink patternId={journey.pattern.pattern_id} params={params} className="underline">
                {journey.pattern.pattern_id}
              </JourneyPatternLink>{" "}
              — see Pattern Information below
            </Stage>
          ) : (
            <Stage label="p2a2 §4 folded">
              <span className="text-muted-foreground">not folded into any pattern</span>
            </Stage>
          )}

          {ranP4 && (
            <Stage label="p4 fact table">
              usable {c.usable ? "✓" : `✕ (${c.unusable_reason})`} · in_period {c.in_period ? "✓" : "✕"} · role:{" "}
              {c.node_role ?? "—"}
            </Stage>
          )}

          {ranP4 && (
            <Stage label="p4 derivation graph">
              {journey.graph_summary && journey.graph_summary.edge_count === 0 ? (
                <span>no edges (this file&apos;s graph is empty)</span>
              ) : (
                <div className="space-y-0.5">
                  {journey.graph_hits.length === 0 && (
                    <span className="text-muted-foreground">no edges touch this id</span>
                  )}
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

          {ranP4 && (
            <Stage label="p4 ties">
              {journey.ties.length > 0 ? (
                <div className="space-y-0.5">
                  {journey.ties.map((tie, i) => (
                    <div key={`${tie.tie_id}-${i}`}>
                      {tie.side} of{" "}
                      <TieLink tieId={tie.tie_id} params={params} className="underline">
                        {tie.tie_id}
                      </TieLink>{" "}
                      ({tie.tie_type}, {tie.status} {tie.matched}/{tie.checked})
                    </div>
                  ))}
                </div>
              ) : (
                <span className="text-muted-foreground">no tie participation</span>
              )}
            </Stage>
          )}

          {ranP4 && (
            <Stage label="p4 exceptions">
              {journey.exceptions.length > 0 ? (
                <div className="space-y-0.5">
                  {journey.exceptions.map((exc) => (
                    <div key={exc.exception_id}>
                      <ExceptionLink exceptionId={exc.exception_id} params={params} className="underline">
                        {exc.exception_id}
                      </ExceptionLink>
                      : {exc.status} on {exc.side} side — tie {exc.tie_id}
                    </div>
                  ))}
                </div>
              ) : (
                <span className="text-muted-foreground">no exceptions</span>
              )}
            </Stage>
          )}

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
    </>
  );
}
