"use client";

import { useState } from "react";

import type { ResolvedFact } from "@/lib/types";

// "Every lhs Σ / rhs Σ cell is clickable → a popover listing the lhs_ids/
// rhs_ids behind it with each fact's source_infile_path and value" —
// p4-spec §Screen R2. journey link is a stub until Phase ⑤ builds it.
export function InstanceValueCell({
  value,
  facts,
}: {
  value: number | null;
  facts: ResolvedFact[] | undefined;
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
            <div key={f.transaction_id} className="flex justify-between gap-2 border-b border-border/40 py-0.5 last:border-none">
              <span className="truncate" title={f.transaction_id}>
                {f.source_infile_path}
              </span>
              <span className="tabular-nums text-muted-foreground">{f.value}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
