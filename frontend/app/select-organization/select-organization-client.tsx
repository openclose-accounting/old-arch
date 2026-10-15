"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useClerk, useOrganizationList, useUser } from "@clerk/nextjs";

import { Button } from "@/components/ui/button";
import { safeNext } from "@/lib/auth/next-path";

export default function SelectOrganization() {
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const clerk = useClerk();
  const { isLoaded: userLoaded, isSignedIn } = useUser();
  const { isLoaded, setActive, userMemberships, userInvitations } = useOrganizationList({
    userMemberships: { infinite: true },
    userInvitations: { infinite: true },
  });
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const autoActivated = useRef(false);

  const memberships = userMemberships.data;
  const invitations = userInvitations.data ?? [];

  async function activate(organizationId: string) {
    if (!setActive) return;
    setBusy(organizationId);
    setError(null);
    try {
      await setActive({ organization: organizationId });
      router.replace(next);
    } catch {
      setBusy(null);
      setError("Couldn't open that organization. Try again.");
    }
  }

  async function acceptInvitation(invitationId: string, organizationId: string) {
    const invitation = invitations.find((item) => item.id === invitationId);
    if (!invitation) return;
    setBusy(invitationId);
    setError(null);
    try {
      await invitation.accept();
      autoActivated.current = true;
      await activate(organizationId);
    } catch {
      setBusy(null);
      setError("Couldn't join that organization. Try again.");
    }
  }

  useEffect(() => {
    if (!userLoaded || !isSignedIn || !isLoaded || !memberships || !setActive) return;
    if (memberships.length !== 1 || autoActivated.current) return;
    autoActivated.current = true;
    void activate(memberships[0].organization.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userLoaded, isSignedIn, isLoaded, memberships, setActive]);

  const autoPending = memberships?.length === 1 && !error;
  if (!userLoaded || !isLoaded || !memberships || autoPending) {
    return (
      <main className="mx-auto flex w-full max-w-md flex-1 flex-col items-center justify-center gap-4 p-8 text-center">
        <p className="text-sm text-muted-foreground">One moment…</p>
      </main>
    );
  }

  const nothingYet = memberships.length === 0 && invitations.length === 0;
  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center gap-6 p-8">
      <header className="flex flex-col gap-1">
        <h1 className="font-heading text-2xl font-semibold">Your organizations</h1>
        <p className="text-sm text-muted-foreground">
          {nothingYet
            ? "You don't belong to one yet."
            : memberships.length === 0
              ? "You've been invited. Accept to get in."
              : memberships.length === 1
                ? "Open your organization."
                : "You belong to more than one. Pick which to open."}
        </p>
      </header>

      {invitations.length > 0 && (
        <section className="flex flex-col gap-2">
          <h2 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Invitations</h2>
          <ul className="flex flex-col gap-2">
            {invitations.map((invite) => (
              <li key={invite.id} className="flex items-center justify-between gap-3 rounded-lg border border-border px-4 py-3">
                <div className="flex min-w-0 flex-col">
                  <span className="truncate text-sm">{invite.publicOrganizationData.name}</span>
                  <span className="text-xs text-muted-foreground">Invited as {invite.role === "org:admin" ? "Admin" : "Member"}</span>
                </div>
                <Button size="sm" disabled={busy !== null} onClick={() => acceptInvitation(invite.id, invite.publicOrganizationData.id)}>
                  {busy === invite.id ? "Joining…" : "Join"}
                </Button>
              </li>
            ))}
          </ul>
          {userInvitations.hasNextPage && (
            <Button variant="ghost" size="sm" className="self-start" onClick={() => userInvitations.fetchNext()} disabled={userInvitations.isFetching}>Show more</Button>
          )}
        </section>
      )}

      {memberships.length > 0 && (
        <ul className="flex flex-col gap-2">
          {memberships.map((membership) => (
            <li key={membership.organization.id}>
              <Button variant="outline" onClick={() => activate(membership.organization.id)} disabled={busy !== null} className="h-auto w-full justify-between px-4 py-3 text-left">
                <span>{membership.organization.name}</span>
                {busy === membership.organization.id && <span className="text-xs text-muted-foreground">Opening…</span>}
              </Button>
            </li>
          ))}
        </ul>
      )}

      {userMemberships.hasNextPage && (
        <Button variant="ghost" onClick={() => userMemberships.fetchNext()} disabled={userMemberships.isFetching}>Show more</Button>
      )}
      {error && <p className="text-sm text-destructive">{error}</p>}
      <Button size="lg" variant={memberships.length > 0 || invitations.length > 0 ? "outline" : undefined} onClick={() => clerk.openCreateOrganization({ afterCreateOrganizationUrl: "/organizations" })}>Create organization</Button>
    </main>
  );
}
