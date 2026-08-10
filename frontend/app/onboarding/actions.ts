"use server";

// Server actions for the onboarding wizard. These are the only place the Clerk
// session is verified — `backend/services/client-api/clientapi/onboarding.py` trusts the
// ids in the request body, so nothing may reach it without passing through here.

import { auth, clerkClient } from "@clerk/nextjs/server";

import * as onboardingApi from "@/lib/api/onboarding";
import type { OnboardingStatus } from "@/lib/types";

export type ActionResult<T> = { ok: true; data: T } | { ok: false; error: string };

/** Step 1 — the human's own name, straight into Clerk. Clerk owns identity; the
 *  `users` row in the tenant database is a projection of it, written later by
 *  the backend once the database exists. */
export async function saveProfile(
  firstName: string,
  lastName: string,
): Promise<ActionResult<null>> {
  const { userId } = await auth();
  if (!userId) return { ok: false, error: "Not signed in." };

  try {
    const client = await clerkClient();
    await client.users.updateUser(userId, {
      firstName: firstName.trim(),
      lastName: lastName.trim(),
    });
    return { ok: true, data: null };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not save your name." };
  }
}

export type StartOnboardingInput = {
  organizationName: string;
  entityType: string;
  country: string;
  clientNotes: string[];
};

/** Step 2 — create the Clerk organization, then hand it to the backend to
 *  provision a Neon project for.
 *
 *  The Clerk organization comes first because its id IS the join column the
 *  control plane stores (`organizations.clerk_organization_id`, routing.md T-04)
 *  and the one `routing.py` looks up. There is nothing to register without it. */
export async function startOnboarding(
  input: StartOnboardingInput,
): Promise<ActionResult<{ clerkOrganizationId: string; organizationId: string }>> {
  const { userId } = await auth();
  if (!userId) return { ok: false, error: "Not signed in." };

  const name = input.organizationName.trim();
  if (!name) return { ok: false, error: "Organization name is required." };
  if (!input.entityType.trim()) return { ok: false, error: "Entity type is required." };
  if (!input.country.trim()) return { ok: false, error: "Country is required." };

  const client = await clerkClient();
  const user = await client.users.getUser(userId);

  // Reuse an organization this user already created rather than minting a second
  // one: a refresh mid-wizard, or a retry after provisioning failed, must resume.
  let clerkOrganizationId: string;
  try {
    const existing = await client.users.getOrganizationMembershipList({ userId });
    const owned = existing.data.find((m) => m.organization.name === name);
    clerkOrganizationId = owned
      ? owned.organization.id
      : (await client.organizations.createOrganization({ name, createdBy: userId })).id;
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    // The likeliest cause by far, and invisible from the error text alone.
    return {
      ok: false,
      error: `Could not create the organization in Clerk (${msg}). If this persists, check that Organizations are enabled for this Clerk instance.`,
    };
  }

  try {
    const body = await onboardingApi.startProvisioning({
      clerk_organization_id: clerkOrganizationId,
      clerk_user_id: userId,
      organization_name: name,
      entity_type: input.entityType.trim(),
      country: input.country.trim(),
      client_notes: input.clientNotes.filter((n) => n.trim()).map((n) => n.trim()),
      email: user.primaryEmailAddress?.emailAddress ?? null,
      first_name: user.firstName,
      last_name: user.lastName,
    });
    return { ok: true, data: { clerkOrganizationId, organizationId: body.organization_id } };
  } catch {
    return { ok: false, error: "Could not reach the backend. Is client-api running?" };
  }
}

/** What the last step polls. Provisioning a Neon project takes tens of seconds,
 *  and `routing.py` refuses to serve the organization until it reports `ready`. */
// A server action wrapping the same call server components make directly. The
// wizard is a client component, and `lib/api/client.ts` pulls in
// `@clerk/nextjs/server` — importing it into the browser bundle would not build.
export async function getOnboardingStatus(
  clerkOrganizationId: string,
): Promise<OnboardingStatus> {
  return onboardingApi.getOnboardingStatus(clerkOrganizationId);
}
