import Link from "next/link";

import { hrefTogglingFile, type QueryParams } from "@/lib/url";

export function Chip({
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

// Shared between Data List (via PatternFilterChips) and Measure Board, so
// switching "Group by: Pattern | Measure" keeps the same file filter and
// toggle behavior in both views.
export function FileFilterChips({ files, params }: { files: string[]; params: QueryParams }) {
  return (
    <div className="flex items-center gap-1.5 text-xs">
      <span className="text-muted-foreground">file:</span>
      {files.map((file) => (
        <Chip key={file} href={hrefTogglingFile(params, file)} active={params.file === file}>
          {file}
        </Chip>
      ))}
    </div>
  );
}
