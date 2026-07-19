import { FindingsPanel } from "@/components/p3recon/findings-panel";
import { PendingQuestions } from "@/components/p3recon/pending-questions";
import { PlanStrip } from "@/components/p3recon/plan-strip";
import { TieCard } from "@/components/p3recon/tie-card";
import { apiFetch } from "@/lib/api";
import type {
  P3ReconFollowups,
  P3ReconPlan,
  P3ReconSession,
  P3ReconTie,
} from "@/lib/p3recon-types";

// The new p3-recon session view (docs/p3-recon/p3-recon-spec.md §6's
// three-pane recon page, workspace + a findings/questions rail here — the
// file pane and chat sheet are tracked as follow-up work, see the page
// footer note). Deliberately a separate route from /case/[id] (the
// existing tabbed page, which reads the OLD pre-flip /recon/* routes) so
// neither page collides with the other while the pN vocabulary flip is
// still pending.
export default async function P3ReconPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;

  let session: P3ReconSession;
  try {
    session = await apiFetch<P3ReconSession>(`/cases/${id}/p3recon/session`);
  } catch {
    return (
      <main className="mx-auto max-w-4xl p-6">
        <h1 className="text-lg font-medium text-foreground">No p3-recon session for {id}</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Run <code className="font-mono">python3 backend/agents/orchestrator.py</code> to build one.
        </p>
      </main>
    );
  }

  const [plan, followups] = await Promise.all([
    apiFetch<P3ReconPlan>(`/cases/${id}/p3recon/plan`),
    apiFetch<P3ReconFollowups>(`/cases/${id}/p3recon/followups`),
  ]);

  const tieIds = session.confirmed;
  const ties = await Promise.all(
    tieIds.map((tieId) =>
      apiFetch<P3ReconTie>(`/cases/${id}/p3recon/ties/${tieId}`).catch(() => null),
    ),
  );

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-6">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-lg font-medium text-foreground">{id} — Reconciliation</h1>
          <p className="text-sm text-muted-foreground">
            {session.phase === "closed" ? "Closed" : "Running"} · revision {session.revision} ·{" "}
            {session.wake_count} wake(s)
          </p>
        </div>
        <div className="flex gap-3 text-xs">
          <span className="rounded-full border border-destructive/20 bg-destructive/10 px-2 py-1 text-destructive">
            {session.findings_summary.warning} warning
          </span>
          <span className="rounded-full border border-border bg-muted px-2 py-1 text-muted-foreground">
            {session.findings_summary.cosmetic} cosmetic
          </span>
        </div>
      </header>

      <PlanStrip session={session} />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <section className="space-y-3 lg:col-span-2">
          <h2 className="text-sm font-medium text-foreground">Tie workspace</h2>
          <div className="space-y-3">
            {ties
              .filter((t): t is P3ReconTie => t !== null)
              .map((tie) => (
                <TieCard key={tie.proposal_id} tie={tie} />
              ))}
          </div>
        </section>

        <aside className="space-y-6">
          <section>
            <h2 className="mb-2 text-sm font-medium text-foreground">Pending questions</h2>
            <PendingQuestions questions={session.pending_questions} />
          </section>
          <section>
            <h2 className="mb-2 text-sm font-medium text-foreground">Missing documents</h2>
            {followups.missing_documents.length === 0 ? (
              <p className="text-sm text-muted-foreground">None.</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {followups.missing_documents.map((d) => (
                  <li key={d.id} className="rounded-md border border-border p-2">
                    <div className="font-medium">{d.family}</div>
                    {d.note && <div className="text-xs text-muted-foreground">{d.note}</div>}
                  </li>
                ))}
              </ul>
            )}
          </section>
          <section>
            <h2 className="mb-2 text-sm font-medium text-foreground">Findings</h2>
            <FindingsPanel findings={followups.findings} />
          </section>
        </aside>
      </div>

      <p className="border-t border-border pt-4 text-xs text-muted-foreground">
        File pane and chat sheet (spec §6) are tracked follow-up work — see
        docs/p3-recon/p3-recon-task.md Phase 4.
      </p>
    </main>
  );
}
