import Link from "next/link";

import { hrefOpeningTie, type QueryParams } from "@/lib/url";

// Click-through invariant: any tie_id rendered anywhere (journey cards,
// exception rows) opens Tie Detail, switching to the Reconciliation tab if
// needed so the destination actually exists on screen.
export function TieLink({
  tieId,
  params,
  className,
  children,
}: {
  tieId: string;
  params: QueryParams;
  className?: string;
  children: React.ReactNode;
}) {
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) sp.set(key, value);
  }
  sp.set("tab", "reconciliation");
  sp.set("tie", tieId);
  sp.delete("txn");
  sp.delete("pattern");
  sp.delete("grid_file");
  sp.delete("grid_tab");
  return (
    <Link href={`?${sp.toString()}`} className={className ?? "hover:underline"}>
      {children}
    </Link>
  );
}
