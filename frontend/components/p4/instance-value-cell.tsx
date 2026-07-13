"use client";

import { useState } from "react";

import { TxnLink } from "@/components/journey/txn-link";
import type { ResolvedFact } from "@/lib/types";
import type { QueryParams } from "@/lib/url";

// "Every lhs Σ / rhs Σ cell is clickable → a popover listing the lhs_ids/
// rhs_ids behind it with each fact's source_infile_path and value" —
// p4-spec §Screen R2, each fact id linking to its Transaction Journey.
export function InstanceValueCell({
  value,
  facts,
  params,
}: {
  value: number | null;
  facts: ResolvedFact[] | undefined;
  params: QueryParams;
}) {
  const [open, setOpen] = useState(false);

  if (value === null || !facts || facts.length === 0) {
    return <span className="text-muted-foreground">—</span>;
  }

  return (
    <div className="relative inline-block">
      <button onClick={() => setOpen(!open)} className="tabular-nums hover:underline">
        {value.toLocaleString(undefined, { minimumFractionDigits: 2 })}
      </button>
      {open && (
        <div className="absolute right-0 z-10 mt-1 w-64 rounded border border-border bg-background p-2 text-left text-xs shadow-lg">
          {facts.map((f) => (
            <div
              key={f.transaction_id}
              className="flex justify-between gap-2 border-b border-border/40 py-0.5 last:border-none"
            >
              <TxnLink txnId={f.transaction_id} params={params} className="truncate hover:underline">
                {f.source_infile_path}
              </TxnLink>
              <span className="tabular-nums text-muted-foreground">{f.value}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
