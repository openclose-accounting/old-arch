// The shape of a membership, and the two pure things the UI does with one.
//
// Split from `organization.ts` because that file is `server-only` — it holds a
// Clerk secret key — while `members-panel.tsx` is a client component that needs
// the same types and the same "what do we call this person" rule. Anything here
// must stay pure: no Clerk import, no secret, nothing that reads a session.

/** The two roles this app uses. Clerk allows custom roles per instance; we
 *  create none, so anything unrecognised is treated as a plain member. */
export type OrgRole = "org:admin" | "org:member";

export const ROLE_LABEL: Record<OrgRole, string> = {
  "org:admin": "Admin",
  "org:member": "Member",
};

export function asRole(role: string): OrgRole {
  return role === "org:admin" ? "org:admin" : "org:member";
}

export interface OrgMember {
  /** The Clerk membership id — what `revoke`/`update` address, not the user. */
  membershipId: string;
  userId: string;
  role: OrgRole;
  /** Email, or whatever identifier the user signed up with. */
  identifier: string;
  firstName: string | null;
  lastName: string | null;
  imageUrl: string | null;
  createdAt: number;
}

export interface OrgInvitation {
  invitationId: string;
  emailAddress: string;
  role: OrgRole;
  createdAt: number;
  expiresAt: number;
}

/** Display name, falling back to the identifier — a member invited five
 *  minutes ago has an email and nothing else. */
export function memberName(m: OrgMember): string {
  return [m.firstName, m.lastName].filter(Boolean).join(" ") || m.identifier;
}
