import { redirect } from "next/navigation";
import { auth } from "@clerk/nextjs/server";

import { getOnboardingStatus } from "@/lib/api/onboarding";
import type { OnboardingStatus } from "@/lib/types";

/** Gate for every page that needs a live organization. `orgId` is null both for
 *  a brand-new user and for a returning/invited user whose membership just
 *  isn't the active one this session — `/select-organization` tells those two
 *  apart before anyone lands on `/organizations`, which just waits out
 *  provisioning (organizations are created via Clerk's own popup now, not a
 *  form in this app). */
export async function requireReadyOrganization(): Promise<OnboardingStatus> {
  const { userId, orgId } = await auth();
  if (!userId) redirect("/sign-in");
  if (!orgId) redirect("/select-organization");

  const status = await getOnboardingStatus(orgId);
  if (status.status !== "ready") redirect("/organizations");
  return status;
}
