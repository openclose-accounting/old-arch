// Onboarding. The one resource that does NOT scope to an organization — it runs
// before the organization has a database, so `scopedFetch` would fail closed on
// a session that legitimately has no org yet.
//
// Organizations are created through Clerk's own CreateOrganization popup
// (`select-organization/page.tsx`), and `organization.created` in the backend's
// webhook handler is what normally claims the organization and schedules
// provisioning. `startOnboarding` is the same claim, for when that webhook
// never arrived or its run failed — the backend makes a double call a no-op.

import type { OnboardingStatus } from "@/lib/types";

import { apiFetch } from "./client";

/** Throws when the backend can't be reached or errors. Deliberately: the page
 *  gate must not read "backend restarting" as "your organization is still
 *  provisioning" — that sent signed-in users mid-case to the welcome screen.
 *  The waiting room, which polls, is the one caller that tolerates a blip,
 *  and it does so itself (`app/organizations/actions.ts`). */
export async function getOnboardingStatus(
  clerkOrganizationId: string,
): Promise<OnboardingStatus> {
  return apiFetch<OnboardingStatus>(
    `/onboarding/status?clerk_organization_id=${encodeURIComponent(clerkOrganizationId)}`,
  );
}

export interface StartOnboardingInput {
  clerk_organization_id: string;
  organization_name: string;
  clerk_user_id: string;
  email: string | null;
  first_name: string | null;
  last_name: string | null;
}

export async function startOnboarding(input: StartOnboardingInput): Promise<OnboardingStatus> {
  return apiFetch<OnboardingStatus>("/onboarding/start", {
    method: "POST",
    body: JSON.stringify(input),
  });
}
