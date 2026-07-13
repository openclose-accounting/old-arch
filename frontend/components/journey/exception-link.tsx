import Link from "next/link";

import type { QueryParams } from "@/lib/url";

// Switches to Reconciliation tab and sets `exception` — the Exceptions &
// Client Questions board (phase ⑥) reads this param to scroll/highlight
// the row.
export function ExceptionLink({
  exceptionId,
  params,
  className,
  children,
}: {
  exceptionId: string;
  params: QueryParams;
  className?: string;
  children: React.ReactNode;
}) {
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) sp.set(key, value);
  }
  sp.set("tab", "reconciliation");
  sp.set("exception", exceptionId);
  sp.delete("txn");
  sp.delete("tie");
  sp.delete("pattern");
  return (
    <Link href={`?${sp.toString()}`} className={className ?? "hover:underline"}>
      {children}
    </Link>
  );
}
