import Link from "next/link";

import { JourneyPatternLink } from "@/components/journey/pattern-link";
import { TieLink } from "@/components/journey/tie-link";
import { TxnLink } from "@/components/journey/txn-link";
import type { Finding, FindingsResponse, FindingSeverity } from "@/lib/types";
import { hrefClosingFindings, type QueryParams } from "@/lib/url";

const SEVERITY_STYLE: Record<FindingSeverity, string> = {
  high: "bg-red-500",
  medium: "bg-amber-500",
  info: "bg-slate-400",
};

function FileLink({
  file,
  params,
  children,
}: {
  file: string;
  params: QueryParams;
  children: React.ReactNode;
}) {
  // owning screen for a file ref is the Pattern Board filtered to that file
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) sp.set(key, value);
  }
  sp.set("tab", "categorization");
  sp.set("file", file);
  sp.delete("findings");
  return (
    <Link href={`?${sp.toString()}`} className="hover:underline">
      {children}
    </Link>
  );
}

function FindingRow({ finding, params }: { finding: Finding; params: QueryParams }) {
  const { refs } = finding;
  // closing the panel when a ref link is followed, so the destination screen
  // isn't hidden behind the overlay
  const linkParams = { ...params, findings: undefined };
  return (
    <div className="space-y-1 border-t border-border py-2 text-sm">
      <div className="flex items-start gap-2">
        <span
          className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${SEVERITY_STYLE[finding.severity]}`}
          title={finding.severity}
        />
        <div className="min-w-0 flex-1">
          <div className="font-medium">{finding.title}</div>
          <div className="text-xs text-muted-foreground">
            {finding.phase} · {finding.kind}
          </div>
        </div>
      </div>
      {finding.description && (
        <p className="pl-4 text-xs text-muted-foreground">{finding.description}</p>
      )}
      <p className="pl-4 text-xs">{finding.suggested_action}</p>
      {(refs.pattern_ids.length > 0 ||
        refs.tie_ids.length > 0 ||
        refs.transaction_ids.length > 0 ||
        refs.files.length > 0) && (
        <div className="flex flex-wrap gap-x-3 gap-y-1 pl-4 text-xs text-blue-600 dark:text-blue-400">
          {refs.pattern_ids.map((pid) => (
            <JourneyPatternLink key={pid} patternId={pid} params={linkParams}>
              pattern {pid}
            </JourneyPatternLink>
          ))}
          {refs.tie_ids.map((tid) => (
            <TieLink key={tid} tieId={tid} params={linkParams}>
              tie {tid}
            </TieLink>
          ))}
          {refs.transaction_ids.map((txn) => (
            <TxnLink key={txn} txnId={txn} params={linkParams}>
              txn {txn}
            </TxnLink>
          ))}
          {refs.files.map((file) => (
            <FileLink key={file} file={file} params={linkParams}>
              {file}
            </FileLink>
          ))}
        </div>
      )}
      <div className="pl-4 font-mono text-[11px] text-muted-foreground">
        {finding.for_agent.read.join("  ·  ")}
      </div>
    </div>
  );
}

export function FindingsPanel({
  findings,
  params,
}: {
  findings: FindingsResponse;
  params: QueryParams;
}) {
  const { summary } = findings;
  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <Link
        href={hrefClosingFindings(params)}
        aria-label="close"
        className="absolute inset-0 bg-black/30"
      />
      <div className="relative flex h-full w-full max-w-2xl flex-col overflow-y-auto border-l border-border bg-background p-4 shadow-xl">
        <div className="mb-2 flex items-start justify-between gap-4">
          <div>
            <div className="text-lg font-semibold">Findings · {summary.total}</div>
            <div className="text-xs text-muted-foreground">
              derived from the pipeline artifacts on every refresh — also on disk at{" "}
              <span className="font-mono">client/audit/findings.json</span>
            </div>
          </div>
          <Link
            href={hrefClosingFindings(params)}
            className="text-sm text-muted-foreground hover:text-foreground"
          >
            close ✕
          </Link>
        </div>
        <table className="mb-3 w-fit text-xs">
          <thead>
            <tr className="text-muted-foreground">
              <th className="pr-4 text-left font-normal" />
              <th className="pr-4 text-right font-normal">high</th>
              <th className="pr-4 text-right font-normal">medium</th>
              <th className="text-right font-normal">info</th>
            </tr>
          </thead>
          <tbody>
            {(["p3", "p4"] as const).map((phase) => (
              <tr key={phase}>
                <td className="pr-4">{phase === "p3" ? "categorization (p3)" : "reconciliation (p4)"}</td>
                <td className="pr-4 text-right">{summary.counts[phase].high}</td>
                <td className="pr-4 text-right">{summary.counts[phase].medium}</td>
                <td className="text-right">{summary.counts[phase].info}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div>
          {findings.findings.map((f) => (
            <FindingRow key={f.finding_id} finding={f} params={params} />
          ))}
        </div>
      </div>
    </div>
  );
}
