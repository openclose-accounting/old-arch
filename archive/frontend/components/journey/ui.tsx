// Shared building blocks for the Transaction Information sub-components
// (path-detail, pattern-information, measure-information) — kept in one
// place so the three panels stay visually consistent.

export function Section({ title, children }: { title: string; children: React.ReactNode }) {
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
export function LlmText({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="rounded border border-blue-200 bg-blue-50 px-2 py-1.5 text-sm text-blue-900 dark:border-blue-900 dark:bg-blue-950 dark:text-blue-200">
      <span className="mr-1 text-xs font-medium uppercase text-blue-600 dark:text-blue-400">{label}</span>
      &ldquo;{children}&rdquo;
    </div>
  );
}

export function CodeText({ children }: { children: React.ReactNode }) {
  return <div className="rounded border border-border bg-muted px-2 py-1.5 font-mono text-xs">{children}</div>;
}

export function Stage({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-3 text-sm">
      <span className="w-32 shrink-0 text-muted-foreground">{label}</span>
      <div className="flex-1">{children}</div>
    </div>
  );
}
