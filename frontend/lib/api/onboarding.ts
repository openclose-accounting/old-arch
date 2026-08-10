// Onboarding. The one resource that does NOT scope to an organization — it runs
// before the organization has a database, so `scopedFetch` would fail closed on
// a session that legitimately has no org yet.

import type { OnboardingStatus } from "@/lib/types";

import { apiFetch, apiUrl } from "./client";

export interface StartOnboardingBody {
  clerk_organization_id: string;
  clerk_user_id: string;
  organization_name: string;
  entity_type: string;
  country: string;
  client_notes: string[];
  email: string | null;
  first_name: string | null;
  last_name: string | null;
}

export async function startProvisioning(
  body: StartOnboardingBody,
): Promise<{ organization_id: string }> {
  return apiFetch<{ organization_id: string }>("/onboarding/organizations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/** Polled by the wizard's last screen. A transient backend blip must not read as
 *  a provisioning failure, so anything unexpected reports `provisioning` and the
 *  real status wins on the next tick. */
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
