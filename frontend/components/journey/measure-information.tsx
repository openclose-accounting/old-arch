import { Section } from "@/components/journey/ui";
import type { JourneyMeasureInfo } from "@/lib/types";

// Transaction Information sub-component 3 of 3: full registry + case-wide
// detail for whatever measure this transaction landed on. Three states,
// all rendered (never omitted): "assigned" (case-wide rollup stats),
// "suggested" (a flagged pattern's §5 candidate — registry badge shown but
// clearly marked unaccepted), and "unassigned" (honest empty state).
export function MeasureInformation({ measure }: { measure: JourneyMeasureInfo }) {
  if (measure.status === "unassigned") {
    return (
      <Section title="Measure">
        <div className="text-sm text-muted-foreground">No measure assigned to this transaction.</div>
      </Section>
    );
  }

  return (
    <Section title={`Measure (full)${measure.status === "suggested" ? " — suggested, not accepted" : ""}`}>
      <div className="space-y-1 text-sm">
        <div className="font-medium">{measure.measure}</div>
        <div className="text-xs text-muted-foreground">
          kind {measure.kind ?? "—"} · normal_side {measure.normal_side ?? "—"}
        </div>
        {measure.status === "assigned" && (
          <div className="text-xs text-muted-foreground">
            case-wide: {measure.pattern_count} {measure.pattern_count === 1 ? "pattern" : "patterns"} ·{" "}
            {measure.leaf_count?.toLocaleString()} leaves
            {measure.value_sum !== undefined &&
              ` · value_sum $${measure.value_sum.toLocaleString(undefined, { minimumFractionDigits: 2 })}`}
          </div>
        )}
        {measure.status === "suggested" && (
          <div className="text-xs text-amber-700 dark:text-amber-400">
            ⚠ this pattern is flagged — a §5 suggestion proposed this measure but it was never accepted, so no
            case-wide rollup exists for it yet
          </div>
        )}
      </div>
    </Section>
  );
}
