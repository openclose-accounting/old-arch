import "server-only";

import { redirect } from "next/navigation";
import { currentUser } from "@clerk/nextjs/server";
import { auth } from "./session";

import { ensureMember } from "@/lib/api/members";
import { getOnboardingStatus } from "@/lib/api/onboarding";
import { getTermsStatus } from "@/lib/api/legal";
import type { OnboardingStatus } from "@/lib/types";

import { withNext } from "./next-path";
import { developmentOrganizationId, localMode, singleDatabaseMode } from "@/lib/local-development";

/** Gate for every page that needs a live organization.
 *
 *  `next` is the page's own path, so whichever screen this redirects to can
 *  send the user back there — not to `/`.
 *
 *  `orgId` is null both for a brand-new user and for a returning/invited user
 *  whose membership just isn't the active one this session —
 *  `/select-organization` tells those two apart before anyone lands on
 *  `/organizations`, which waits out provisioning.
 *
 *  A backend that can't be reached THROWS here (to `app/error.tsx`) instead of
 *  redirecting: "the API is restarting" is not "your organization is being set
 *  up", and treating it as one sent people mid-case to the welcome screen. */
export async function requireReadyOrganization(
  next: string,
  options: { enforceTerms?: boolean } = {},
): Promise<OnboardingStatus> {
  const { userId, orgId } = await auth();
  if (!userId) redirect(`/sign-in?redirect_url=${encodeURIComponent(next)}`);
  const effectiveOrgId = orgId ?? (singleDatabaseMode ? developmentOrganizationId : null);
  if (!effectiveOrgId) redirect(withNext("/select-organization", next));

  const status = await getOnboardingStatus(effectiveOrgId);
  if (status.status !== "ready") redirect(withNext("/organizations", next));

  await ensureMemberOnce(effectiveOrgId, userId);
  if (!localMode && options.enforceTerms !== false) {
    const terms = await getTermsStatus();
    if (!terms.accepted) redirect(withNext("/legal/terms", next));
  }
  return status;
}

// `${orgId}:${userId}` -> when to check again. Per server process: a cold
// start re-checks once, which costs one indexed read. What this saves is a
// Clerk API call (`currentUser`) and a backend round trip on every navigation.
const ensured = new Map<string, number>();
const ENSURE_TTL_MS = 10 * 60_000;

/** Write this member's `users` row if the Clerk webhook never did — without
 *  one, every write they attempt is a 403 from the backend, forever.
 *
 *  Logged, not thrown: reads don't need the row, so failing the whole page
 *  over it would turn a write-path problem into an outage. Not cached on
 *  failure, so the next navigation tries again. */
async function ensureMemberOnce(orgId: string, userId: string): Promise<void> {
  const key = `${orgId}:${userId}`;
  if ((ensured.get(key) ?? 0) > Date.now()) return;

  try {
    if (localMode) {
      await ensureMember({ email: null, first_name: "Local", last_name: "operator" });
      ensured.set(key, Date.now() + ENSURE_TTL_MS);
      return;
    }
    const user = await currentUser();
    await ensureMember({
      email: user?.primaryEmailAddress?.emailAddress ?? null,
      first_name: user?.firstName ?? null,
      last_name: user?.lastName ?? null,
    });
    ensured.set(key, Date.now() + ENSURE_TTL_MS);
  } catch (e) {
    console.error("ensureMember failed; writes may be refused until it succeeds", e);
  }
}
