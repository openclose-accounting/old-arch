import { cn } from "@/lib/utils";
import type { Finding } from "@/lib/p3recon-types";

const SEVERITY_STYLES: Record<string, string> = {
  blocking: "bg-destructive/10 text-destructive border-destructive/20",
  warning: "bg-amber-500/10 text-amber-700 border-amber-500/20 dark:text-amber-400",
  cosmetic: "bg-muted text-muted-foreground border-border",
};

export function FindingsPanel({ findings }: { findings: Finding[] }) {
  if (findings.length === 0) {
    return <p className="text-sm text-muted-foreground">No findings above cosmetic severity.</p>;
  }
  return (
    <div className="space-y-2">
      {findings.map((f) => (
        <div
          key={`${f.file ?? ""}-${f.cell ?? ""}-${f.defect_class ?? f.seq}`}
          className="flex items-start gap-2 rounded-md border border-border p-2 text-sm"
        >
          <span
            className={cn(
              "shrink-0 rounded-full border px-1.5 py-0.5 text-[10px] font-medium uppercase",
              SEVERITY_STYLES[f.severity ?? "cosmetic"],
            )}
          >
            {f.severity}
          </span>
          <div>
            <div className="font-mono text-xs text-muted-foreground">
              {f.file} · {f.cell} · {f.defect_class}
            </div>
            {f.detail_text && <div className="text-foreground/90">{f.detail_text}</div>}
          </div>
        </div>
      ))}
    </div>
  );
}
