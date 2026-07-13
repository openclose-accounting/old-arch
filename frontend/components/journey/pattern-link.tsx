import Link from "next/link";

import type { QueryParams } from "@/lib/url";

// Same click-through rule as components/p3/pattern-link.tsx, but switches
// to the Categorization tab first — this variant is for links originating
// from the Journey overlay, which can be open on top of any tab.
export function JourneyPatternLink({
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
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) sp.set(key, value);
  }
  sp.set("tab", "categorization");
  sp.set("pattern", patternId);
  sp.delete("txn");
  sp.delete("tie");
  sp.delete("grid_file");
  sp.delete("grid_tab");
  return (
    <Link href={`?${sp.toString()}`} className={className ?? "hover:underline"}>
      {children}
    </Link>
  );
}
