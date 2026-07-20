import Link from "next/link";

import { apiFetch } from "@/lib/api";
import type { CaseFilesResponse } from "@/lib/types";

export default async function CaseFilesPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const { files } = await apiFetch<CaseFilesResponse>(`/cases/${id}/files`);

  return (
    <main className="mx-auto max-w-2xl space-y-4 p-6">
      <div className="flex items-center justify-between">
        <h1 className="text-lg font-medium text-foreground">{id} — Files</h1>
        <Link href={`/case/${id}`} className="text-sm text-muted-foreground hover:text-foreground">
          ← back to overview
        </Link>
      </div>
      <ul className="divide-y divide-border rounded-lg border border-border">
        {files.map((f) => (
          <li key={f.file}>
            {f.prepped ? (
              <Link
                href={`/case/${id}/files/${encodeURIComponent(f.file)}`}
                className="flex items-center justify-between px-4 py-3 text-sm hover:bg-muted"
              >
                <span>{f.file}</span>
                <span className="text-xs text-muted-foreground">{f.outlet ?? "—"}</span>
              </Link>
            ) : (
              <div className="flex items-center justify-between px-4 py-3 text-sm text-muted-foreground">
                <span>{f.file}</span>
                <span className="text-xs">not prepped</span>
              </div>
            )}
          </li>
        ))}
      </ul>
    </main>
  );
}
