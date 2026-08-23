// Onboarding. The one resource that does NOT scope to an organization — it runs
// before the organization has a database, so `scopedFetch` would fail closed on
// a session that legitimately has no org yet.
//
// Read-only from here on: organizations are created through Clerk's own
// CreateOrganization popup (`select-organization/page.tsx`), and
// `organization.created` in the backend's webhook handler is what claims the
// organization and schedules provisioning. This module only polls the result.

import type { OnboardingStatus } from "@/lib/types";

import { apiUrl } from "./client";

/** Polled by `/organizations`' waiting screen. A transient backend blip must
 *  not read as a provisioning failure, so anything unexpected reports
 *  `provisioning` and the real status wins on the next tick. */
export async function getOnboardingStatus(
  clerkOrganizationId: string,
): Promise<OnboardingStatus> {
  try {
    const res = await fetch(
      apiUrl(`/onboarding/status?clerk_organization_id=${encodeURIComponent(clerkOrganizationId)}`),
      { cache: "no-store" },
    );
    if (!res.ok) return { status: "provisioning", organization_id: null };
    return (await res.json()) as OnboardingStatus;
  } catch {
    return { status: "provisioning", organization_id: null };
  }
}
