"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useClerk, useOrganizationList, useUser } from "@clerk/nextjs";

import { Button } from "@/components/ui/button";

// The missing step between "signed in" and "has an active organization":
// `orgId` is null both for a brand-new user and for someone who already
// belongs to an org (invited by a teammate) but never activated it this
// session. Every other gate (`lib/auth/require-organization.ts`) redirects
// here instead of guessing. Zero memberships and one both resolve on this same
// page — zero as an empty state with a way to create one, one by activating
// silently — so "where do I go" only ever has one answer: here.
export default function SelectOrganizationPage() {
  const router = useRouter();
  const clerk = useClerk();
  const { isLoaded: userLoaded, isSignedIn } = useUser();
  const { isLoaded, setActive, userMemberships } = useOrganizationList({
    userMemberships: true,
  });
  const [activating, setActivating] = useState<string | null>(null);

  const memberships = userMemberships.data;

  useEffect(() => {
    if (!userLoaded) return;
    if (!isSignedIn) {
      router.replace("/sign-in");
      return;
    }
    if (!isLoaded || !memberships || !setActive) return;
    if (memberships.length !== 1) return;

    setActive({ organization: memberships[0].organization.id }).then(() => {
      router.replace("/");
    });
  }, [userLoaded, isSignedIn, isLoaded, memberships, setActive, router]);

  async function activate(organizationId: string) {
    if (!setActive) return;
    setActivating(organizationId);
    await setActive({ organization: organizationId });
    router.replace("/");
  }

  // Exactly one resolves itself above — this only ever renders while that's
  // still loading, or with zero (empty state) or two-or-more (picker) to show.
  if (!userLoaded || !isLoaded || !memberships || memberships.length === 1) {
    return (
      <main className="mx-auto flex min-h-screen max-w-md flex-col items-center justify-center gap-4 p-8 text-center">
        <p className="text-sm text-muted-foreground">One moment…</p>
      </main>
    );
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-6 p-8">
      <header className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold">Your organizations</h1>
        <p className="text-sm text-muted-foreground">
          {memberships.length === 0
            ? "You don't belong to one yet."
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
