import type { ReactNode } from "react";

import { requireReadyOrganization } from "@/lib/auth/require-organization";

// Thin, and only a gate. The case page renders its own header (`CaseHeader`) —
// the old layout's title bar, freshness banner and refresh button were all
// artefacts of reading pipeline output off disk, where a case could go stale
// under you between renders.
export default async function CaseLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  // Fail closed, matching routing.py: an organization that is not `ready` cannot
  // be served, so there is nothing to render here rather than an error to catch.
  await requireReadyOrganization(`/case/${encodeURIComponent(id)}`);

  return children;
}
