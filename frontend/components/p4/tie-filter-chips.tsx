import Link from "next/link";

import { activeTieStatuses, hrefSettingParam, hrefTogglingTieStatus, type QueryParams } from "@/lib/url";

const STATUSES = ["confirmed", "rejected", "insufficient"] as const;

function Chip({ href, active, children }: { href: string; active: boolean; children: React.ReactNode }) {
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

export function TieFilterChips({
  tieTypes,
  files,
  params,
}: {
  tieTypes: string[];
  files: string[];
  params: QueryParams;
}) {
  const active = activeTieStatuses(params);

  return (
    <div className="flex flex-wrap items-center gap-4 text-xs">
      <div className="flex items-center gap-1.5">
        <span className="text-muted-foreground">status:</span>
        {STATUSES.map((s) => (
          <Chip key={s} href={hrefTogglingTieStatus(params, s)} active={active.has(s)}>
            {s}
          </Chip>
        ))}
      </div>

      <div className="flex items-center gap-1.5">
        <span className="text-muted-foreground">type:</span>
        {tieTypes.map((t) => (
          <Chip
            key={t}
            href={hrefSettingParam(params, "tie_type", params.tie_type === t ? undefined : t)}
            active={params.tie_type === t}
          >
            {t}
          </Chip>
        ))}
      </div>

      <div className="flex items-center gap-1.5">
        <span className="text-muted-foreground">file:</span>
        {files.map((f) => (
          <Chip
            key={f}
            href={hrefSettingParam(params, "tie_file", params.tie_file === f ? undefined : f)}
            active={params.tie_file === f}
          >
            {f}
          </Chip>
        ))}
      </div>

      <div className="flex items-center gap-1.5">
        <span className="text-muted-foreground">has exceptions:</span>
        {(["yes", "no"] as const).map((v) => (
          <Chip
            key={v}
            href={hrefSettingParam(params, "has_exceptions", params.has_exceptions === v ? undefined : v)}
            active={params.has_exceptions === v}
          >
            {v}
          </Chip>
        ))}
      </div>
    </div>
  );
}
