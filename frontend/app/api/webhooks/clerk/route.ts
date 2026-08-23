import type { NextRequest } from "next/server";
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

export async function POST(req: NextRequest) {
  let evt;
  try {
    // Verifies the Svix signature against CLERK_WEBHOOK_SIGNING_SECRET. An
    // unverified body here would let anyone write rows into a tenant database.
    evt = await verifyWebhook(req);
  } catch {
    return new Response("invalid signature", { status: 400 });
  }

  // `organization.*` events carry the organization itself as `data` (its own
  // `id`, no nesting) — unlike membership events, which nest it under
  // `data.organization`.
  const orgId = evt.type.startsWith("organization.")
    ? (evt.data as { id: string }).id
    : "organization" in evt.data
      ? (evt.data.organization as { id: string }).id
      : (evt.data as { organization_id?: string }).organization_id;

  // A user event with no organization has no database to land in. Not an error —
  // it happens between sign-up and onboarding — so it is acknowledged and
  // dropped rather than retried forever.
  if (!orgId) return new Response("no organization; ignored", { status: 202 });

  try {
    await apiFetch("/webhooks/clerk", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        clerk_organization_id: orgId,
        type: evt.type,
        data: evt.data,
      }),
    });
  } catch {
    // 500 so Clerk retries. Dropping a user event silently is how a database
    // ends up with a `by_user_id` pointing at a row that was never written.
    return new Response("backend rejected the event", { status: 500 });
  }

  return new Response("ok", { status: 200 });
}
