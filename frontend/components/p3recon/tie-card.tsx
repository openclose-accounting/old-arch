import { cn } from "@/lib/utils";
import type { P3ReconTie } from "@/lib/p3recon-types";

const VERDICT_STYLES: Record<string, string> = {
  MATCHED: "bg-primary/10 text-primary border-primary/20",
  MATCHED_WITH_EXPLANATIONS: "bg-primary/10 text-primary border-primary/20",
  LABEL_MISMATCH_RESOLVED: "bg-primary/10 text-primary border-primary/20",
  STRUCTURAL_MISPARSE_RESOLVED: "bg-primary/10 text-primary border-primary/20",
  GENUINE_VARIANCE: "bg-amber-500/10 text-amber-700 border-amber-500/20 dark:text-amber-400",
  TAXONOMY_GAP: "bg-destructive/10 text-destructive border-destructive/20",
  BUDGET_EXHAUSTED: "bg-amber-500/10 text-amber-700 border-amber-500/20 dark:text-amber-400",
  PARKED: "bg-muted text-muted-foreground border-border",
  INVALID_OUTCOME: "bg-destructive/10 text-destructive border-destructive/20",
};

function formatAmount(n: number | null | undefined) {
  if (n === null || n === undefined) return "—";
  return n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function TieCard({ tie }: { tie: P3ReconTie }) {
  const { outcome, dispatch } = tie;
  const verdictStyle = VERDICT_STYLES[outcome.verdict] ?? "bg-muted text-muted-foreground border-border";
  const residuals = outcome.residuals ?? [];
  const explained = outcome.explained ?? [];
  const sheets = dispatch.sheets ?? [];

  return (
    <div className="rounded-lg border border-border border-l-4 border-l-workspace-accent bg-background p-4">
      <div className="flex items-center justify-between">
        <span className="font-mono text-sm font-medium text-foreground">{tie.proposal_id}</span>
        <span className={cn("rounded-full border px-2 py-0.5 text-xs font-medium", verdictStyle)}>
          {outcome.verdict.replaceAll("_", " ")}
        </span>
      </div>

      {/* what's actually being compared — the sheets a tie worker read on
          each side, straight from the dispatch packet (not a paraphrase) */}
      {sheets.length > 0 && (
        <div className="mt-1 text-xs text-muted-foreground">
          matching{" "}
          <span className="font-mono text-foreground">
            {sheets.map((s, i) => (
              <span key={s}>
                {i > 0 && <span className="mx-1 text-muted-foreground">↔</span>}
                {s}
              </span>
            ))}
          </span>
        </div>
      )}

      {outcome.match && (
        <div className="mt-1 text-sm text-muted-foreground">
          match <span className="font-mono text-foreground">{outcome.match}</span>
          {outcome.lhs_sum !== undefined && outcome.rhs_sum !== undefined && (
            <>
              {" "}
              · sums <span className="font-mono text-foreground">{formatAmount(outcome.lhs_sum)}</span> /{" "}
              <span className="font-mono text-foreground">{formatAmount(outcome.rhs_sum)}</span>
            </>
          )}
        </div>
      )}
      {outcome.narrative && <p className="mt-2 text-sm text-foreground/90">{outcome.narrative}</p>}
      {outcome.scoped_question && (
        <p className="mt-2 rounded-md bg-destructive/5 p-2 text-sm text-destructive">
          {outcome.scoped_question}
        </p>
      )}
      {outcome.question && (
        <p className="mt-2 rounded-md bg-muted p-2 text-sm text-muted-foreground">
          Parked: {outcome.question}
        </p>
      )}
      {explained.length > 0 && (
        <div className="mt-3">
          <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Explained ({explained.length})
          </div>
          <div className="text-[11px] text-muted-foreground">
            Days that didn&apos;t match exactly, but the gap has a known, verified cause — shown after each day.
          </div>
          <ul className="mt-1 space-y-0.5 text-xs">
            {explained.map((e) => (
              <li key={e.day} className="flex justify-between font-mono">
                <span>{e.day}</span>
                <span>{formatAmount(e.diff)}</span>
                <span className="text-muted-foreground">{e.explained_by}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {residuals.length > 0 && (
        <div className="mt-3">
          <div className="text-xs font-medium uppercase tracking-wide text-destructive">
            Residual ({residuals.length})
          </div>
          <div className="text-[11px] text-muted-foreground">
            Days that still don&apos;t match and have no known cause yet — the amount left over after everything
            explained above is accounted for. These are the ones that need a human look.
          </div>
          <ul className="mt-1 space-y-0.5 text-xs">
            {residuals.map((r) => (
              <li key={r.day} className="flex justify-between font-mono">
                <span>{r.day}</span>
                <span>{formatAmount(r.diff)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
