"use server";

import { revalidatePath } from "next/cache";
import { auth, clerkClient } from "@clerk/nextjs/server";

export type ActionResult = { ok: true } | { ok: false; error: string };

/** Your own name, straight into Clerk — the source of truth for identity.
 *  Clerk usually has this already (from sign-up or an OAuth provider); this is
 *  just where it gets corrected. `webhooks.py`'s `user.updated` handler is what
 *  keeps the tenant database's `users` projection in step — nothing here writes
 *  Neon directly. Ungated: everyone edits their own name, regardless of role. */
export async function saveProfile(
  firstName: string,
  lastName: string,
): Promise<ActionResult> {
  const { userId } = await auth();
  if (!userId) return { ok: false, error: "Not signed in." };

  try {
    const client = await clerkClient();
    await client.users.updateUser(userId, {
      firstName: firstName.trim(),
      lastName: lastName.trim(),
    });
    revalidatePath("/settings");
    return { ok: true };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not save your name." };
  }
}
