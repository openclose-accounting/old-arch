"use client";

import { useRouter } from "next/navigation";

export function CaseSwitcher({ cases, currentId }: { cases: string[]; currentId: string }) {
  const router = useRouter();

  return (
    <select
      value={currentId}
      onChange={(e) => router.push(`/case/${e.target.value}`)}
      className="rounded-md border border-border bg-background px-2 py-1 text-sm"
      aria-label="Switch case"
    >
      {cases.map((id) => (
        <option key={id} value={id}>
          {id}
        </option>
      ))}
    </select>
  );
}
