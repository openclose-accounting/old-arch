import { redirect } from "next/navigation";
import { auth, currentUser } from "@clerk/nextjs/server";

import { WaitingRoom } from "@/components/organizations/waiting-room";
import { getOnboardingStatus } from "@/lib/api/onboarding";
import { safeNext, withNext } from "@/lib/auth/next-path";
import { localMode } from "@/lib/local-development";

// Where a session lands with an active Clerk organization that has no
// database yet — reached from `/select-organization` right after Clerk's own
// CreateOrganization popup creates one, or from `lib/auth/require-organization`
// for any organization mid-provisioning. Nothing to fill in here: Clerk's
// popup already collected name and logo, and `organization.created` in
// `routers/webhooks.py` claims the organization and kicks off provisioning in
// the background. This waits it out — and offers a way forward when that
// doesn't happen (`WaitingRoom`).
export default async function OrganizationsPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string | string[] }>;
}) {
  const next = safeNext((await searchParams).next);
  if (localMode) redirect(next);
  const { userId, orgId } = await auth();
  if (!userId) redirect(`/sign-in?redirect_url=${encodeURIComponent(withNext("/organizations", next))}`);
  if (!orgId) redirect(withNext("/select-organization", next));

  // Throws to `error.tsx` if the backend is down, like every other gate.
  const status = await getOnboardingStatus(orgId);
  if (status.status === "ready") redirect(next);

  const user = await currentUser();

  return (
    <WaitingRoom firstName={user?.firstName ?? ""} initialStatus={status} next={next} />
  );
}
