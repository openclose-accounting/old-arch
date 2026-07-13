import Link from "next/link";

import { apiFetch } from "@/lib/api";
import type { CasesResponse } from "@/lib/types";

export default async function CasePicker() {
  const { cases } = await apiFetch<CasesResponse>("/cases");

  return (
    <main className="mx-auto flex min-h-screen max-w-xl flex-col gap-4 p-12">
      <h1 className="text-2xl font-semibold">tax audit</h1>
      <p className="text-sm text-muted-foreground">Select a case to audit.</p>
      <ul className="divide-y divide-border rounded-lg border border-border">
        {cases.map((id) => (
          <li key={id}>
            <Link
              href={`/case/${id}`}
              className="block px-4 py-3 text-sm hover:bg-muted"
            >
              {id}
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}
