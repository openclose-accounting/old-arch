import Link from "next/link";
import { redirect } from "next/navigation";
import { auth } from "@clerk/nextjs/server";

import { CaseCard } from "@/components/dashboard/case-card";
import { NoCases } from "@/components/dashboard/no-cases";
import { Button } from "@/components/ui/button";
import { listCases } from "@/lib/api/cases";
import { getOnboardingStatus } from "@/lib/api/onboarding";

// The organization's cases. Also the gate: a signed-in user whose organization
// is not provisioned has nothing here that could be legally queried, so they go
// to the wizard rather than to an empty grid that looks like a bug.
export default async function Dashboard() {
  const { userId, orgId } = await auth();
  if (!userId) redirect("/sign-in");

  const status = orgId ? await getOnboardingStatus(orgId) : null;
  if (status?.status !== "ready") redirect("/onboarding");

  const { cases } = await listCases();

  return (
    <main className="mx-auto flex min-h-screen max-w-5xl flex-col gap-6 p-8">
      <header className="flex items-end justify-between">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold">Cases</h1>
          <p className="text-sm text-muted-foreground">{status.name}</p>
        </div>
        {/* nativeButton={false} — see the note in no-cases.tsx. This one is behind
            `cases.length > 0`, so it had not rendered yet when the warning first
            appeared in the empty state. */}
        {cases.length > 0 && (
          <Button nativeButton={false} render={<Link href="/case/new" />}>
            New case
          </Button>
        )}
      </header>

      {cases.length === 0 ? (
        <NoCases />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {cases.map((row) => (
            <CaseCard key={row.case_id} row={row} />
          ))}
        </div>
      )}
    </main>
  );
}
