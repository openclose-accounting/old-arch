import { notFound } from "next/navigation";

import { JourneyPanel } from "@/components/journey/journey-panel";
import { apiFetch } from "@/lib/api";
import type { Journey } from "@/lib/types";

// Full-page fallback for a direct /case/<id>/txn/<txnId> link — the same
// Journey overlay component, just not nested under a tab. The primary path
// is the `?txn=` query param handled in case/[id]/page.tsx (deep-linkable
// from any tab); this route exists for a bare "share this one transaction"
// link with no other tab state attached.
export default async function TxnPage({
  params,
}: {
  params: Promise<{ id: string; txnId: string }>;
}) {
  const { id, txnId } = await params;
  let journey: Journey | null = null;
  try {
    journey = await apiFetch<Journey>(`/cases/${id}/transactions/${txnId}`);
  } catch {
    journey = null;
  }
  if (journey === null) {
    notFound();
  }
  // JourneyPanel no longer wraps itself in the floating-sheet chrome (that
  // moved to DetailSheet, shared with Transaction Template Information on
  // the main case page) — this standalone route has no underlying page to
  // overlay, so it just needs a plain page-level container.
  return (
    <div className="mx-auto max-w-2xl border-x border-border">
      <JourneyPanel journey={journey} params={{}} />
    </div>
  );
}
