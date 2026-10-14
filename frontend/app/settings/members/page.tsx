import { redirect } from "next/navigation";
import { auth } from "@clerk/nextjs/server";
import { localMode } from "@/lib/local-development";

import { MembersPanel } from "@/components/settings/members-panel";
import { listMembers, listPendingInvitations } from "@/lib/auth/organization";

// Organization > Members. Admin-only: the layout hides the nav group, and this
// redirects anyone who reaches the URL anyway.
export default async function MembersPage() {
  if (localMode) return <section><h1 className="text-xl font-semibold">Local operator</h1><p>Local mode is single-user. Hosted memberships and invitations are disabled.</p></section>;
  const { userId, orgId, orgRole } = await auth();
  if (!userId || !orgId) redirect("/select-organization");
  if (orgRole !== "org:admin") redirect("/settings/profile");

  // In parallel: two independent Clerk calls, and the page shows both or
  // neither.
  const [members, invitations] = await Promise.all([
    listMembers(orgId),
    listPendingInvitations(orgId),
  ]);

  return <MembersPanel members={members} invitations={invitations} currentUserId={userId} />;
}
