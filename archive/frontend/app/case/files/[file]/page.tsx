import Link from "next/link";

import { FileDemoGrid } from "@/components/files/file-demo-grid";
import { apiFetch } from "@/lib/api";
import type { FileDemoResponse } from "@/lib/types";

export default async function CaseFileDemoPage({
  params,
}: {
  params: Promise<{ id: string; file: string }>;
}) {
  const { id, file } = await params;

  let demo: FileDemoResponse | null = null;
  try {
    demo = await apiFetch<FileDemoResponse>(`/cases/${id}/files/${encodeURIComponent(file)}/demo`);
  } catch {
    demo = null;
  }

  return (
    <main className="mx-auto max-w-5xl space-y-4 p-6">
      <div className="flex items-center justify-between">
        <h1 className="text-lg font-medium text-foreground">{file}</h1>
        <Link href={`/case/${id}/files`} className="text-sm text-muted-foreground hover:text-foreground">
          ← back to files
        </Link>
      </div>
      {demo ? (
        <FileDemoGrid demo={demo} />
      ) : (
        <p className="text-sm text-destructive">Failed to load this file — it may not be prepped yet.</p>
      )}
    </main>
  );
}
