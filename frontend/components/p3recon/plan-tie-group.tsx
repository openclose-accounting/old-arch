import { cn } from "@/lib/utils";
import type { P3ReconTie, PlanStatusEntry } from "@/lib/p3recon-types";

import { TieCard } from "./tie-card";

const STATUS_STYLES: Record<string, string> = {
  tied: "bg-primary/10 text-primary border-primary/20",
  tied_with_open_exception: "bg-amber-500/10 text-amber-700 border-amber-500/20 dark:text-amber-400",
  waived: "bg-muted text-muted-foreground border-border",
  missing_document: "bg-destructive/10 text-destructive border-destructive/20",
  open_exception: "bg-amber-500/10 text-amber-700 border-amber-500/20 dark:text-amber-400",
  proposed: "bg-muted text-muted-foreground border-border",
};

const STATUS_LABELS: Record<string, string> = {
  tied: "Tied",
  tied_with_open_exception: "Open exception",
  waived: "Waived",
  missing_document: "Missing document",
  open_exception: "Open exception",
  proposed: "Proposed",
};

// One coverage-plan entry with its tie nested as a visible child (a plan
// entry currently carries at most one `proposal` tie id — schema-verified
// against cases/chua-a-2026-02/p3/session-0/snapshot/session.json — so this is a
// 1-parent : 0-or-1-child relationship, rendered as an indented, connected
// child card rather than a second, disconnected list).
export function PlanTieGroup({
  planId,
  entry,
  tie,
}: {
  planId: string;
  entry: PlanStatusEntry;
  tie: P3ReconTie | null;
}) {
  return (
    // accent outline + left rail so each plan entry reads as one block —
    // the status colours inside are semantic (tied/waived/missing) and can't
    // double as the structural separator.
    <div className="overflow-hidden rounded-lg border border-workspace-accent/70 border-l-4 border-l-workspace-accent">
      <div
        className={cn(
          "flex items-center justify-between gap-2 px-3 py-2 text-xs",
          STATUS_STYLES[entry.status] ?? STATUS_STYLES.proposed,
        )}
      >
        <div>
          <span className="font-mono text-[10px] uppercase tracking-wide opacity-70">{planId}</span>
          <span className="ml-2 font-medium">{entry.family}</span>
        </div>
        <span className="shrink-0">{STATUS_LABELS[entry.status] ?? entry.status}</span>
      </div>
      {entry.note && (
        <div className="border-t border-border/60 px-3 py-1.5 text-xs text-muted-foreground">{entry.note}</div>
      )}
      {entry.proposal && (
        <div className="relative border-t border-border bg-muted/20 py-3 pl-7 pr-3">
          <div className="absolute left-3.5 top-0 bottom-0 w-px bg-workspace-accent" aria-hidden />
          {tie ? (
            <TieCard tie={tie} />
          ) : (
            <p className="text-xs text-muted-foreground">Proposal {entry.proposal} — outcome not available yet.</p>
          )}
        </div>
      )}
    </div>
  );
}
