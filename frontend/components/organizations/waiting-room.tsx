"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import type { OnboardingStatus } from "@/lib/types";
import { pollOnboardingStatus, retryOnboarding } from "@/app/organizations/actions";

// The screen holds for at least this long even if provisioning somehow
// finishes sooner — a screen that flashes past reads as a glitch, not a
// welcome. Real when landing here right after Clerk's popup: the
// `organization.created` webhook may not have even arrived yet.
const MIN_WAIT_MS = 2000;
const POLL_MS = 2000;
// `absent` is not waited on: the screen starts setup itself on arrival (see
// the auto-start effect below). This is only the fallback for when that call
// failed too — after it, the screen offers a button instead of spinning.
const ABSENT_GRACE_MS = 30_000;
// Consecutive failed polls for this long get a quiet notice. Shorter blips —
// the API reloading — are not worth mentioning.
const UNREACHABLE_NOTICE_MS = 15_000;
// 5 provisioning steps, reported by create_organization()'s on_progress.
const TOTAL_STEPS = 5;

export function WaitingRoom({
  firstName,
  initialStatus,
  next,
}: {
  firstName: string;
  initialStatus: OnboardingStatus;
  next: string;
}) {
  const router = useRouter();
  const [status, setStatus] = useState<OnboardingStatus>(initialStatus);
  const [now, setNow] = useState(() => Date.now());
  const [absentSince, setAbsentSince] = useState<number | null>(() =>
    initialStatus.status === "absent" ? Date.now() : null,
  );
  const [unreachableSince, setUnreachableSince] = useState<number | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [retryError, setRetryError] = useState<string | null>(null);
  const shownAt = useRef(Date.now());

  const polling = status.status === "provisioning" || status.status === "absent";

  useEffect(() => {
    if (!polling) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;

    const tick = async () => {
      const latest = await pollOnboardingStatus();
      if (cancelled) return;
      const t = Date.now();
      setNow(t);
      if (latest === null) {
        setUnreachableSince((s) => s ?? t);
      } else {
        setUnreachableSince(null);
        setAbsentSince((s) => (latest.status === "absent" ? (s ?? t) : null));
        setStatus(latest);
        // `polling` flips and this effect's cleanup ends the loop.
        if (latest.status === "ready" || latest.status === "failed") return;
      }
      timer = setTimeout(tick, POLL_MS);
    };

    // The server rendered `initialStatus` a moment ago — no need to ask again
    // immediately.
    timer = setTimeout(tick, POLL_MS);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [polling]);

  useEffect(() => {
    if (status.status !== "ready") return;
    const wait = Math.max(0, MIN_WAIT_MS - (Date.now() - shownAt.current));
    const timer = setTimeout(() => {
      // refresh() so the destination re-runs its server-side org check with
      // the organization now ready, instead of bouncing back here.
      router.refresh();
      router.replace(next);
    }, wait);
    return () => clearTimeout(timer);
  }, [status.status, next, router]);

  // An organization the backend has never heard of: start its setup now
  // rather than wait for Clerk's `organization.created` webhook. That webhook
  // is unreliable in exactly the ways that matter — it can't reach localhost,
  // it needs a signing secret, and it was never sent at all for organizations
  // created before it was wired up — and waiting on it left people on this
  // screen at 0% indefinitely. Racing it is safe: the backend's claim is
  // atomic, so whichever arrives second just reports the run in progress.
  const autoStarted = useRef(false);
  useEffect(() => {
    if (initialStatus.status !== "absent" || autoStarted.current) return;
    autoStarted.current = true;
    void retry();
    // Once, on arrival. `retry` is recreated every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function retry() {
    setRetrying(true);
    setRetryError(null);
    const result = await retryOnboarding();
    setRetrying(false);
    if (!result.ok) {
      setRetryError(result.error);
      return;
    }
    const t = Date.now();
    setNow(t);
    setAbsentSince(result.status.status === "absent" ? t : null);
    setStatus(result.status);
  }

  const retryControls = (
    <div className="flex flex-col items-center gap-2">
      <Button onClick={retry} disabled={retrying}>
        {retrying ? "Starting…" : "Try again"}
      </Button>
      {retryError && <p className="text-xs text-destructive">{retryError}</p>}
      <p className="text-xs text-muted-foreground">
        Or switch to another organization from the menu above.
      </p>
    </div>
  );

  if (status.status === "failed") {
    return (
      <main className="mx-auto flex w-full max-w-md flex-1 flex-col items-center justify-center gap-4 p-8 text-center">
        <h1 className="font-heading text-2xl font-semibold">Setup didn&apos;t finish</h1>
        <p className="text-sm text-muted-foreground">
          {status.detail ?? "Provisioning failed."} Your organization was not left
          half-built — nothing will be served until setup completes.
        </p>
        {status.retryable === false ? (
          <p className="text-xs text-muted-foreground">
            This one can&apos;t be retried from here. Switch to another organization
            from the menu above.
          </p>
        ) : (
          retryControls
        )}
      </main>
    );
  }

  const stuckAbsent =
    status.status === "absent" && absentSince !== null && now - absentSince > ABSENT_GRACE_MS;

  if (stuckAbsent) {
    return (
      <main className="mx-auto flex w-full max-w-md flex-1 flex-col items-center justify-center gap-4 p-8 text-center">
        <h1 className="font-heading text-2xl font-semibold">Setup hasn&apos;t started yet</h1>
        <p className="text-sm text-muted-foreground">
          It usually begins a few seconds after an organization is created. You
          can start it now.
        </p>
        {retryControls}
      </main>
    );
  }

  const unreachable = unreachableSince !== null && now - unreachableSince > UNREACHABLE_NOTICE_MS;
  const step = Math.min(status.step ?? 0, TOTAL_STEPS);

  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col items-center justify-center gap-4 p-8 text-center">
      <h1 className="font-heading text-2xl font-semibold">
        {firstName ? `Welcome aboard, ${firstName}.` : "Welcome aboard."}
      </h1>
      <p className="text-sm text-muted-foreground">
        {status.status === "ready" ? "All set — opening your workspace…" : "Setting up your private database…"}
      </p>
      <div
        className="h-1 w-48 overflow-hidden rounded-full bg-muted"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={TOTAL_STEPS}
        aria-valuenow={status.status === "ready" ? TOTAL_STEPS : step}
      >
        <div
          className="h-full rounded-full bg-primary transition-all duration-500"
          style={{ width: `${((status.status === "ready" ? TOTAL_STEPS : step) / TOTAL_STEPS) * 100}%` }}
        />
      </div>
      {status.message && status.status !== "ready" && (
        <p className="text-xs text-muted-foreground">{status.message}</p>
      )}
      {unreachable && (
        <p className="text-xs text-muted-foreground">
          Having trouble reaching the server — still trying…
        </p>
      )}
    </main>
  );
}
