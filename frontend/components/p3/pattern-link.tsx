import Link from "next/link";

import { hrefOpeningPattern, type QueryParams } from "@/lib/url";

// The click-through invariant (client-design.md §Frontend shape): anywhere a
// pattern_id is rendered, it's a link into Pattern Detail (Screen 2). Grid
// (Screen 2c) branching is Pattern Board's own concern since that's where
// siblings are known; this is the plain fallback used everywhere else a
// pattern_id shows up (Measure Board, suggestion evidence, leaf tables).
export function PatternLink({
  patternId,
  params,
  className,
  children,
}: {
  patternId: string;
  params: QueryParams;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <Link href={hrefOpeningPattern(params, patternId)} className={className ?? "hover:underline"}>
      {children}
    </Link>
  );
}
