import Link from "next/link";

// Overview's Actions section (docs/frontend/specs.md) — a place for
// case-level actions that aren't tab content. "Files" is the first one:
// browse the client's source files and open a read-only p1 demo view.
export function ActionsPanel({ caseId }: { caseId: string }) {
  return (
    <div className="rounded-lg border border-border p-4">
      <div className="mb-3 text-base font-semibold text-foreground">Actions</div>
      <div className="flex flex-wrap gap-2">
        <Link
          href={`/case/${caseId}/files`}
          className="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-muted"
        >
          Files
        </Link>
      </div>
    </div>
  );
}
