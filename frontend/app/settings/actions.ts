"use server";

import { revalidatePath } from "next/cache";

import { updateOrganization, type UpdateOrganizationInput } from "@/lib/api/settings";

export type ActionResult = { ok: true } | { ok: false; error: string };

/** One action for both forms on the settings page.
 *
 *  The split into two forms is a UI honesty thing, not two write paths: `name`
 *  lands in the control plane and the rest in the tenant database, and the
 *  backend owns that fan-out. The frontend must not learn the control plane
 *  exists. */
export async function saveOrganization(
  input: UpdateOrganizationInput,
): Promise<ActionResult> {
  try {
    await updateOrganization(input);
    revalidatePath("/settings");
    return { ok: true };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not save." };
  }
}
