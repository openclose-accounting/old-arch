import Link from "next/link";

import { activeStatuses, hrefSettingParam, hrefTogglingFile, hrefTogglingStatus, type QueryParams } from "@/lib/url";

const STATUSES = [
  { key: "assigned", label: "clean" },
  { key: "flagged", label: "flagged" },
  { key: "skipped", label: "skip" },
] as const;

function Chip({
  href,
  active,
  children,
}: {
  href: string;
  active: boolean;
  children: React.ReactNode;
}) {
  return (
    <Link
      href={href}
      className={
        "rounded-full border px-2 py-0.5 text-xs " +
        (active
          ? "border-foreground bg-foreground text-background"
          : "border-border text-muted-foreground hover:border-foreground hover:text-foreground")
      }
    >
      {children}
    </Link>
  );
}

// file/status/hinted/has-suggestion filters, per p3-spec §Screen 1 — pure
// href toggles, no client JS needed (mirrors CaseSummary's segment links).
export function PatternFilterChips({ files, params }: { files: string[]; params: QueryParams }) {
  const active = activeStatuses(params);

  return (
    <div className="flex flex-wrap items-center gap-4 text-xs">
      <div className="flex items-center gap-1.5">
        <span className="text-muted-foreground">file:</span>
        {files.map((file) => (
          <Chip key={file} href={hrefTogglingFile(params, file)} active={params.file === file}>
            {file}
          </Chip>
        ))}
      </div>

      <div className="flex items-center gap-1.5">
        <span className="text-muted-foreground">status:</span>
        {STATUSES.map((s) => (
          <Chip key={s.key} href={hrefTogglingStatus(params, s.key)} active={active.has(s.key)}>
            {s.label}
          </Chip>
        ))}
      </div>

      <div className="flex items-center gap-1.5">
        <span className="text-muted-foreground">hinted:</span>
        {(["yes", "no"] as const).map((v) => (
          <Chip
            key={v}
            href={hrefSettingParam(params, "hinted", params.hinted === v ? undefined : v)}
            active={params.hinted === v}
          >
            {v}
          </Chip>
        ))}
      </div>

      <div className="flex items-center gap-1.5">
        <span className="text-muted-foreground">has suggestion:</span>
        {(["yes", "no"] as const).map((v) => (
          <Chip
            key={v}
            href={hrefSettingParam(params, "has_suggestion", params.has_suggestion === v ? undefined : v)}
            active={params.has_suggestion === v}
          >
            {v}
          </Chip>
        ))}
      </div>
    </div>
  );
}
