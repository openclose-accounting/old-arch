"use server";

import { createCase, type CreateCaseInput } from "@/lib/api/cases";

export type ActionResult<T> = { ok: true; data: T } | { ok: false; error: string };

/** Create only the case metadata. File bytes use the existing multipart action in
 * the case workspace; a filename is not a workbook and must never be recorded as
 * if its bytes were stored. */
export async function submitCase(
  input: CreateCaseInput,
): Promise<ActionResult<{ case_id: string }>> {
  if (!input.name.trim()) return { ok: false, error: "Case name is required." };
  if (!input.entity_type.trim()) return { ok: false, error: "Entity type is required." };
  if (!input.country.trim()) return { ok: false, error: "Country is required." };

  try {
    return { ok: true, data: await createCase(input) };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not create the case." };
  }
}
