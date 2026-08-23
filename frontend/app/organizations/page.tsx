import { redirect } from "next/navigation";
import { auth, currentUser } from "@clerk/nextjs/server";

import { WaitingRoom } from "@/components/organizations/waiting-room";

import { getOnboardingStatus } from "./actions";

// Where a session lands with an active Clerk organization that has no
// database yet — reached from `/select-organization` right after Clerk's own
// CreateOrganization popup creates one, or from `lib/auth/require-organization`
// for any organization mid-provisioning. Nothing to fill in here: Clerk's
// popup already collected name and logo, and `organization.created` in
// `routers/webhooks.py` already claimed the organization and kicked off
// provisioning in the background. This just waits it out.
export default async function OrganizationsPage() {
  const { userId, orgId } = await auth();
  if (!userId) redirect("/");
  if (!orgId) redirect("/select-organization");

  const status = await getOnboardingStatus(orgId);
  if (status.status === "ready") redirect("/");

  const user = await currentUser();

  return (
    <WaitingRoom clerkOrgId={orgId} firstName={user?.firstName ?? ""} initialStatus={status} />
  );
}
