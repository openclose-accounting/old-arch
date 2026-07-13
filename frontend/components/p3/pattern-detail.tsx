import Link from "next/link";

import { FlagBugButton } from "@/components/bugs/flag-bug-button";
import { TxnLink } from "@/components/journey/txn-link";
import { PatternLink } from "@/components/p3/pattern-link";
import type { PatternDetail as PatternDetailData } from "@/lib/types";
import { hrefClosingPattern, type QueryParams } from "@/lib/url";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="border-t border-border pt-3">
      <div className="mb-2 text-xs font-medium tracking-wide text-muted-foreground uppercase">{title}</div>
      {children}
    </div>
  );
}

// LLM-authored text (flag_description, suggestion rationale) vs code-derived
// text (hint hypotheses) must be visually distinct per the voice-separation
// rule (client-task.md's cross-cutting checks).
function LlmText({ children }: { children: React.ReactNode }) {
  return (
    <div className="rounded border border-blue-200 bg-blue-50 px-2 py-1.5 text-sm text-blue-900 dark:border-blue-900 dark:bg-blue-950 dark:text-blue-200">
      <span className="mr-1 text-xs font-medium uppercase text-blue-600 dark:text-blue-400">agent says</span>
      &ldquo;{children}&rdquo;
    </div>
  );
}

function CodeText({ children }: { children: React.ReactNode }) {
  return (
    <div className="rounded border border-border bg-muted px-2 py-1.5 font-mono text-xs">{children}</div>
  );
}

// Screen 2 — Pattern Detail: source -> result, top to bottom, sections
// collapse when the underlying artifact has nothing for this pattern.
export function PatternDetail({
  caseId,
  detail,
  params,
}: {
  caseId: string;
  detail: PatternDetailData;
  params: QueryParams;
}) {
  const hintedStillFlagged = detail.hinted && detail.bucket === "flagged";
  const vacuousSuggestion =
    detail.suggestion &&
    detail.suggestion.evidence.length > 0 &&
    detail.suggestion.evidence.every((e) => e.value === 0 && e.diff === 0);

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <Link
        href={hrefClosingPattern(params)}
        aria-label="close"
        className="absolute inset-0 bg-black/30"
      />
      <div className="relative flex h-full w-full max-w-2xl flex-col overflow-y-auto border-l border-border bg-background p-4 shadow-xl">
        <div className="mb-1 flex items-start justify-between gap-4">
          <div>
            <div className="text-sm text-muted-foreground">Pattern {detail.pattern_id}</div>
            <div className="text-lg font-semibold">{detail.template}</div>
          </div>
          <Link href={hrefClosingPattern(params)} className="text-sm text-muted-foreground hover:text-foreground">
            [× close]
          </Link>
        </div>
        <div className="mb-2 text-sm text-muted-foreground">
          {detail.source_file_name} · {detail.source_tab} · {detail.leaf_count}{" "}
          {detail.leaf_count === 1 ? "leaf" : "leaves"}
        </div>

        <Section title="Source (what p1/p2a2 extracted)">
          <div className="space-y-1 text-sm">
            <div>
              <span className="text-muted-foreground">dims_coverage: </span>
              {detail.dims_coverage
                ? `grain=${detail.dims_coverage.grain}, period=${detail.dims_coverage.period_min}..${detail.dims_coverage.period_max}, outlet=${detail.dims_coverage.outlet ?? "—"}`
                : "—"}
            </div>
            {detail.samples && detail.samples.length > 0 && (
              <div>
                <span className="text-muted-foreground">samples: </span>
                {detail.samples.join(", ")}
              </div>
            )}
            {detail.leaf_count === 1 && detail.member_leaves[0] && (
              <div className="text-muted-foreground">
                cell {detail.member_leaves[0].source_cell ?? "—"} · value{" "}
                {detail.member_leaves[0].value_formatted ?? "—"}
              </div>
            )}
          </div>
        </Section>

        {detail.hint && (
          <Section title="§2 hint (code, evidence strings only)">
            <div className="mb-2 text-xs text-muted-foreground">
              junk_signals: {detail.hint.junk_signals.join(", ") || "none"}
            </div>
            <div className="space-y-2">
              {detail.hint.hypotheses.map((h, i) => (
                <CodeText key={i}>
                  hypothesis {i + 1} ({detail.hint!.confidence}): {h.basis} →{" "}
                  <PatternLink patternId={h.related_pattern_id} params={params} className="underline">
                    {h.related_pattern_id}
                  </PatternLink>{" "}
                  — {h.evidence}
                </CodeText>
              ))}
            </div>
          </Section>
        )}

        <Section title="§3 agent decision">
          <div className="space-y-2 text-sm">
            <div>
              <span className="text-muted-foreground">decided_by: </span>
              {detail.decided_by ?? "—"} · <span className="text-muted-foreground">outcome: </span>
              {detail.measure ?? (detail.flag_type ? `flag_type=${detail.flag_type}` : "(deliberate skip)")}
            </div>
            {detail.flag_description && <LlmText>{detail.flag_description}</LlmText>}
            {hintedStillFlagged && (
              <div className="text-xs text-amber-700 dark:text-amber-400">
                ⚠ agent saw {detail.hint?.hypotheses.length ?? 0} hint hypothes
                {detail.hint?.hypotheses.length === 1 ? "is" : "es"} and still flagged — worth a bug ticket
              </div>
            )}
          </div>
        </Section>

        {detail.suggestion && (
          <Section title={`§5 suggestion (status: ${detail.suggestion.status ?? "proposed"})`}>
            <div className="mb-2 flex items-center gap-2 text-sm">
              <span>
                suggested_measure: <span className="font-medium">{detail.suggestion.suggested_measure}</span>
              </span>
              <span className="text-muted-foreground">confidence: {detail.suggestion.confidence}</span>
              {vacuousSuggestion && (
                <span className="text-xs font-medium text-destructive">⚠ inspect — looks vacuous (0 == 0)</span>
              )}
            </div>
            <div className="max-h-64 overflow-y-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-left text-muted-foreground">
                    <th className="py-1 pr-2 font-medium">member</th>
                    <th className="py-1 pr-2 text-right font-medium">value</th>
                    <th className="py-1 pr-2 font-medium">matched</th>
                    <th className="py-1 pr-2 text-right font-medium">diff</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.suggestion.evidence.map((e, i) => (
                    <tr key={i} className="border-t border-border/40">
                      <td className="py-1 pr-2">{e.member_path}</td>
                      <td className="py-1 pr-2 text-right tabular-nums">{e.value}</td>
                      <td className="py-1 pr-2 font-mono">{e.matched}</td>
                      <td className="py-1 pr-2 text-right tabular-nums">{e.diff}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>
        )}

        {detail.leaf_count > 1 && (
          <Section title="Leaf table (member_ids resolved)">
            <div className="max-h-80 overflow-y-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-left text-muted-foreground">
                    <th className="py-1 pr-2 font-medium">source path</th>
                    <th className="py-1 pr-2 font-medium">cell</th>
                    <th className="py-1 pr-2 text-right font-medium">value</th>
                    <th className="py-1 pr-2 font-medium">dims</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.member_leaves.map((leaf) => (
                    <tr key={leaf.transaction_id} className="border-t border-border/40">
                      <td className="py-1 pr-2">
                        <TxnLink txnId={leaf.transaction_id} params={params}>
                          {leaf.source_infile_path}
                        </TxnLink>
                      </td>
                      <td className="py-1 pr-2">{leaf.source_cell ?? "—"}</td>
                      <td className="py-1 pr-2 text-right tabular-nums">{leaf.value_formatted ?? "—"}</td>
                      <td className="py-1 pr-2 text-muted-foreground">
                        {Object.entries(leaf.dims)
                          .map(([k, v]) => `${k}=${v}`)
                          .join(" ")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>
        )}

        <Section title="Actions">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {["Accept", "Override measure ▾", "Resolve flag"].map((label) => (
              <button
                key={label}
                disabled
                title="deferred — review actions unlock in phase ⑨"
                className="cursor-not-allowed rounded border border-border px-2 py-1 text-muted-foreground opacity-50"
              >
                {label}
              </button>
            ))}
            <FlagBugButton
              caseId={caseId}
              refs={{ pattern_id: detail.pattern_id }}
              defaultCategory={detail.suggestion ? "bad_suggestion" : "wrong_measure"}
            />
          </div>
        </Section>
      </div>
    </div>
  );
}
