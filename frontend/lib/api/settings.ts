// Organization settings — read-only. Name is Clerk's (routing metadata, synced
// into the control plane by the `organization.updated` webhook); everything
// else here is members and workspace health. Nothing at this level is
// editable from this app any more — entity type / country / client notes are
// per-case (`case/new`'s form), not organization-wide.

import type { SettingsResponse } from "@/lib/types";

import { scopedFetch } from "./client";

/** Organization profile, members, and workspace health in one call.
 *
 *  The backend joins two sources here: `organizations` / `organization_databases`
 *  in the control plane, and `users` in the tenant database. That join is the
 *  backend's job, not this app's — the frontend must not learn that the
 *  control plane exists. */
export async function getSettings(): Promise<SettingsResponse> {
  return scopedFetch<SettingsResponse>("/settings");
}
