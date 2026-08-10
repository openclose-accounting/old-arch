// Moved out of the old standalone /case/[id]/p3recon route (retired —
// docs/frontend/specs.md), unchanged.
export function NoReconSession({ caseId }: { caseId: string }) {
  return (
    <div className="p-4">
      <h2 className="text-sm font-medium text-foreground">No p3-recon session for {caseId}</h2>
      <p className="mt-2 text-sm text-muted-foreground">
        Run <code className="font-mono">python3 backend/agents/orchestrator.py</code> to build one.
      </p>
    </div>
  );
}
