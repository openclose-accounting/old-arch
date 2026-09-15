import { ParamLink } from "@/components/workspace/param-link";
import type { UnmatchedItem } from "@/lib/types";
import { hrefOpeningTxn, type QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

// DEMO-VIDEO BRANCH ONLY — real relationships carry `unmatched` as a count.
// These fixtures also carry the actual lines behind that count
// (`lib/demo/mock-workspace.ts`), so this renders one small card per
// unmatched transaction rather than a sentence. Each card opens the same
// transaction sheet a real one would (`sheets.tsx`'s `TransactionSheet`).

function TransactionCard({ item, params }: { item: UnmatchedItem; params: QueryParams }) {
  const negative = item.amount < 0;
  return (
    <ParamLink
      href={hrefOpeningTxn(params, item.transaction_id)}
      className="flex items-center justify-between gap-2 rounded-md border border-border/60 bg-muted/40 px-2 py-1.5 text-xs transition-colors hover:border-ring"
    >
      <div className="flex flex-col">
        <span>{item.description}</span>
        <span className="text-muted-foreground">{item.date}</span>
      </div>
      <span className={cn("tabular-nums", negative && "text-destructive")}>
        {negative ? "-" : ""}${Math.abs(item.amount).toFixed(2)}
      </span>
    </ParamLink>
  );
}

function Column({
  side,
  items,
  params,
}: {
  side: "lhs" | "rhs";
  items: UnmatchedItem[];
  params: QueryParams;
}) {
  if (items.length === 0) return null;
  return (
    <div className="flex flex-1 flex-col gap-1.5">
      <span className="text-[10px] font-medium tracking-wide text-muted-foreground uppercase">
        {side} unmatched
      </span>
      {items.map((item) => (
        <TransactionCard key={item.transaction_id} item={item} params={params} />
      ))}
    </div>
  );
}

export function UnmatchedTransactions({
  items,
  params,
}: {
  items: { lhs: UnmatchedItem[]; rhs: UnmatchedItem[] };
  params: QueryParams;
}) {
  if (items.lhs.length === 0 && items.rhs.length === 0) return null;
  // A sibling of the card's own header link, never nested inside it — an <a>
  // inside an <a> is invalid HTML and would make one of the two navigations
  // unreachable.
  return (
    <div className="flex flex-col gap-2 border-t border-border pt-2 sm:flex-row">
      <Column side="lhs" items={items.lhs} params={params} />
      <Column side="rhs" items={items.rhs} params={params} />
    </div>
  );
}
