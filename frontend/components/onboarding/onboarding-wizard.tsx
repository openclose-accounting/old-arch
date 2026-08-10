"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { OnboardingStatus } from "@/lib/types";
import {
  getOnboardingStatus,
  saveProfile,
  startOnboarding,
} from "@/app/onboarding/actions";

// Two questions, then a welcome. Grouped by WHO the answer is about — step 1 is
// the human, step 2 is the organization — so each screen has one subject.
//
// Everything on step 2 is required because `organization_metadata` says so:
// `entity_type` and `country` are `not null` with no default (table2.md B2), and
// the row cannot be written without them. `client_notes` is `text[] not null`,
// which an empty array satisfies — hence the only optional field here.
type Step = "you" | "organization" | "welcome";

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

// The welcome screen holds for at least this long even if provisioning somehow
// finishes sooner — a screen that flashes past reads as a glitch, not a welcome.
const MIN_WELCOME_MS = 2000;
const POLL_MS = 2000;

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-sm font-medium">{label}</span>
      {children}
      {hint && <span className="text-xs text-muted-foreground">{hint}</span>}
    </label>
  );
}

const inputClass =
  "h-9 rounded-lg border border-border bg-background px-3 text-sm outline-none " +
  "focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50";

export function OnboardingWizard({
  initialFirstName,
  initialLastName,
}: {
  initialFirstName: string;
  initialLastName: string;
}) {
  const router = useRouter();
  const [step, setStep] = useState<Step>("you");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [firstName, setFirstName] = useState(initialFirstName);
  const [lastName, setLastName] = useState(initialLastName);
  const [organizationName, setOrganizationName] = useState("");
  const [entityType, setEntityType] = useState("");
  const [country, setCountry] = useState("");
  const [clientNotes, setClientNotes] = useState("");

  const [clerkOrgId, setClerkOrgId] = useState<string | null>(null);
  const [status, setStatus] = useState<OnboardingStatus | null>(null);
  const welcomeShownAt = useRef<number | null>(null);

  // Poll until the organization is routable, then leave. Provisioning is a Neon
  // project creation plus 2 migrations — tens of seconds — and until
  // `organization_databases.status` flips to 'ready' the dashboard has nothing
  // it can legally query (routing.py refuses).
  useEffect(() => {
    if (step !== "welcome" || !clerkOrgId) return;
    let cancelled = false;

    const tick = async () => {
      const next = await getOnboardingStatus(clerkOrgId);
      if (cancelled) return;
      setStatus(next);

      if (next.status === "ready") {
        const elapsed = Date.now() - (welcomeShownAt.current ?? Date.now());
        const wait = Math.max(0, MIN_WELCOME_MS - elapsed);
        setTimeout(() => {
          if (cancelled) return;
          // refresh() so the root route re-runs its server-side org check with
          // the organization now ready, instead of bouncing straight back here.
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
  }, [step, clerkOrgId, router]);

  async function submitYou(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const res = await saveProfile(firstName, lastName);
    setBusy(false);
    if (!res.ok) return setError(res.error);
    setStep("organization");
  }

  async function submitOrganization(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const res = await startOnboarding({
      organizationName,
      entityType,
      country,
      clientNotes: clientNotes.split("\n"),
    });
    setBusy(false);
    if (!res.ok) return setError(res.error);
    setClerkOrgId(res.data.clerkOrganizationId);
    welcomeShownAt.current = Date.now();
    setStep("welcome");
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-8 p-8">
      <StepDots step={step} />

      {step === "you" && (
        <form onSubmit={submitYou} className="flex flex-col gap-5">
          <header className="flex flex-col gap-1">
            <h1 className="text-2xl font-semibold">First, your name</h1>
            <p className="text-sm text-muted-foreground">
              This is how your work is attributed across cases.
            </p>
          </header>
          <Field label="First name">
            <input
              className={inputClass}
              value={firstName}
              onChange={(e) => setFirstName(e.target.value)}
              autoFocus
              required
            />
          </Field>
          <Field label="Last name">
            <input
              className={inputClass}
              value={lastName}
              onChange={(e) => setLastName(e.target.value)}
              required
            />
          </Field>
          <ErrorNote error={error} />
          <Button type="submit" size="lg" disabled={busy}>
            {busy ? "Saving…" : "Continue"}
          </Button>
        </form>
      )}

      {step === "organization" && (
        <form onSubmit={submitOrganization} className="flex flex-col gap-5">
          <header className="flex flex-col gap-1">
            <h1 className="text-2xl font-semibold">Now your organization</h1>
            <p className="text-sm text-muted-foreground">
              We&apos;ll set up a private database for it. Nobody outside your
              organization can reach it.
            </p>
          </header>
          <Field label="Organization name">
            <input
              className={inputClass}
              value={organizationName}
              onChange={(e) => setOrganizationName(e.target.value)}
              placeholder="Wong &amp; Partners"
              autoFocus
              required
            />
          </Field>
          <Field label="Entity type">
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
          </Field>
          <Field label="Country">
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
          </Field>
          <Field label="Notes (optional)" hint="One per line. Anything the audit should know up front.">
            <textarea
              className={cn(inputClass, "h-20 resize-none py-2")}
              value={clientNotes}
              onChange={(e) => setClientNotes(e.target.value)}
            />
          </Field>
          <ErrorNote error={error} />
          <div className="flex gap-2">
            <Button
              type="button"
              variant="outline"
              size="lg"
              onClick={() => setStep("you")}
              disabled={busy}
            >
              Back
            </Button>
            <Button type="submit" size="lg" className="flex-1" disabled={busy}>
              {busy ? "Setting up…" : "Create organization"}
            </Button>
          </div>
        </form>
      )}

      {step === "welcome" && (
        <Welcome
          firstName={firstName}
          status={status}
          onRetry={() => {
            setStep("organization");
            setStatus(null);
          }}
        />
      )}
    </main>
  );
}

function Welcome({
  firstName,
  status,
  onRetry,
}: {
  firstName: string;
  status: OnboardingStatus | null;
  onRetry: () => void;
}) {
  if (status?.status === "failed") {
    return (
      <div className="flex flex-col gap-4 text-center">
        <h1 className="text-2xl font-semibold">Setup didn&apos;t finish</h1>
        <p className="text-sm text-muted-foreground">
          {status.detail ?? "Provisioning failed."} Your organization was not left
          half-built — nothing will be served until setup completes.
        </p>
        <Button size="lg" onClick={onRetry}>
          Try again
        </Button>
      </div>
    );
  }

  return (
    <div className="flex flex-col items-center gap-4 text-center">
      <h1 className="text-2xl font-semibold">Welcome aboard, {firstName}.</h1>
      <p className="text-sm text-muted-foreground">
        {status?.status === "ready"
          ? "Your workspace is ready."
          : "Setting up your private database…"}
      </p>
      <div className="h-1 w-48 overflow-hidden rounded-full bg-muted">
        <div
          className="h-full rounded-full bg-primary transition-all duration-500"
          // 5 provisioning steps, reported by create_organization()'s on_progress.
          style={{ width: `${status?.status === "ready" ? 100 : ((status?.step ?? 0) / 5) * 100}%` }}
        />
      </div>
      {status?.message && (
        <p className="text-xs text-muted-foreground">{status.message}</p>
      )}
    </div>
  );
}

function ErrorNote({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <p className="rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive">
      {error}
    </p>
  );
}

function StepDots({ step }: { step: Step }) {
  const steps: Step[] = ["you", "organization", "welcome"];
  const current = steps.indexOf(step);
  return (
    <div className="flex justify-center gap-1.5">
      {steps.map((s, i) => (
        <span
          key={s}
          className={cn(
            "h-1 w-8 rounded-full transition-colors",
            i <= current ? "bg-primary" : "bg-muted",
          )}
        />
      ))}
    </div>
  );
}
