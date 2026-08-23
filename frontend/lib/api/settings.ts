// Organization settings. The one resource that spans both databases.

import type { SettingsResponse } from "@/lib/types";

import { scopedFetch } from "./client";

/** Organization profile, members, and workspace health in one call.
 *
 *  The backend joins two sources here: `organizations` / `organization_databases`
 *  in the control plane, and `organization_metadata` / `users` in the tenant
 *  database. That join is the backend's job, not this app's — the frontend must
 *  not learn that the control plane exists. */
export async function getSettings(): Promise<SettingsResponse> {
  return scopedFetch<SettingsResponse>("/settings");
}

export interface UpdateOrganizationInput {
  /** Tenant `organization_metadata` — no name column there, by design. The
   *  organization's name isn't here: it's Clerk's, synced into the control
   *  plane by the `organization.updated` webhook, not editable from this app. */
  entity_type?: string;
  country?: string;
  client_notes?: string[];
}

export async function updateOrganization(
  input: UpdateOrganizationInput,
): Promise<SettingsResponse> {
  return scopedFetch<SettingsResponse>("/settings/organization", {
    method: "PATCH",
    body: JSON.stringify(input),
  });
}
