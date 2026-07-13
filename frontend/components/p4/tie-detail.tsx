import Link from "next/link";

import { InstanceValueCell } from "@/components/p4/instance-value-cell";
import { TranscriptLink } from "@/components/p4/transcript-link";
import type { TieDetail as TieDetailData } from "@/lib/types";
import { hrefClosingTie, type QueryParams } from "@/lib/url";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="border-t border-border pt-3">
      <div className="mb-2 text-xs font-medium tracking-wide text-muted-foreground uppercase">{title}</div>
      {children}
    </div>
  );
}

function sideLabel(side: TieDetailData["lhs"]): string {
  const measures = side.measures.length > 1 ? `Σ (${side.measures.join(" + ")})` : side.measures[0];
  const shift = side.period_shift_days ? ` (shifted ${side.period_shift_days}d)` : "";
  const agg = side.agg ? ` [${side.agg}]` : "";
  return `${measures}${agg}${shift} — from ${side.source_file_name}`;
}

function instanceKey(dims: Record<string, string | null>): string {
  return Object.entries(dims)
    .map(([k, v]) => `${k}=${v}`)
    .join(" ");
}

// planner's rationale renders verbatim, labeled as the model's own words —
// same voice-separation rule as p3's flag_description vs. code-generated
// hints (p4-audit-ui-spec.md §Screen R2).
function RationaleText({ children }: { children: React.ReactNode }) {
  return (
    <div className="rounded border border-blue-200 bg-blue-50 px-2 py-1.5 text-sm text-blue-900 dark:border-blue-900 dark:bg-blue-950 dark:text-blue-200">
      <span className="mr-1 text-xs font-medium uppercase text-blue-600 dark:text-blue-400">
        planner&apos;s rationale
      </span>
      &ldquo;{children}&rdquo;
    </div>
  );
}

export function TieDetail({
  caseId,
  detail,
  params,
}: {
  caseId: string;
  detail: TieDetailData;
  params: QueryParams;
}) {
  const instances = [...detail.instances].sort((a, b) =>
    instanceKey(a.dims).localeCompare(instanceKey(b.dims)),
  );

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <Link href={hrefClosingTie(params)} aria-label="close" className="absolute inset-0 bg-black/30" />
      <div className="relative flex h-full w-full max-w-3xl flex-col overflow-y-auto border-l border-border bg-background p-4 shadow-xl">
        <div className="mb-1 flex items-start justify-between gap-4">
          <div>
            <div className="text-sm text-muted-foreground">{detail.tie_type}</div>
            <div className="text-lg font-semibold">
              {detail.tie_id}{" "}
              <span
                className={
                  detail.status === "confirmed"
                    ? "text-emerald-600 dark:text-emerald-400"
                    : detail.status === "rejected"
                      ? "text-destructive"
                      : "text-muted-foreground"
                }
              >
                {detail.status === "confirmed" && "●"}
                {detail.status === "rejected" && "✕"}
                {detail.status === "insufficient" && "◌"} {detail.status}
              </span>
              {detail.retry && <span className="ml-2 text-sm text-muted-foreground">({detail.retry})</span>}
            </div>
          </div>
          <Link href={hrefClosingTie(params)} className="text-sm text-muted-foreground hover:text-foreground">
            [× close]
          </Link>
        </div>

        <Section title="LHS / RHS">
          <div className="space-y-1 text-sm">
            <div>
              <span className="text-muted-foreground">LHS </span>
              {sideLabel(detail.lhs)}
            </div>
            <div>
              <span className="text-muted-foreground">RHS </span>
              {sideLabel(detail.rhs)}
            </div>
            <div className="text-xs text-muted-foreground">
              align on: {detail.align_on.join(", ")} · tolerance:{" "}
              {detail.tolerance.policy} ({detail.tolerance_label ?? "—"})
            </div>
          </div>
        </Section>

        <Section title="Planner rationale">
          <RationaleText>{detail.rationale}</RationaleText>
        </Section>

        {detail.status === "insufficient" && (
          <div className="mt-3 rounded border border-amber-200 bg-amber-50 px-2 py-1.5 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200">
            ⚠ insufficient — only {detail.checked} checked instance{detail.checked === 1 ? "" : "s"}
            {detail.one_sided > 0 && `, one_sided: ${detail.one_sided}`}. Likely cause: the two sides
            don&apos;t share a common alignment grain, or one side&apos;s data is missing/unassigned for
            most periods — see the instance rows below.
          </div>
        )}

        <Section title={`Instances (${instances.length})`}>
          <div className="max-h-96 overflow-y-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-muted-foreground">
                  <th className="py-1 pr-2 font-medium">{detail.align_on.join("/")}</th>
                  <th className="py-1 pr-2 text-right font-medium">lhs Σ</th>
                  <th className="py-1 pr-2 text-right font-medium">rhs Σ</th>
                  <th className="py-1 pr-2 text-right font-medium">diff</th>
                  <th className="py-1 pr-2 font-medium">status</th>
                </tr>
              </thead>
              <tbody>
                {instances.map((instance, i) => (
                  <tr
                    key={i}
                    className={
                      "border-t border-border/40 " +
                      (instance.status === "one_sided" ? "bg-amber-50 dark:bg-amber-950/40" : "")
                    }
                  >
                    <td className="py-1 pr-2">{instanceKey(instance.dims)}</td>
                    <td className="py-1 pr-2 text-right">
                      <InstanceValueCell value={instance.lhs_value} facts={instance.lhs_facts} />
                    </td>
                    <td className="py-1 pr-2 text-right">
                      <InstanceValueCell value={instance.rhs_value} facts={instance.rhs_facts} />
                    </td>
                    <td className="py-1 pr-2 text-right tabular-nums">
                      {instance.diff !== null ? instance.diff.toFixed(2) : "—"}
                    </td>
                    <td className="py-1 pr-2 font-medium">
                      {instance.status === "mismatch" && <span className="text-destructive">✕ mismatch</span>}
                      {instance.status === "match" && "match"}
                      {instance.status === "within_tolerance" && "within_tolerance"}
                      {instance.status === "one_sided" && (
                        <span className="font-semibold text-amber-700 dark:text-amber-400">one_sided</span>
                      )}
                      {instance.explained_by && (
                        <span className="ml-1 text-muted-foreground">({instance.explained_by})</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>

        <Section title="Actions">
          <div className="flex flex-wrap items-center gap-3 text-xs">
            <TranscriptLink caseId={caseId} kind="planner" />
            <button
              disabled
              title="deferred — Bug Board lands in phase ⑧"
              className="cursor-not-allowed rounded border border-border px-2 py-1 text-muted-foreground opacity-50"
            >
              🐛 Flag as bug
            </button>
          </div>
        </Section>
      </div>
    </div>
  );
}
