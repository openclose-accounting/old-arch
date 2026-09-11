"use server";

import { auth, clerkClient, currentUser } from "@clerk/nextjs/server";

import * as onboardingApi from "@/lib/api/onboarding";
import type { OnboardingStatus } from "@/lib/types";

// Server actions are public HTTP endpoints, so neither of these takes an
// organization id from the browser: both read it from the verified Clerk
// session. (The previous poll action accepted one as an argument, which let
// anyone ask about any organization.)

/** The waiting room's poll. `null` means "couldn't ask this time" — a backend
 *  blip mid-poll is not news, and the next tick will get the real answer. This
 *  is the ONE place that tolerates it; the page gate deliberately does not. */
export async function pollOnboardingStatus(): Promise<OnboardingStatus | null> {
  const { orgId } = await auth();
  if (!orgId) return null;
  try {
    return await onboardingApi.getOnboardingStatus(orgId);
  } catch {
    return null;
  }
}

export type RetryResult = { ok: true; status: OnboardingStatus } | { ok: false; error: string };

/** "Try again": the same claim Clerk's `organization.created` webhook makes,
 *  for when that webhook never arrived or its run failed. Safe to call twice —
 *  the backend's claim turns a second call into a status report. */
export async function retryOnboarding(): Promise<RetryResult> {
  const { userId, orgId } = await auth();
  if (!userId || !orgId) return { ok: false, error: "Your session has no organization." };

  try {
    const clerk = await clerkClient();
    const [organization, user] = await Promise.all([
      clerk.organizations.getOrganization({ organizationId: orgId }),
      currentUser(),
    ]);
    const status = await onboardingApi.startOnboarding({
      clerk_organization_id: orgId,
      organization_name: organization.name,
      clerk_user_id: userId,
      email: user?.primaryEmailAddress?.emailAddress ?? null,
      first_name: user?.firstName ?? null,
      last_name: user?.lastName ?? null,
    });
    return { ok: true, status };
  } catch {
    return { ok: false, error: "Couldn't reach the server. Try again in a moment." };
  }
}
