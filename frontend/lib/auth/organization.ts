import "server-only";

import { clerkClient } from "@clerk/nextjs/server";
import { auth } from "./session";

import { asRole, type OrgInvitation, type OrgMember } from "./org-roles";

// The Clerk seam for organization membership.
//
// `lib/api/*` is the seam to OUR backend; this is the seam to Clerk, and the
// two answer different questions. Membership, roles and invitations are Clerk's
// facts and have no row in either database — the tenant `users` table is a
// copy of them, written by the webhook and never read to
// decide who may do what. So the members screen reads Clerk directly rather
// than `/settings`, which only knows about users who have already landed.
//
// Server-only, and the types live next door in `org-roles.ts` for that reason:
// this module holds the Clerk secret key, so a client component importing it to
// get `OrgMember` would drag the whole backend SDK into the browser bundle —
// which is exactly what the build refuses to do.
//
// Everything here returns plain serializable objects: Clerk's resource classes
// cannot cross the server/client boundary into a client component's props.

const PAGE = 100;

/** Every membership. Paginated because Clerk caps a page at 500 and defaults
 *  to 10 — a 12-person firm would silently lose two people on the default. */
export async function listMembers(organizationId: string): Promise<OrgMember[]> {
  const clerk = await clerkClient();
  const out: OrgMember[] = [];
  for (let offset = 0; ; offset += PAGE) {
    const page = await clerk.organizations.getOrganizationMembershipList({
      organizationId,
      limit: PAGE,
      offset,
    });
    for (const m of page.data) {
      out.push({
        membershipId: m.id,
        userId: m.publicUserData?.userId ?? "",
        role: asRole(m.role),
        identifier: m.publicUserData?.identifier ?? "",
        firstName: m.publicUserData?.firstName ?? null,
        lastName: m.publicUserData?.lastName ?? null,
        imageUrl: m.publicUserData?.imageUrl ?? null,
        createdAt: m.createdAt,
      });
    }
    if (page.data.length === 0 || out.length >= page.totalCount) return out;
  }
}

/** Invitations still outstanding. `status: ["pending"]` matters — without it
 *  Clerk also returns accepted and revoked ones, and the screen would list
 *  people who joined weeks ago as though they had never replied. */
export async function listPendingInvitations(organizationId: string): Promise<OrgInvitation[]> {
  const clerk = await clerkClient();
  const out: OrgInvitation[] = [];
  for (let offset = 0; ; offset += PAGE) {
    const page = await clerk.organizations.getOrganizationInvitationList({
      organizationId,
      status: ["pending"],
      limit: PAGE,
      offset,
    });
    for (const i of page.data) {
      out.push({
        invitationId: i.id,
        emailAddress: i.emailAddress,
        role: asRole(i.role),
        createdAt: i.createdAt,
        expiresAt: i.expiresAt,
      });
    }
    if (page.data.length === 0 || out.length >= page.totalCount) return out;
  }
}

/** True when the signed-in user administers their active organization.
 *  Read from the session claim, which Clerk signs — never from a form. */
export async function isOrgAdmin(): Promise<boolean> {
  const { orgRole } = await auth();
  return orgRole === "org:admin";
}
