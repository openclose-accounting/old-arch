"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Menu } from "@base-ui/react/menu";
import { useClerk, useOrganization, useOrganizationList } from "@clerk/nextjs";
import { Check, ChevronLeft, ChevronRight, Plus, Settings } from "lucide-react";

import { cn } from "@/lib/utils";

// The only control in the header, and everything Clerk's two widgets used to
// be: `<OrganizationSwitcher>` and `<UserButton>` are both gone.
//
// Why one menu and not two: they answered the same question — "where am I and
// what can I change about it" — in two different visual languages, neither of
// which was this app's. A gear is also the honest icon for what is behind it.
// An avatar promises an account menu; this is mostly a workspace menu, with the
// organization you are in as its first line.
//
// Switching organizations happens IN the popup rather than on a page, and the
// list swaps in place instead of opening a submenu — the same shape
// `case-menu.tsx` uses for rename. One popup, one thing at a time, no second
// floating layer to lose track of on a laptop trackpad.
//
// Sign-in is still Clerk's (`/sign-in`, `/sign-up`). Authentication is the one
// surface where rolling our own buys nothing and costs a great deal.

const itemClass =
  "flex w-full cursor-default items-center gap-2 rounded-md px-2 py-1.5 text-sm outline-none " +
  "data-[highlighted]:bg-muted";

export function AppMenu() {
  const router = useRouter();
  const clerk = useClerk();
  const { organization } = useOrganization();
  // `infinite`: memberships arrive a page (10) at a time, and this keeps the
  // earlier pages when "Show more" fetches the next — same as
  // `select-organization/page.tsx`.
  const { isLoaded, setActive, userMemberships } = useOrganizationList({
    userMemberships: { infinite: true },
  });

  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<"root" | "organizations">("root");
  const [switching, setSwitching] = useState<string | null>(null);

  const memberships = userMemberships?.data ?? [];

  function onOpenChange(next: boolean) {
    setOpen(next);
    // Reset on close, not on open: the popup animates out, and clearing while
    // it is still visible makes the list flip back to the root menu mid-fade.
    if (!next) {
      setMode("root");
      setSwitching(null);
    }
  }

  async function activate(organizationId: string) {
    if (!setActive || organizationId === organization?.id) {
      setOpen(false);
      return;
    }
    setSwitching(organizationId);
    try {
      await setActive({ organization: organizationId });
      setOpen(false);
      // Cases are organization-scoped, so staying on the current URL after a
      // switch would show one organization's page under another's session.
      router.push("/");
      router.refresh();
    } finally {
      setSwitching(null);
    }
  }

  return (
    <Menu.Root open={open} onOpenChange={onOpenChange}>
      <Menu.Trigger
        aria-label="Settings and organization"
        className="flex size-8 items-center justify-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 aria-expanded:bg-muted aria-expanded:text-foreground"
      >
        <Settings className="size-4" />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner side="bottom" align="end" sideOffset={6} className="z-50 outline-none">
          <Menu.Popup className="w-64 rounded-lg border border-border bg-popover p-1 text-popover-foreground shadow-md outline-none">
            {mode === "root" ? (
              <>
                {/* 1 — where you are. The chevron is the promise that there is
                    something behind it; without one this reads as a disabled
                    label. */}
                <Menu.Item
                  closeOnClick={false}
                  onClick={(e) => {
                    e.preventDefault();
                    setMode("organizations");
                  }}
                  className={cn(itemClass, "justify-between")}
                >
                  <span className="flex min-w-0 flex-col text-left">
                    <span className="text-[11px] tracking-wide text-muted-foreground uppercase">
                      Organization
                    </span>
                    <span className="truncate">
                      {organization?.name ?? (isLoaded ? "None selected" : "…")}
                    </span>
                  </span>
                  <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
                </Menu.Item>

                <div className="my-1 h-px bg-border" />

                {/* 2 */}
                <Menu.Item render={<Link href="/settings/profile" />} className={itemClass}>
                  Settings
                </Menu.Item>

                <Menu.Item render={<Link href="/legal/terms" />} className={itemClass}>
                  Terms & privacy
                </Menu.Item>

                {/* 4 */}
                <Menu.Item
                  onClick={() => clerk.signOut({ redirectUrl: "/" })}
                  className={itemClass}
                >
                  Sign out
                </Menu.Item>
              </>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => setMode("root")}
                  className="flex w-full items-center gap-1.5 rounded-md px-2 py-1.5 text-xs text-muted-foreground outline-none hover:bg-muted hover:text-foreground"
                >
                  <ChevronLeft className="size-3.5" />
                  Back
                </button>

                <div className="my-1 h-px bg-border" />

                {memberships.length === 0 && (
                  <p className="px-2 py-1.5 text-xs text-muted-foreground">
                    {isLoaded ? "You don't belong to an organization yet." : "Loading…"}
                  </p>
                )}

                {memberships.map((m) => {
                  const current = m.organization.id === organization?.id;
                  return (
                    <Menu.Item
                      key={m.organization.id}
                      closeOnClick={false}
                      disabled={switching !== null}
                      onClick={(e) => {
                        e.preventDefault();
                        void activate(m.organization.id);
                      }}
                      className={cn(itemClass, "justify-between data-[disabled]:opacity-50")}
                    >
                      <span className="truncate">{m.organization.name}</span>
                      {switching === m.organization.id ? (
                        <span className="shrink-0 text-xs text-muted-foreground">Opening…</span>
                      ) : (
                        current && <Check className="size-4 shrink-0 text-muted-foreground" />
                      )}
                    </Menu.Item>
                  );
                })}

                {userMemberships?.hasNextPage && (
                  <button
                    type="button"
                    onClick={() => userMemberships.fetchNext()}
                    disabled={userMemberships.isFetching}
                    className="w-full rounded-md px-2 py-1.5 text-left text-xs text-muted-foreground outline-none hover:bg-muted hover:text-foreground disabled:opacity-50"
                  >
                    Show more
                  </button>
                )}

                <div className="my-1 h-px bg-border" />

                {/* Clerk's own popup collects name and logo and nothing else,
                    which is all this app needs. `afterCreateOrganizationUrl`
                    matters: creating an organization provisions nothing by
                    itself — `/organizations` is where the new one waits out
                    its database being built. */}
                <Menu.Item
                  onClick={() =>
                    clerk.openCreateOrganization({ afterCreateOrganizationUrl: "/organizations" })
                  }
                  className={itemClass}
                >
                  <Plus className="size-4 text-muted-foreground" />
                  Create organization
                </Menu.Item>
              </>
            )}
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}
