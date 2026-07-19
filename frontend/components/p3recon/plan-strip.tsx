import { cn } from "@/lib/utils";
import type { P3ReconSession } from "@/lib/p3recon-types";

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

export function PlanStrip({ session }: { session: P3ReconSession }) {
  const entries = Object.entries(session.plan_status);
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-medium text-foreground">Coverage plan</h2>
        <span className="text-xs text-muted-foreground">
          {entries.length} entries · every entry terminal
        </span>
      </div>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        {entries.map(([id, entry]) => (
          <div
            key={id}
            className={cn(
              "rounded-lg border px-3 py-2 text-xs",
              STATUS_STYLES[entry.status] ?? STATUS_STYLES.proposed,
            )}
          >
            <div className="font-mono text-[10px] uppercase tracking-wide opacity-70">{id}</div>
            <div className="mt-0.5 font-medium">{entry.family}</div>
            <div className="mt-1 flex items-center justify-between">
              <span>{STATUS_LABELS[entry.status] ?? entry.status}</span>
              {entry.proposal && <span className="font-mono opacity-70">{entry.proposal}</span>}
            </div>
            {entry.note && <div className="mt-1 opacity-80">{entry.note}</div>}
          </div>
        ))}
      </div>
    </div>
  );
}
