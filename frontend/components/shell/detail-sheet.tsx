import Link from "next/link";

import { hrefClosingDetailSheet, type QueryParams } from "@/lib/url";

// The single physical slide-over sheet for both Transaction Template
// Information and Transaction Information — selecting a cell in Source File
// Demo (or Data List) can open either or both at once (see
// hrefSelectingCell/hrefSelectingTemplate), and they render stacked inside
// one sheet rather than two overlapping full-screen overlays. The sheet owns
// the only close controls (backdrop click and the sticky [x close] link);
// closing it closes both sections at once — neither section has its own.
export function DetailSheet({ params, children }: { params: QueryParams; children: React.ReactNode }) {
  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <Link
        href={hrefClosingDetailSheet(params)}
        aria-label="close"
        className="absolute inset-0 bg-black/30"
      />
      <div className="relative flex h-full w-full max-w-2xl flex-col divide-y divide-border overflow-y-auto border-l border-border bg-background shadow-xl">
        <Link
          href={hrefClosingDetailSheet(params)}
          className="sticky top-0 z-10 flex justify-end bg-background px-4 py-2 text-sm text-muted-foreground hover:text-foreground"
        >
          [× close]
        </Link>
        {children}
      </div>
    </div>
  );
}
