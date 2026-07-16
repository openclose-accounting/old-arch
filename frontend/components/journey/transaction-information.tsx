import { MeasureInformation } from "@/components/journey/measure-information";
import { PathDetail } from "@/components/journey/path-detail";
import { PatternInformation } from "@/components/journey/pattern-information";
import { Section } from "@/components/journey/ui";
import type { Journey } from "@/lib/types";
import type { QueryParams } from "@/lib/url";

// The Transaction Information super-component: a header summary (identity,
// dims, timestamps, and where the value lives on disk) followed by three
// sub-components, always present regardless of the transaction's status
// (assigned/flagged/skipped, p4-run or not) — Path (full pipeline lineage),
// Pattern (full detail on whatever pattern it folded into), Measure (full
// detail on whatever measure it landed on, or an honest
// "unassigned"/"suggested" state). Each sub-component degrades gracefully on
// its own rather than the whole thing disappearing when a transaction has
// less to say.
export function TransactionInformation({ journey, params }: { journey: Journey; params: QueryParams }) {
  const c = journey.current;

  return (
    <div className="space-y-3">
      <div className="pt-2 text-base font-semibold text-foreground">Transaction Information</div>

      <div className="space-y-0.5 text-sm">
        <div>
          <span className="text-muted-foreground">transaction_id </span>
          {journey.transaction_id}
        </div>
        <div>
          <span className="text-muted-foreground">period </span>
          {c.dims.period ?? "—"}
        </div>
        <div>
          <span className="text-muted-foreground">grain </span>
          {c.dims.grain ?? "—"}
        </div>
        <div>
          <span className="text-muted-foreground">outlet </span>
          {c.dims.outlet ?? "—"}
        </div>
        <div>
          <span className="text-muted-foreground">created </span>
          {c.created_at}
        </div>
        <div>
          <span className="text-muted-foreground">updated </span>
          {c.updated_at}
        </div>
      </div>

      <Section title="Path">
        <div className="space-y-0.5 text-sm">
          <div>
            <span className="text-muted-foreground">file </span>
            {c.source_file_name}
          </div>
          <div>
            <span className="text-muted-foreground">tab </span>
            {c.source_tab}
          </div>
          <div>
            <span className="text-muted-foreground">path </span>
            {c.source_infile_path}
          </div>
          <div>
            <span className="text-muted-foreground">cell </span>
            {c.source_cell ?? "—"}
          </div>
          {c.number_format && (
            <div>
              <span className="text-muted-foreground">number_format </span>
              {c.number_format}
            </div>
          )}
        </div>
      </Section>

      <PathDetail journey={journey} params={params} />
      <PatternInformation pattern={journey.pattern} params={params} />
      <MeasureInformation measure={journey.measure} />
    </div>
  );
}
