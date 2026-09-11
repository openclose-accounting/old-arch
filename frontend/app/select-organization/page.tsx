"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useClerk, useOrganizationList, useUser } from "@clerk/nextjs";

import { Button } from "@/components/ui/button";
import { safeNext } from "@/lib/auth/next-path";

// The missing step between "signed in" and "has an active organization":
// `orgId` is null both for a brand-new user and for someone who already
// belongs to an org (invited by a teammate) but never activated it this
// session. Every other gate (`lib/auth/require-organization.ts`) redirects
// here instead of guessing. Zero memberships and one both resolve on this same
// page — zero as an empty state with a way to create one, one by activating
// silently — so "where do I go" only ever has one answer: here.
export default function SelectOrganizationPage() {
  // `useSearchParams` in a client page needs a Suspense boundary to build.
  return (
    <Suspense fallback={<OneMoment />}>
      <SelectOrganization />
    </Suspense>
  );
}

function OneMoment() {
  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col items-center justify-center gap-4 p-8 text-center">
      <p className="text-sm text-muted-foreground">One moment…</p>
    </main>
  );
}

function SelectOrganization() {
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const clerk = useClerk();
  const { isLoaded: userLoaded, isSignedIn } = useUser();
  // `infinite`: memberships come a page (10) at a time; this keeps earlier
  // pages when "Show more" fetches the next one.
  const { isLoaded, setActive, userMemberships } = useOrganizationList({
    userMemberships: { infinite: true },
  });
  const [activating, setActivating] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Once per visit. `userMemberships.data` is a new array whenever Clerk
  // revalidates it — which activating an org itself triggers — so without this
  // the effect below called `setActive` again on every revalidation.
  const autoActivated = useRef(false);

  const memberships = userMemberships.data;

  async function activate(organizationId: string) {
    if (!setActive) return;
    setActivating(organizationId);
    setError(null);
    try {
      await setActive({ organization: organizationId });
      router.replace(next);
    } catch {
      setActivating(null);
      setError("Couldn't open that organization. Try again.");
    }
  }

  useEffect(() => {
    if (!userLoaded) return;
    if (!isSignedIn) {
      router.replace("/sign-in");
      return;
    }
    if (!isLoaded || !memberships || !setActive) return;
    if (memberships.length !== 1 || autoActivated.current) return;

    autoActivated.current = true;
    void activate(memberships[0].organization.id);
    // `activate` closes over the values listed; re-creating it every render is
    // why it isn't a dependency.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userLoaded, isSignedIn, isLoaded, memberships, setActive]);

  // Exactly one resolves itself above — this only ever renders while that's
  // still loading, or with zero (empty state) or two-or-more (picker) to show.
  // A failed auto-activation falls through to the picker so there is a button
  // to press.
  const autoPending = memberships?.length === 1 && !error;
  if (!userLoaded || !isLoaded || !memberships || autoPending) return <OneMoment />;

  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center gap-6 p-8">
      <header className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold">Your organizations</h1>
        <p className="text-sm text-muted-foreground">
          {memberships.length === 0
            ? "You don't belong to one yet."
            : memberships.length === 1
              ? "Open your organization."
              : "You belong to more than one. Pick which to open."}
        </p>
      </header>

      {memberships.length > 0 && (
        <ul className="flex flex-col gap-2">
          {memberships.map((m) => (
            <li key={m.organization.id}>
              <Button
                variant="outline"
                onClick={() => activate(m.organization.id)}
                disabled={activating !== null}
                className="h-auto w-full justify-between px-4 py-3 text-left"
              >
                <span>{m.organization.name}</span>
                {activating === m.organization.id && (
                  <span className="text-xs text-muted-foreground">Opening…</span>
                )}
              </Button>
            </li>
          ))}
        </ul>
      )}

      {userMemberships.hasNextPage && (
        <Button
          variant="ghost"
          onClick={() => userMemberships.fetchNext()}
          disabled={userMemberships.isFetching}
        >
          Show more
        </Button>
      )}

      {error && <p className="text-sm text-destructive">{error}</p>}

      <Button
        size="lg"
        variant={memberships.length > 0 ? "outline" : undefined}
        onClick={() => clerk.openCreateOrganization({ afterCreateOrganizationUrl: "/organizations" })}
      >
        Create organization
      </Button>
    </main>
  );
}
