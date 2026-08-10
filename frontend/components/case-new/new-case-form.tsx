"use client";

import { useState, useTransition } from "react";
import { useRouter } from "next/navigation";

import { submitCase } from "@/app/case/new/actions";
import { Button } from "@/components/ui/button";
import type { CaseMode } from "@/lib/types";

// Upload workbooks, name the period, go. Everything asked for here is a `not
// null` column on `case_metadata` or `file_profiles` — nothing is collected that
// the schema does not require.

const inputClass =
  "h-9 rounded-lg border border-border bg-background px-3 text-sm outline-none " +
  "focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50";

type Upload = { file: File; outlet: string };

export function NewCaseForm() {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  const [caseId, setCaseId] = useState("");
  const [mode, setMode] = useState<CaseMode>("accounting");
  const [periodStart, setPeriodStart] = useState("");
  const [periodEnd, setPeriodEnd] = useState("");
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
        case_id: caseId.trim(),
        mode,
        period_start: periodStart,
        period_end: periodEnd,
        files: uploads.map((u) => ({
          filename: u.file.name,
          // Nullable on `file_profiles` — CCR has no outlet, and an empty string
          // is not the same fact as "none".
          outlet: u.outlet.trim() || null,
        })),
      });
      if (!res.ok) return setError(res.error);
      router.push(`/case/${encodeURIComponent(res.data.case_id)}`);
    });
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-5">
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-medium">Case id</span>
          <input
            className={inputClass}
            value={caseId}
            onChange={(e) => setCaseId(e.target.value)}
            placeholder="chua-a-2026-02"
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
            <option value="tax">tax</option>
          </select>
        </label>
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-medium">Period start</span>
          <input
            type="date"
            className={inputClass}
            value={periodStart}
            onChange={(e) => setPeriodStart(e.target.value)}
            required
          />
        </label>
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-medium">Period end</span>
          <input
            type="date"
            className={inputClass}
            value={periodEnd}
            onChange={(e) => setPeriodEnd(e.target.value)}
            required
          />
        </label>
      </div>

      <div className="flex flex-col gap-2">
        <span className="text-sm font-medium">Workbooks</span>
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

      <Button type="submit" size="lg" disabled={pending || uploads.length === 0}>
        {pending ? "Creating…" : "Create case"}
      </Button>
    </form>
  );
}
