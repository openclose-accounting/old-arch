import type { NextRequest } from "next/server";
import { clerkClient } from "@clerk/nextjs/server";
import { verifyWebhook } from "@clerk/nextjs/webhooks";

import { apiFetch } from "@/lib/api/client";

// The ONLY route handler in this app.
//
// Everything else talks to the backend through `lib/api/*` from a Server
// Component or Server Action — a Next handler that forwards to FastAPI is a
// second hop and a second place for the contract to drift. This one exists
// because something external posts to it: Clerk.
//
// Why it is needed at all: `users` in the tenant database is a PROJECTION of
// Clerk (`table2.md` B1), not an auth table. Without this, a name changed in
// Clerk never reaches the database, and a second member invited to an
// organization has no row for `by_user_id` to reference — which every
// human-authored record needs.

type Forward = { clerk_organization_id: string; type: string; data: unknown; creator?: unknown };

export async function POST(req: NextRequest) {
  let evt;
  try {
    // Verifies the Svix signature against CLERK_WEBHOOK_SIGNING_SECRET. An
    // unverified body here would let anyone write rows into a tenant database.
    evt = await verifyWebhook(req);
  } catch {
    return new Response("invalid signature", { status: 400 });
  }

  let forwards: Forward[];
  try {
    forwards = await toForwards(evt.type, evt.data as unknown as Record<string, unknown>);
  } catch {
    // Clerk's API failed us mid-lookup; 500 so Clerk redelivers.
    return new Response("could not resolve the event's organizations", { status: 500 });
  }

  // A user with no organization has no database to land in. Not an error —
  // it happens between sign-up and creating/joining one — so it is
  // acknowledged and dropped rather than retried forever. The membership
  // event that follows carries the same profile.
  if (forwards.length === 0) return new Response("no organization; ignored", { status: 202 });

  try {
    for (const body of forwards) {
      await apiFetch("/webhooks/clerk", { method: "POST", body: JSON.stringify(body) });
    }
  } catch {
    // 500 so Clerk retries. Dropping a user event silently is how a database
    // ends up with a `by_user_id` pointing at a row that was never written.
    // A retry re-sends to organizations that already succeeded; the backend
    // upserts on Clerk's id, so that is harmless.
    return new Response("backend rejected the event", { status: 500 });
  }

  return new Response("ok", { status: 200 });
}

/** One backend call per organization the event concerns. */
async function toForwards(type: string, data: Record<string, unknown>): Promise<Forward[]> {
  // `organization.*` events carry the organization itself as `data`.
  if (type.startsWith("organization.")) {
    const orgId = data.id as string;
    if (type !== "organization.created") return [{ clerk_organization_id: orgId, type, data }];

    // The event names its creator only by id. Looked up here so the first
    // member is seeded with a name and email rather than nulls.
    const createdBy = data.created_by as string | undefined;
    const creator = createdBy ? await profileOf(createdBy) : undefined;
    return [{ clerk_organization_id: orgId, type, data, creator }];
  }

  // Membership events nest their organization under `data.organization`.
  if ("organization" in data) {
    const orgId = (data.organization as { id: string }).id;
    return [{ clerk_organization_id: orgId, type, data }];
  }

  // `user.*` events carry no organization at all — yet a user.updated is
  // exactly how a name edited in Settings reaches the tenant `users` table.
  // So: once for every organization this user belongs to.
  if (type.startsWith("user.")) {
    // The backend ignores deletions (users rows are FK targets), and a deleted
    // user's memberships can't be looked up anyway — asking would 404 and
    // have Clerk redeliver forever.
    if (type === "user.deleted") return [];
    const userId = data.id as string;
    const orgIds = await organizationsOf(userId);
    return orgIds.map((orgId) => ({ clerk_organization_id: orgId, type, data }));
  }

  const orgId = data.organization_id as string | undefined;
  return orgId ? [{ clerk_organization_id: orgId, type, data }] : [];
}

async function profileOf(userId: string) {
  const user = await (await clerkClient()).users.getUser(userId);
  return {
    email: user.primaryEmailAddress?.emailAddress ?? null,
    first_name: user.firstName,
    last_name: user.lastName,
  };
}

async function organizationsOf(userId: string): Promise<string[]> {
  const clerk = await clerkClient();
  const ids: string[] = [];
  const limit = 100;
  for (let offset = 0; ; offset += limit) {
    const page = await clerk.users.getOrganizationMembershipList({ userId, limit, offset });
    ids.push(...page.data.map((m) => m.organization.id));
    if (ids.length >= page.totalCount || page.data.length === 0) return ids;
  }
}
