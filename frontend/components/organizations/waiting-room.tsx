"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import type { OnboardingStatus } from "@/lib/types";
import { getOnboardingStatus } from "@/app/organizations/actions";

// The screen holds for at least this long even if provisioning somehow
// finishes sooner — a screen that flashes past reads as a glitch, not a
// welcome. Real when landing here right after Clerk's popup: the
// `organization.created` webhook may not have even arrived yet.
const MIN_WAIT_MS = 2000;
const POLL_MS = 2000;

export function WaitingRoom({
  clerkOrgId,
  firstName,
  initialStatus,
}: {
  clerkOrgId: string;
  firstName: string;
  initialStatus: OnboardingStatus;
}) {
  const router = useRouter();
  const [status, setStatus] = useState<OnboardingStatus>(initialStatus);
  const shownAt = useRef(Date.now());

  useEffect(() => {
    // `absent` included: the webhook that claims the organization may not
    // have landed yet, which reads identically to "provisioning" from here.
    if (status.status !== "provisioning" && status.status !== "absent") return;
    let cancelled = false;

    const tick = async () => {
      const next = await getOnboardingStatus(clerkOrgId);
      if (cancelled) return;
      setStatus(next);

      if (next.status === "ready") {
        const elapsed = Date.now() - shownAt.current;
        const wait = Math.max(0, MIN_WAIT_MS - elapsed);
        setTimeout(() => {
          if (cancelled) return;
          // refresh() so the root route re-runs its server-side org check
          // with the organization now ready, instead of bouncing back here.
          router.refresh();
          router.push("/");
        }, wait);
        return;
      }
      if (next.status === "failed") return;
      setTimeout(tick, POLL_MS);
    };

    void tick();
    return () => {
      cancelled = true;
    };
  }, [status.status, clerkOrgId, router]);

  if (status.status === "failed") {
    return (
      <main className="mx-auto flex min-h-screen max-w-md flex-col items-center justify-center gap-4 p-8 text-center">
        <h1 className="text-2xl font-semibold">Setup didn&apos;t finish</h1>
        <p className="text-sm text-muted-foreground">
          {status.detail ?? "Provisioning failed."} Your organization was not left
          half-built — nothing will be served until setup completes.
        </p>
      </main>
    );
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col items-center justify-center gap-4 p-8 text-center">
      <h1 className="text-2xl font-semibold">
        {firstName ? `Welcome aboard, ${firstName}.` : "Welcome aboard."}
      </h1>
      <p className="text-sm text-muted-foreground">Setting up your private database…</p>
      <div className="h-1 w-48 overflow-hidden rounded-full bg-muted">
        <div
          className="h-full rounded-full bg-primary transition-all duration-500"
          // 5 provisioning steps, reported by create_organization()'s on_progress.
          style={{ width: `${((status.step ?? 0) / 5) * 100}%` }}
        />
      </div>
      {status.message && <p className="text-xs text-muted-foreground">{status.message}</p>}
    </main>
  );
}
