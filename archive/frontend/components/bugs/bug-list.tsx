"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { ExceptionLink } from "@/components/journey/exception-link";
import { JourneyPatternLink } from "@/components/journey/pattern-link";
import { TieLink } from "@/components/journey/tie-link";
import { apiUrl } from "@/lib/api";
import type { Bug, BugExportResponse } from "@/lib/types";
import type { QueryParams } from "@/lib/url";

function RefChip({ bug, params }: { bug: Bug; params: QueryParams }) {
  const cls = "font-mono text-xs text-blue-600 hover:underline dark:text-blue-400";
  if (bug.refs.pattern_id) {
    return (
      <JourneyPatternLink patternId={bug.refs.pattern_id} params={params} className={cls}>
        pattern {bug.refs.pattern_id}
      </JourneyPatternLink>
    );
  }
  if (bug.refs.tie_id) {
    return (
      <TieLink tieId={bug.refs.tie_id} params={params} className={cls}>
        tie {bug.refs.tie_id}
      </TieLink>
    );
  }
  return (
    <ExceptionLink exceptionId={bug.refs.exception_id!} params={params} className={cls}>
      exception {bug.refs.exception_id}
    </ExceptionLink>
  );
}

export function BugList({
  caseId,
  bugs,
  params,
}: {
  caseId: string;
  bugs: Bug[];
  params: QueryParams;
}) {
  const router = useRouter();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [exportResult, setExportResult] = useState<BugExportResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [copied, setCopied] = useState(false);

  function toggle(bugId: string) {
    const next = new Set(selected);
    if (next.has(bugId)) next.delete(bugId);
    else next.add(bugId);
    setSelected(next);
  }

  async function setStatus(bugId: string, status: "open" | "closed") {
    await fetch(apiUrl(`/cases/${caseId}/bugs/${bugId}`), {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    router.refresh();
  }

  async function exportBugs() {
    setPending(true);
    setError(null);
    try {
      // selection empty = every open bug (the API's default)
      const body = selected.size > 0 ? { bug_ids: Array.from(selected) } : {};
      const res = await fetch(apiUrl(`/cases/${caseId}/bugs/export`), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const detail = await res.json().catch(() => null);
        throw new Error(detail?.detail ?? `export failed: ${res.status}`);
      }
      setExportResult(await res.json());
      router.refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setPending(false);
    }
  }

  async function copyMarkdown() {
    if (!exportResult) return;
    await navigator.clipboard.writeText(exportResult.markdown);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  return (
    <div className="space-y-3">
      <div className="divide-y divide-border border-y border-border">
        {bugs.map((bug) => (
          <div key={bug.bug_id} className="flex items-start gap-3 py-2 text-sm">
            <input
              type="checkbox"
              checked={selected.has(bug.bug_id)}
              onChange={() => toggle(bug.bug_id)}
              className="mt-1"
              aria-label={`select ${bug.bug_id}`}
            />
            <div className="min-w-0 flex-1 space-y-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs text-muted-foreground">{bug.bug_id}</span>
                <RefChip bug={bug} params={params} />
                <span className="rounded bg-muted px-1.5 py-0.5 text-xs">{bug.category}</span>
                {bug.status === "closed" && (
                  <span className="text-xs text-muted-foreground">closed</span>
                )}
                {bug.exported_at && (
                  <span className="text-xs text-muted-foreground" title={bug.exported_at}>
                    exported
                  </span>
                )}
              </div>
              <div className="font-medium">{bug.title}</div>
              {bug.description && (
                <div className="text-xs text-muted-foreground">{bug.description}</div>
              )}
              <details className="text-xs">
                <summary className="cursor-pointer text-muted-foreground">
                  snapshot (frozen at flag time)
                </summary>
                <pre className="mt-1 max-h-64 overflow-auto rounded bg-muted p-2 text-[11px]">
                  {JSON.stringify(bug.snapshot, null, 2)}
                </pre>
              </details>
            </div>
            <button
              onClick={() => setStatus(bug.bug_id, bug.status === "open" ? "closed" : "open")}
              className="shrink-0 rounded border border-border px-2 py-0.5 text-xs text-muted-foreground hover:text-foreground"
            >
              {bug.status === "open" ? "close" : "reopen"}
            </button>
          </div>
        ))}
      </div>

      <div className="flex items-center gap-3">
        <button
          onClick={exportBugs}
          disabled={pending || bugs.length === 0}
          className="rounded border border-border px-3 py-1.5 text-sm font-medium hover:bg-accent disabled:cursor-not-allowed disabled:opacity-50"
        >
          {pending
            ? "Exporting…"
            : selected.size > 0
              ? `Export ${selected.size} selected as Claude Code prompt`
              : "Export all open as Claude Code prompt"}
        </button>
        {error && <span className="text-xs text-destructive">{error}</span>}
      </div>

      {exportResult && (
        <div className="space-y-2 rounded border border-border p-3">
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>
              persisted to <span className="font-mono">{exportResult.path}</span> — point a Claude
              Code session at that file, or copy below
            </span>
            <button
              onClick={copyMarkdown}
              className="rounded border border-border px-2 py-0.5 hover:bg-accent"
            >
              {copied ? "copied!" : "copy markdown"}
            </button>
          </div>
          <pre className="max-h-96 overflow-auto rounded bg-muted p-2 text-xs whitespace-pre-wrap">
            {exportResult.markdown}
          </pre>
        </div>
      )}
    </div>
  );
}
