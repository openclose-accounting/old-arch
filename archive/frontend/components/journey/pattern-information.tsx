import { JourneyPatternLink } from "@/components/journey/pattern-link";
import { CodeText, LlmText, Section } from "@/components/journey/ui";
import type { PatternRow } from "@/lib/types";
import type { QueryParams } from "@/lib/url";

// Transaction Information sub-component 2 of 3: the full pattern this
// transaction folded into — every field components/p3/pattern-detail.tsx
// shows on its own screen, scoped to this one pattern, so a human never
// has to leave the journey panel to see why an assigned/flagged/skipped
// leaf landed where it did. Renders for all three buckets, not just
// "assigned" — a flagged or skipped pattern still gets full treatment.
export function PatternInformation({ pattern, params }: { pattern: PatternRow | null; params: QueryParams }) {
  if (!pattern) {
    return (
      <Section title="Pattern">
        <div className="text-sm text-muted-foreground">This transaction was never folded into a pattern.</div>
      </Section>
    );
  }

  const outcome = pattern.measure ?? (pattern.flag_type ? `flagged: ${pattern.flag_type}` : "(deliberate skip)");
  const hintedStillFlagged = pattern.hinted && pattern.bucket === "flagged";
  const vacuousSuggestion =
    pattern.suggestion &&
    pattern.suggestion.evidence.length > 0 &&
    pattern.suggestion.evidence.every((e) => e.value === 0 && e.diff === 0);

  return (
    <Section title="Pattern (full)">
      <div className="space-y-2 text-sm">
        <div>
          <span className="font-medium">{pattern.template}</span>
          <div className="text-xs text-muted-foreground">
            <JourneyPatternLink patternId={pattern.pattern_id} params={params} className="underline">
              {pattern.pattern_id}
            </JourneyPatternLink>{" "}
            · {pattern.source_file_name} · {pattern.source_tab} ·{" "}
            <JourneyPatternLink patternId={pattern.pattern_id} params={params} className="underline">
              open full pattern detail →
            </JourneyPatternLink>
          </div>
        </div>

        <div className="text-xs text-muted-foreground">
          dims_coverage:{" "}
          {pattern.dims_coverage
            ? `grain=${pattern.dims_coverage.grain}, period=${pattern.dims_coverage.period_min}..${pattern.dims_coverage.period_max}, outlet=${pattern.dims_coverage.outlet ?? "—"}`
            : "—"}
        </div>
        {pattern.samples && pattern.samples.length > 0 && (
          <div className="text-xs text-muted-foreground">samples: {pattern.samples.join(", ")}</div>
        )}
        <div className="text-xs text-muted-foreground">
          {pattern.leaf_count} {pattern.leaf_count === 1 ? "leaf" : "leaves"} folded into this pattern
        </div>

        <div>
          <span className="text-muted-foreground">decided_by </span>
          {pattern.decided_by ?? "—"} · <span className="text-muted-foreground">outcome </span>
          {outcome}
        </div>
        {pattern.flag_description && <LlmText label="flag reason">{pattern.flag_description}</LlmText>}
        {hintedStillFlagged && (
          <div className="text-xs text-amber-700 dark:text-amber-400">
            ⚠ agent saw {pattern.hint?.hypotheses.length ?? 0} hint hypothes
            {pattern.hint?.hypotheses.length === 1 ? "is" : "es"} and still flagged — worth a bug ticket
          </div>
        )}

        {pattern.hint && (
          <div className="space-y-1">
            <div className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
              §2 hint (code, evidence strings only)
            </div>
            <div className="text-xs text-muted-foreground">
              junk_signals: {pattern.hint.junk_signals.join(", ") || "none"}
            </div>
            {pattern.hint.hypotheses.map((h, i) => (
              <CodeText key={i}>
                hypothesis {i + 1} ({pattern.hint!.confidence}): {h.basis} →{" "}
                <JourneyPatternLink patternId={h.related_pattern_id} params={params} className="underline">
                  {h.related_pattern_id}
                </JourneyPatternLink>{" "}
                — {h.evidence}
              </CodeText>
            ))}
          </div>
        )}

        {pattern.suggestion && (
          <div className="space-y-1">
            <div className="flex items-center gap-2 text-xs">
              <span className="font-medium tracking-wide text-muted-foreground uppercase">
                §5 suggestion (status: {pattern.suggestion.status ?? "proposed"})
              </span>
              {vacuousSuggestion && (
                <span className="font-medium text-destructive">⚠ inspect — looks vacuous (0 == 0)</span>
              )}
            </div>
            <div className="text-xs">
              suggested_measure: <span className="font-medium">{pattern.suggestion.suggested_measure}</span>{" "}
              <span className="text-muted-foreground">confidence: {pattern.suggestion.confidence}</span>
            </div>
            <div className="max-h-48 overflow-y-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-left text-muted-foreground">
                    <th className="py-1 pr-2 font-medium">member</th>
                    <th className="py-1 pr-2 text-right font-medium">value</th>
                    <th className="py-1 pr-2 font-medium">matched</th>
                    <th className="py-1 pr-2 text-right font-medium">diff</th>
                  </tr>
                </thead>
                <tbody>
                  {pattern.suggestion.evidence.map((e, i) => (
                    <tr key={i} className="border-t border-border/40">
                      <td className="py-1 pr-2">{e.member_path}</td>
                      <td className="py-1 pr-2 text-right tabular-nums">{e.value}</td>
                      <td className="py-1 pr-2 font-mono">{e.matched}</td>
                      <td className="py-1 pr-2 text-right tabular-nums">{e.diff}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </Section>
  );
}
