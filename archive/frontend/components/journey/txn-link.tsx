import Link from "next/link";

import { hrefOpeningTxn, type QueryParams } from "@/lib/url";

// The click-through invariant's terminus component: any transaction_id
// rendered anywhere becomes a link into the Transaction Journey overlay,
// reachable from any tab (audit-ui-shared.md §Transaction Journey).
export function TxnLink({
  txnId,
  params,
  className,
  children,
}: {
  txnId: string;
  params: QueryParams;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <Link href={hrefOpeningTxn(params, txnId)} className={className ?? "hover:underline"}>
      {children}
    </Link>
  );
}
