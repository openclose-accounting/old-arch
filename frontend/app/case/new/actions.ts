"use server";

import { createCase, type CreateCaseInput } from "@/lib/api/cases";

export type ActionResult<T> = { ok: true; data: T } | { ok: false; error: string };

/** Creates `case_metadata` and one `file_profiles` row per upload, then kicks p1.
 *
 *  The upload itself is a multipart POST straight to the backend — file bytes
 *  through a Server Action would be serialised into the action payload, which is
 *  the wrong shape for a workbook. This action creates the case record; the form
 *  posts the files, of which there may be none. */
export async function submitCase(
  input: CreateCaseInput,
): Promise<ActionResult<{ case_id: string }>> {
  // Workbooks are optional — a case may be opened empty and have files uploaded
  // afterwards — and the case period is no longer collected here at all
  // (`case_metadata.period_start/end` are nullable as of the 2026-08-11 migration).
  // entity_type/country ARE required: unlike period, an opener essentially
  // always knows who the client is (`lib/api/cases.ts`'s `CreateCaseInput`).
  if (!input.name.trim()) return { ok: false, error: "Case name is required." };
  if (!input.entity_type.trim()) return { ok: false, error: "Entity type is required." };
  if (!input.country.trim()) return { ok: false, error: "Country is required." };

  try {
    return { ok: true, data: await createCase(input) };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not create the case." };
  }
}
