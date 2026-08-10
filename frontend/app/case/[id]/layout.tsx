import { redirect } from "next/navigation";
import type { ReactNode } from "react";
import { auth } from "@clerk/nextjs/server";

import { getOnboardingStatus } from "@/lib/api/onboarding";

// Thin, and only a gate. The case page renders its own header (`CaseHeader`) —
// the old layout's title bar, freshness banner and refresh button were all
// artefacts of reading pipeline output off disk, where a case could go stale
// under you between renders.
export default async function CaseLayout({ children }: { children: ReactNode }) {
  const { userId, orgId } = await auth();
  if (!userId) redirect("/sign-in");

  // Fail closed, matching routing.py: an organization that is not `ready` cannot
  // be served, so there is nothing to render here rather than an error to catch.
  const status = orgId ? await getOnboardingStatus(orgId) : null;
  if (status?.status !== "ready") redirect("/onboarding");

  return children;
}
