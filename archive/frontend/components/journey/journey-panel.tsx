import { TransactionInformation } from "@/components/journey/transaction-information";
import type { Journey } from "@/lib/types";
import type { QueryParams } from "@/lib/url";

// The shared spec's drill-down terminus (audit-ui-shared.md §Transaction
// Journey) — reachable from any transaction_id on any tab, not a tab of its
// own. Renders as one section inside the shared DetailSheet (see
// components/shell/detail-sheet.tsx), stacked alongside Transaction Template
// Information when both are open at once (e.g. selecting a cell in Source
// File Demo opens both together). No header of its own — the Transaction
// Information super-component (Path / Pattern / Measure, see
// transaction-information.tsx) owns identity, dims, and timestamps.
export function JourneyPanel({ journey, params }: { journey: Journey; params: QueryParams }) {
  return (
    <div className="p-4">
      <TransactionInformation journey={journey} params={params} />
    </div>
  );
}
