import Link from "next/link";
import { redirect } from "next/navigation";
import { auth } from "@clerk/nextjs/server";

import { getOnboardingStatus } from "@/app/onboarding/actions";
import { apiFetch } from "@/lib/api";
import type { CasesResponse } from "@/lib/types";

export default async function CasePicker() {
  // Signed-in users must have a provisioned organization before the dashboard
  // means anything — `routing.py` refuses to serve one that isn't `ready`, so
  // rendering a case list for a half-built organization would show data from
  // nowhere. Signed-OUT visitors fall through unchanged: `proxy.ts` still gates
  // nothing, and the disk-backed case list is what local development runs on.
  const { userId, orgId } = await auth();
  if (userId) {
    const status = orgId ? await getOnboardingStatus(orgId) : null;
    if (status?.status !== "ready") redirect("/onboarding");
  }

  const { cases } = await apiFetch<CasesResponse>("/cases");

  return (
    <main className="mx-auto flex min-h-screen max-w-xl flex-col gap-4 p-12">
      <h1 className="text-2xl font-semibold">tax audit</h1>
      <p className="text-sm text-muted-foreground">Select a case to audit.</p>
      <ul className="divide-y divide-border rounded-lg border border-border">
        {cases.map((id) => (
          <li key={id}>
            <Link
              href={`/case/${id}`}
              className="block px-4 py-3 text-sm hover:bg-muted"
            >
              {id}
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}
