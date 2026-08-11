import { TONE_DEEP, toneForVerdict, type PlanTone } from "@/lib/plan-tone";
import type { P3ReconTie } from "@/lib/p3recon-types";
import { cn } from "@/lib/utils";

function formatAmount(n: number | null | undefined) {
  if (n === null || n === undefined) return "—";
  return n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

// `tone` comes from the parent plan entry's status when there is one, so the
// badge matches the header above it — a plan still at "open exception" keeps a
// yellow badge even though the tie's own verdict resolved to MATCHED WITH
// EXPLANATIONS. Ties rendered outside a plan have no parent to inherit from
// and fall back to their verdict.
export function TieCard({ tie, tone }: { tie: P3ReconTie; tone?: PlanTone }) {
  const { outcome, dispatch } = tie;
  const verdictStyle = TONE_DEEP[tone ?? toneForVerdict(outcome.verdict)];
  const residuals = outcome.residuals ?? [];
  const explained = outcome.explained ?? [];
  const sheets = dispatch.sheets ?? [];

  return (
    <div className="rounded-lg border border-border bg-background p-4">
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
