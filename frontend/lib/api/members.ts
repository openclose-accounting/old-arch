// Members — the signed-in human's own `users` row. Mirrors
// `backend/services/client-api/clientapi/routers/members.py`.

import { scopedFetch } from "./client";

export interface MemberProfile {
  email: string | null;
  first_name: string | null;
  last_name: string | null;
}

/** Insert-if-missing. The user and organization come from the Clerk session
 *  inside `scopedFetch`; only the profile is passed, for the row's columns. */
export async function ensureMember(profile: MemberProfile): Promise<void> {
  await scopedFetch<unknown>("/members/me", {
    method: "POST",
    body: JSON.stringify(profile),
  });
}
