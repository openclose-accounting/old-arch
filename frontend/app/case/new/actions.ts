"use server";

import { createCase, type CreateCaseInput } from "@/lib/api/cases";

export type ActionResult<T> = { ok: true; data: T } | { ok: false; error: string };

/** Creates `case_metadata` and one `file_profiles` row per upload, then kicks p1.
 *
 *  The upload itself is a multipart POST straight to the backend — file bytes
 *  through a Server Action would be serialised into the action payload, which is
 *  the wrong shape for a workbook. This action creates the case record; the form
 *  posts the files. */
export async function submitCase(
  input: CreateCaseInput,
): Promise<ActionResult<{ case_id: string }>> {
  if (!input.case_id.trim()) return { ok: false, error: "Case id is required." };
  if (!input.files.length) return { ok: false, error: "Upload at least one workbook." };
  if (input.period_end < input.period_start) {
    // The same invariant `case_metadata_period` enforces in the schema. Checked
    // here too so the user sees it before a 500 does.
    return { ok: false, error: "Period end is before period start." };
  }

  try {
    return { ok: true, data: await createCase(input) };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not create the case." };
  }
}
