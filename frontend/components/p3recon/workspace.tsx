import type { Finding, P3ReconSession, P3ReconTie } from "@/lib/p3recon-types";

import { FindingsPanel } from "./findings-panel";
import { PlanTieGroup } from "./plan-tie-group";
import { TieCard } from "./tie-card";

// The merged coverage-plan + tie workspace (docs/frontend/specs.md follow-up:
// plan and workspace are one component, each plan entry holding its tie as a
// visible child — see PlanTieGroup). Ties dispatched outside the original
// plan (e.g. tie-007, the agent-initiated "natural PARK case" from
// p3-recon-design.md's worked example) have no plan parent, so they get
// their own section rather than being silently dropped.
export function Workspace({
  session,
  ties,
  findings,
}: {
  session: P3ReconSession;
  ties: P3ReconTie[];
  findings: Finding[];
}) {
  const tieById = new Map(ties.map((t) => [t.proposal_id, t]));
  const planEntries = Object.entries(session.plan_status);
  const claimedTieIds = new Set(
    planEntries.map(([, entry]) => entry.proposal).filter((id): id is string => Boolean(id)),
  );
  const otherTies = ties.filter((t) => !claimedTieIds.has(t.proposal_id));

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-medium text-foreground">Workspace</h2>
        <span className="text-xs text-muted-foreground">
          {planEntries.length > 0 ? `${planEntries.length} plan entries · every entry terminal` : "no plan yet"}
        </span>
      </div>

      {planEntries.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No reconciliation has been done in this session yet.
        </p>
      ) : (
        <div className="space-y-3">
          {planEntries.map(([id, entry]) => (
            <PlanTieGroup
              key={id}
              planId={id}
              entry={entry}
              tie={entry.proposal ? (tieById.get(entry.proposal) ?? null) : null}
            />
          ))}
        </div>
      )}

      {otherTies.length > 0 && (
        <div className="space-y-2 border-t-2 border-workspace-accent pt-3">
          <h3 className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Other tie activity — not in the original plan
          </h3>
          <div className="space-y-3">
            {otherTies.map((tie) => (
              <TieCard key={tie.proposal_id} tie={tie} />
            ))}
          </div>
        </div>
      )}

      <div className="space-y-2 border-t-2 border-workspace-accent pt-3">
        <h3 className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Findings</h3>
        <FindingsPanel findings={findings} />
      </div>
    </div>
  );
}
