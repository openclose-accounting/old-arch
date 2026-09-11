import Link from "next/link";
import { auth } from "@clerk/nextjs/server";

import { CaseCard } from "@/components/dashboard/case-card";
import { LandingPage } from "@/components/landing/landing-page";
import { NoCases } from "@/components/dashboard/no-cases";
import { Button } from "@/components/ui/button";
import { listCases } from "@/lib/api/cases";
import { requireReadyOrganization } from "@/lib/auth/require-organization";

// The organization's cases. Also the gate: a signed-in user whose organization
// is not provisioned has nothing here that could be legally queried, so they go
// to the wizard rather than to an empty grid that looks like a bug.
export default async function Dashboard() {
  const { userId, orgRole } = await auth();
  if (!userId) return <LandingPage />;

  const status = await requireReadyOrganization("/");
  const isAdmin = orgRole === "org:admin";

  const { cases } = await listCases();

  return (
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-6 p-8">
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
            <CaseCard key={row.case_id} row={row} isAdmin={isAdmin} />
          ))}
        </div>
      )}
    </main>
  );
}
