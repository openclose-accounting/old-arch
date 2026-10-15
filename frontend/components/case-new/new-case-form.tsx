"use client";

import { useState, useTransition } from "react";
import { useRouter } from "next/navigation";

import { submitCase } from "@/app/case/new/actions";
import { uploadCaseFiles } from "@/app/case/[id]/actions";
import { Button } from "@/components/ui/button";
import type { CaseMode } from "@/lib/types";

// Name the case, say who it's for, pick a mode, go. Everything asked for here is a
// `not null` column on `case_metadata`, or — entity type / country — required by this
// form even though the column itself is nullable (see `CreateCaseInput`).
//
// entity_type/country/client_notes moved here from a singleton organization-level row
// (`backend/store/schema/organization.sql` § "One identity table, not two — resolved reversed"): a tenant
// database holds many cases across many clients, and one org-wide value could only
// ever describe one of them.
//
// The case period USED to be here and is deliberately gone: those columns are nullable
// now, and the opener rarely knows the period when the workbooks land. `case_prep.dims`
// consults the bounds only to break date ambiguities it cannot break alone, so asking up
// front bought a guess rather than a fact. It is set later, on the case itself.
//
// Workbooks are optional too — a case can be opened empty and have files uploaded after.
// That is why the submit button no longer gates on `uploads.length`.

// Suggestions, not a closed list: both columns are `text` in the schema, and a
// hard-coded select would reject a legitimate entity form or country outright.
// A datalist suggests without constraining.
const ENTITY_TYPES = [
  "Sdn Bhd",
  "Berhad",
  "Sole Proprietorship",
  "Partnership",
  "Limited Liability Partnership",
];
const COUNTRIES = ["Malaysia", "Singapore", "Indonesia", "Thailand", "Hong Kong", "Australia"];

const inputClass =
  "h-9 rounded-lg border border-border bg-background px-3 text-sm outline-none " +
  "focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50";

type Upload = { file: File; outlet: string };

export function NewCaseForm() {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [mode, setMode] = useState<CaseMode>("accounting");
  const [entityType, setEntityType] = useState("");
  const [country, setCountry] = useState("");
  const [clientNotes, setClientNotes] = useState("");
  const [uploads, setUploads] = useState<Upload[]>([]);

  function addFiles(list: FileList | null) {
    if (!list) return;
    setUploads((prev) => [
      ...prev,
      ...Array.from(list).map((file) => ({ file, outlet: "" })),
    ]);
  }

  function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    startTransition(async () => {
      const res = await submitCase({
        name: name.trim(),
        mode,
        entity_type: entityType.trim(),
        country: country.trim(),
        client_notes: clientNotes.split("\n").filter((n) => n.trim()),
      });
      if (!res.ok) return setError(res.error);

      if (uploads.length > 0) {
        const form = new FormData();
        uploads.forEach((upload) => {
          form.append("files", upload.file, upload.file.name);
          form.append("outlets", upload.outlet.trim());
        });
        const uploadResult = await uploadCaseFiles(res.data.case_id, form);
        if (!uploadResult.ok) {
          return setError(
            `${uploadResult.error} Case ${res.data.case_id} was created; open it from Cases to retry.`,
          );
        }
      }

      router.push(`/case/${encodeURIComponent(res.data.case_id)}`);
    });
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-5">
      <div className="grid gap-4 sm:grid-cols-2">
        {/* A name, not an id. The backend mints `case-NNN` and returns it, so
            there is nothing here for the user to invent — and nothing they can
            later rename that history points at. */}
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-medium">Case name</span>
          <input
            className={inputClass}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Chua A — February 2026"
            required
          />
        </label>
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-medium">Mode</span>
          <select
            className={inputClass}
            value={mode}
            onChange={(e) => setMode(e.target.value as CaseMode)}
          >
            <option value="accounting">accounting</option>
            <option value="tax">OpenClose reconciliation</option>
          </select>
        </label>
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-medium">Entity type</span>
          <input
            className={inputClass}
            list="entity-types"
            value={entityType}
            onChange={(e) => setEntityType(e.target.value)}
            placeholder="Sdn Bhd"
            required
          />
          <datalist id="entity-types">
            {ENTITY_TYPES.map((t) => (
              <option key={t} value={t} />
            ))}
          </datalist>
        </label>
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-medium">Country</span>
          <input
            className={inputClass}
            list="countries"
            value={country}
            onChange={(e) => setCountry(e.target.value)}
            placeholder="Malaysia"
            required
          />
          <datalist id="countries">
            {COUNTRIES.map((c) => (
              <option key={c} value={c} />
            ))}
          </datalist>
        </label>
      </div>

      <label className="flex flex-col gap-1.5">
        <span className="text-sm font-medium">
          Notes <span className="font-normal text-muted-foreground">(optional)</span>
        </span>
        <textarea
          className={`${inputClass} h-20 resize-none py-2`}
          value={clientNotes}
          onChange={(e) => setClientNotes(e.target.value)}
          placeholder="One per line. Anything the audit should know up front."
        />
      </label>

      <div className="flex flex-col gap-2">
        <span className="text-sm font-medium">
          Workbooks <span className="font-normal text-muted-foreground">(optional)</span>
        </span>
        <label className="flex cursor-pointer flex-col items-center gap-1 rounded-xl border border-dashed border-border py-8 text-center hover:border-ring">
          <span className="text-sm">Choose files</span>
          <span className="text-xs text-muted-foreground">.xlsx, .xls, .csv</span>
          <input
            type="file"
            multiple
            accept=".xlsx,.xls,.csv"
            className="hidden"
            onChange={(e) => addFiles(e.target.files)}
          />
        </label>

        {uploads.length > 0 && (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-muted-foreground">
                <th className="py-1 font-normal">file</th>
                <th className="py-1 font-normal">outlet (optional)</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {uploads.map((u, i) => (
                <tr key={`${u.file.name}-${i}`} className="border-t border-border">
                  <td className="py-1.5 pr-2">{u.file.name}</td>
                  <td className="py-1.5 pr-2">
                    <input
                      className="h-7 w-full rounded-md border border-border bg-background px-2 text-xs"
                      value={u.outlet}
                      onChange={(e) =>
                        setUploads((prev) =>
                          prev.map((p, j) => (j === i ? { ...p, outlet: e.target.value } : p)),
                        )
                      }
                    />
                  </td>
                  <td className="py-1.5">
                    <button
                      type="button"
                      onClick={() => setUploads((prev) => prev.filter((_, j) => j !== i))}
                      className="text-xs text-muted-foreground hover:text-destructive"
                    >
                      remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {error && (
        <p className="rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {error}
        </p>
      )}

      <Button type="submit" size="lg" disabled={pending}>
        {pending ? "Creating…" : "Create case"}
      </Button>
    </form>
  );
}
