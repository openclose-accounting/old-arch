"use server";

import { revalidatePath } from "next/cache";
import { auth, clerkClient } from "@clerk/nextjs/server";

import { listMembers } from "@/lib/auth/organization";
import { asRole, type OrgRole } from "@/lib/auth/org-roles";
import { localMode } from "@/lib/local-development";

export type ActionResult = { ok: true } | { ok: false; error: string };

// Every write the Settings section can make.
//
// Server Actions are public HTTP endpoints: a signed-out stranger can POST to
// one. So nothing here takes an organization id or a role from its arguments —
// both are read from the verified Clerk session, and every organization-level
// action goes through `adminContext()` first. Arguments carry only the target
// (a user id, an email, a name), and even those are checked against the
// membership list before they are used.
//
// Membership lives ONLY in Clerk. None of these touch a tenant database
// directly; the `organizationMembership.*` webhook is what lands a new member's
// `users` row, and `webhooks.py` deliberately ignores the deletions (every
// `by_user_id` in the audit trail is a foreign key into that table).

/** Shape Clerk's API errors into one line a person can act on. */
function clerkMessage(e: unknown, fallback: string): string {
  const errors = (e as { errors?: { longMessage?: string; message?: string }[] })?.errors;
  const first = errors?.[0];
  return first?.longMessage || first?.message || fallback;
}

/** The signed-in admin and the organization they are administering.
 *
 *  `orgRole` is a claim in the session JWT — Clerk signs it, and it changes
 *  the moment the role does. Reading it here is what makes every action below
 *  safe to expose; hiding the buttons in the UI is only a courtesy. */
async function adminContext(): Promise<
  { ok: true; userId: string; orgId: string } | { ok: false; error: string }
> {
  if (localMode) return { ok: false, error: "Hosted account management is disabled in local mode." };
  const { userId, orgId, orgRole } = await auth();
  if (!userId) return { ok: false, error: "Not signed in." };
  if (!orgId) return { ok: false, error: "No organization is open." };
  if (orgRole !== "org:admin")
    return { ok: false, error: "Only organization admins can change this." };
  return { ok: true, userId, orgId };
}

/** Both settings pages plus the layout's nav read from Clerk, so the whole
 *  subtree is revalidated rather than one path. */
function revalidateSettings() {
  revalidatePath("/settings", "layout");
}

// --- general ----------------------------------------------------------------

/** Your own name, straight into Clerk — the source of truth for identity.
 *  Clerk usually has this already (from sign-up or an OAuth provider); this is
 *  just where it gets corrected. `webhooks.py`'s `user.updated` handler is what
 *  keeps the tenant database's `users` projection in step — nothing here writes
 *  Neon directly. Ungated: everyone edits their own name, regardless of role. */
export async function saveProfile(
  firstName: string,
  lastName: string,
): Promise<ActionResult> {
  if (localMode) return { ok: false, error: "The local operator identity is managed by this installation." };
  const { userId } = await auth();
  if (!userId) return { ok: false, error: "Not signed in." };

  try {
    const client = await clerkClient();
    await client.users.updateUser(userId, {
      firstName: firstName.trim(),
      lastName: lastName.trim(),
    });
    revalidateSettings();
    return { ok: true };
  } catch (e) {
    return { ok: false, error: clerkMessage(e, "Could not save your name.") };
  }
}

// --- members ----------------------------------------------------------------

/** Invite someone by email. Clerk sends the mail and owns the link; this app
 *  never sees a token.
 *
 *  `redirectUrl` is where the emailed link LANDS — and landing there is what
 *  accepts the invitation, which makes the choice of page load-bearing. Clerk
 *  appends `__clerk_ticket` (the invitation token) and `__clerk_status`
 *  (`sign_in` if the person already has an account, `sign_up` if not) to it,
 *  and the page has to hand that ticket to Clerk. `<SignIn />` does exactly
 *  that for both cases, so this points at `/sign-in`.
 *
 *  It must NOT point at an app page. `/select-organization` was the obvious
 *  choice and was wrong: it is behind `auth.protect()`, so the middleware
 *  bounced the invitee to `/sign-in?redirect_url=<the whole url>`, which buries
 *  `__clerk_ticket` inside a nested parameter where `<SignIn />` never looks
 *  for it. The invitee signed in perfectly happily, the ticket was never
 *  redeemed, and the invitation sat at `pending` forever while they were told
 *  they belong to no organization. Verified against Clerk's API: one accepted
 *  sign-in, zero memberships, invitation still pending.
 *
 *  Local development uses `http://localhost:3000`; deployments can provide a
 *  different public origin when invitations must return to a hosted app. */
export async function inviteMember(email: string, role: OrgRole): Promise<ActionResult> {
  const ctx = await adminContext();
  if (!ctx.ok) return ctx;

  const emailAddress = email.trim().toLowerCase();
  if (!emailAddress) return { ok: false, error: "Enter an email address." };
  // Deliberately loose: Clerk validates properly and returns a better message
  // than a regex here could. This only catches the obvious paste mistake.
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(emailAddress))
    return { ok: false, error: `"${emailAddress}" doesn't look like an email address.` };

  // Local development has a stable default. Deployments may still override it
  // through the real environment, but it is not a required secret.
  const appUrl = process.env.NEXT_PUBLIC_APP_URL ?? "http://localhost:3000";

  try {
    const clerk = await clerkClient();
    await clerk.organizations.createOrganizationInvitation({
      organizationId: ctx.orgId,
      emailAddress,
      role,
      inviterUserId: ctx.userId,
      ...(appUrl ? { redirectUrl: `${appUrl}/sign-in` } : {}),
    });
    revalidateSettings();
    return { ok: true };
  } catch (e) {
    return { ok: false, error: clerkMessage(e, "Could not send that invitation.") };
  }
}

/** Cancel an invitation that hasn't been accepted. The emailed link stops
 *  working; the person is not notified. */
export async function revokeInvitation(invitationId: string): Promise<ActionResult> {
  const ctx = await adminContext();
  if (!ctx.ok) return ctx;

  try {
    const clerk = await clerkClient();
    await clerk.organizations.revokeOrganizationInvitation({
      organizationId: ctx.orgId,
      invitationId,
      requestingUserId: ctx.userId,
    });
    revalidateSettings();
    return { ok: true };
  } catch (e) {
    return { ok: false, error: clerkMessage(e, "Could not cancel that invitation.") };
  }
}

/** Promote a member to admin, or demote an admin to member.
 *
 *  Two things this refuses, both of which Clerk would allow:
 *
 *  - Changing your OWN role. Demoting yourself is how an organization ends up
 *    with no one who can undo it; that path is `transferOwnership`, which is
 *    explicit about handing control over first.
 *  - Demoting the last admin. Clerk enforces this too, but only sometimes and
 *    with a worse message. */
export async function changeRole(userId: string, role: OrgRole): Promise<ActionResult> {
  const ctx = await adminContext();
  if (!ctx.ok) return ctx;
  if (userId === ctx.userId)
    return { ok: false, error: "Use Transfer ownership to change your own role." };

  try {
    const members = await listMembers(ctx.orgId);
    const target = members.find((m) => m.userId === userId);
    if (!target) return { ok: false, error: "That person is no longer in this organization." };
    if (target.role === role) return { ok: true };

    if (role === "org:member" && countAdmins(members) <= 1)
      return { ok: false, error: "An organization needs at least one admin." };

    const clerk = await clerkClient();
    await clerk.organizations.updateOrganizationMembership({
      organizationId: ctx.orgId,
      userId,
      role,
    });
    revalidateSettings();
    return { ok: true };
  } catch (e) {
    return { ok: false, error: clerkMessage(e, "Could not change that role.") };
  }
}

/** Remove someone from the organization.
 *
 *  Their work stays: cases, notes and every `by_user_id` reference are the
 *  tenant database's, and `webhooks.py` ignores `organizationMembership.deleted`
 *  precisely so the audit trail keeps resolving. What they lose is access. */
export async function removeMember(userId: string): Promise<ActionResult> {
  const ctx = await adminContext();
  if (!ctx.ok) return ctx;
  if (userId === ctx.userId)
    return { ok: false, error: "You can't remove yourself. Transfer ownership first." };

  try {
    const members = await listMembers(ctx.orgId);
    const target = members.find((m) => m.userId === userId);
    if (!target) return { ok: true }; // Already gone; the screen just hadn't caught up.
    if (target.role === "org:admin" && countAdmins(members) <= 1)
      return { ok: false, error: "An organization needs at least one admin." };

    const clerk = await clerkClient();
    await clerk.organizations.deleteOrganizationMembership({
      organizationId: ctx.orgId,
      userId,
    });
    revalidateSettings();
    return { ok: true };
  } catch (e) {
    return { ok: false, error: clerkMessage(e, "Could not remove that member.") };
  }
}

/** Hand the organization over: make them an admin, then step down to member.
 *
 *  Clerk has no separate "owner" — `created_by` is a fact about the past and
 *  cannot be reassigned — so ownership here IS the admin role, and this is the
 *  one operation that takes yours away. The promotion happens FIRST on purpose:
 *  if the second call fails, the organization has two admins (recoverable) and
 *  not zero (not). */
export async function transferOwnership(userId: string): Promise<ActionResult> {
  const ctx = await adminContext();
  if (!ctx.ok) return ctx;
  if (userId === ctx.userId) return { ok: false, error: "You already administer this organization." };

  try {
    const members = await listMembers(ctx.orgId);
    const target = members.find((m) => m.userId === userId);
    if (!target) return { ok: false, error: "That person is no longer in this organization." };

    const clerk = await clerkClient();
    if (target.role !== "org:admin") {
      await clerk.organizations.updateOrganizationMembership({
        organizationId: ctx.orgId,
        userId,
        role: "org:admin",
      });
    }
    await clerk.organizations.updateOrganizationMembership({
      organizationId: ctx.orgId,
      userId: ctx.userId,
      role: "org:member",
    });
    revalidateSettings();
    return { ok: true };
  } catch (e) {
    return { ok: false, error: clerkMessage(e, "Could not transfer ownership.") };
  }
}

function countAdmins(members: { role: OrgRole }[]): number {
  return members.filter((m) => asRole(m.role) === "org:admin").length;
}

// --- organization -----------------------------------------------------------

/** Rename the organization.
 *
 *  Clerk owns the name — `settings.py` has no name field for exactly this
 *  reason — and the `organization.updated` webhook is what carries the new one
 *  into the control plane's `organizations` row. Nothing here writes it twice. */
export async function renameOrganization(name: string): Promise<ActionResult> {
  const ctx = await adminContext();
  if (!ctx.ok) return ctx;

  const trimmed = name.trim();
  if (!trimmed) return { ok: false, error: "An organization needs a name." };

  try {
    const clerk = await clerkClient();
    await clerk.organizations.updateOrganization(ctx.orgId, { name: trimmed });
    revalidateSettings();
    revalidatePath("/", "layout");
    return { ok: true };
  } catch (e) {
    return { ok: false, error: clerkMessage(e, "Could not rename the organization.") };
  }
}

/** Delete the organization. There is no undo.
 *
 *  `confirmation` must equal the organization's current name, checked HERE
 *  against Clerk rather than in the browser — the dialog that asks for it is a
 *  courtesy, this is the check.
 *
 *  What this does NOT do: tear down the tenant database. `webhooks.py` ignores
 *  `organization.deleted`, so the Neon project outlives the organization and
 *  has to be removed by hand. That is deliberate for an audit product — the
 *  records survive the workspace — but it means deleting here strands storage
 *  rather than reclaiming it. */
export async function deleteOrganization(confirmation: string): Promise<ActionResult> {
  const ctx = await adminContext();
  if (!ctx.ok) return ctx;

  try {
    const clerk = await clerkClient();
    const organization = await clerk.organizations.getOrganization({ organizationId: ctx.orgId });
    if (confirmation.trim() !== organization.name)
      return { ok: false, error: "That doesn't match the organization's name." };

    await clerk.organizations.deleteOrganization(ctx.orgId);
    revalidatePath("/", "layout");
    return { ok: true };
  } catch (e) {
    return { ok: false, error: clerkMessage(e, "Could not delete the organization.") };
  }
}
