"use client";

import { useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import { AlertDialog } from "@base-ui/react/alert-dialog";
import { Menu } from "@base-ui/react/menu";

import {
  changeRole,
  inviteMember,
  removeMember,
  revokeInvitation,
  transferOwnership,
} from "@/app/settings/actions";
import { inputClass } from "@/components/settings/controls";
import { Section } from "@/components/settings/section";
import { Button } from "@/components/ui/button";
import {
  memberName,
  ROLE_LABEL,
  type OrgInvitation,
  type OrgMember,
  type OrgRole,
} from "@/lib/auth/org-roles";
import { cn } from "@/lib/utils";

// Organization > Members: who is in, who has been asked, and the four things an
// admin can do about it.
//
// Everything here is Clerk's — membership has no row in either database, so
// this reads the live list rather than the tenant `users` projection, which
// only contains people who have actually signed in at least once. Sending the
// invitation email is Clerk's too; this app never sees the link.
//
// Two operations get a modal rather than a menu click, because neither has an
// undo and both are easy to fire at the wrong row: removing someone, and
// transferring ownership (which takes away your own admin role). Cancelling an
// invitation does not — nobody has joined yet, and re-inviting costs one email.

type ConfirmKind = "remove" | "transfer";
type Confirm = { kind: ConfirmKind; member: OrgMember } | null;

export function MembersPanel({
  members,
  invitations,
  currentUserId,
}: {
  members: OrgMember[];
  invitations: OrgInvitation[];
  currentUserId: string;
}) {
  const router = useRouter();
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<Confirm>(null);

  const adminCount = members.filter((m) => m.role === "org:admin").length;

  /** One runner for every action on this screen: clear the last error, run it,
   *  and either show what went wrong or pull the fresh list. */
  function run(action: () => Promise<{ ok: true } | { ok: false; error: string }>, done?: () => void) {
    setError(null);
    start(async () => {
      const res = await action();
      if (!res.ok) {
        setError(res.error);
        return;
      }
      done?.();
      router.refresh();
    });
  }

  return (
    <div className="flex flex-col gap-8">
      <InviteForm
        pending={pending}
        onInvite={(email, role, clear) => run(() => inviteMember(email, role), clear)}
      />

      {invitations.length > 0 && (
        <Section
          title="Pending invitations"
          description="Sent, not yet accepted. The link expires after 30 days."
        >
          <ul className="divide-y divide-border rounded-lg border border-border">
            {invitations.map((invite) => (
              <li
                key={invite.invitationId}
                className="flex items-center justify-between gap-3 px-3 py-2.5"
              >
                <div className="flex min-w-0 flex-col">
                  <span className="truncate text-sm">{invite.emailAddress}</span>
                  <span className="text-xs text-muted-foreground">
                    Invited as {ROLE_LABEL[invite.role]} ·{" "}
                    {new Date(invite.createdAt).toLocaleDateString()}
                  </span>
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={pending}
                  onClick={() => run(() => revokeInvitation(invite.invitationId))}
                >
                  Cancel
                </Button>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title="Members" description={`${members.length} in this organization.`}>
        <ul className="divide-y divide-border rounded-lg border border-border">
          {members.map((member) => (
            <MemberRow
              key={member.membershipId}
              member={member}
              isSelf={member.userId === currentUserId}
              isLastAdmin={member.role === "org:admin" && adminCount <= 1}
              pending={pending}
              onChangeRole={(role) => run(() => changeRole(member.userId, role))}
              onConfirm={(kind) => {
                setError(null);
                setConfirm({ kind, member });
              }}
            />
          ))}
        </ul>
      </Section>

      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      <ConfirmDialog
        confirm={confirm}
        pending={pending}
        onOpenChange={(open) => {
          if (!open) setConfirm(null);
        }}
        onConfirm={() => {
          if (!confirm) return;
          const { kind, member } = confirm;
          run(
            () => (kind === "remove" ? removeMember(member.userId) : transferOwnership(member.userId)),
            () => setConfirm(null),
          );
        }}
      />
    </div>
  );
}

// --- invite -----------------------------------------------------------------

function InviteForm({
  pending,
  onInvite,
}: {
  pending: boolean;
  onInvite: (email: string, role: OrgRole, clear: () => void) => void;
}) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<OrgRole>("org:member");

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (!email.trim()) return;
        onInvite(email, role, () => setEmail(""));
      }}
    >
      <Section
        title="Invite a teammate"
        description="They get an email with a link that brings them straight into this organization."
      >
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            type="email"
            className={inputClass}
            placeholder="name@firm.com"
            value={email}
            disabled={pending}
            onChange={(e) => setEmail(e.target.value)}
            aria-label="Email address"
          />
          <RoleSelect value={role} disabled={pending} onChange={setRole} className="sm:w-36" />
          <Button type="submit" size="lg" disabled={pending || !email.trim()}>
            {pending ? "Sending…" : "Send invite"}
          </Button>
        </div>
      </Section>
    </form>
  );
}

/** A native `<select>` on purpose: two options, no search, and it is the one
 *  control that already behaves correctly on a phone. */
function RoleSelect({
  value,
  disabled,
  onChange,
  className,
}: {
  value: OrgRole;
  disabled?: boolean;
  onChange: (role: OrgRole) => void;
  className?: string;
}) {
  return (
    <select
      className={cn(inputClass, "shrink-0", className)}
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value as OrgRole)}
      aria-label="Role"
    >
      <option value="org:member">Member</option>
      <option value="org:admin">Admin</option>
    </select>
  );
}

// --- one member -------------------------------------------------------------

function MemberRow({
  member,
  isSelf,
  isLastAdmin,
  pending,
  onChangeRole,
  onConfirm,
}: {
  member: OrgMember;
  isSelf: boolean;
  /** The only admin left. Demoting or removing them would leave the
   *  organization with nobody who can undo it, so both are closed off here and
   *  refused again in the action. */
  isLastAdmin: boolean;
  pending: boolean;
  onChangeRole: (role: OrgRole) => void;
  onConfirm: (kind: ConfirmKind) => void;
}) {
  const name = memberName(member);
  // Your own row offers only "Transfer ownership": you cannot demote or remove
  // yourself piecemeal, because each is a way to strand the organization.
  const canDemote = !isSelf && member.role === "org:admin" && !isLastAdmin;
  const canPromote = !isSelf && member.role === "org:member";
  const canTransfer = !isSelf;
  const canRemove = !isSelf && !isLastAdmin;
  const hasActions = canDemote || canPromote || canTransfer || canRemove;

  return (
    <li className="flex items-center justify-between gap-3 px-3 py-2.5">
      <div className="flex min-w-0 items-center gap-3">
        <Avatar member={member} />
        <div className="flex min-w-0 flex-col">
          <span className="truncate text-sm">
            {name}
            {isSelf && <span className="text-muted-foreground"> (you)</span>}
          </span>
          <span className="truncate text-xs text-muted-foreground">{member.identifier}</span>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-2">
        <span
          className={cn(
            "rounded-full px-2 py-0.5 text-xs",
            member.role === "org:admin"
              ? "bg-primary/10 text-foreground"
              : "text-muted-foreground",
          )}
        >
          {ROLE_LABEL[member.role]}
        </span>

        {hasActions && (
          <Menu.Root>
            <Menu.Trigger
              aria-label={`Options for ${name}`}
              disabled={pending}
              className="flex size-7 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:bg-muted disabled:opacity-50"
            >
              <DotsIcon />
            </Menu.Trigger>
            <Menu.Portal>
              <Menu.Positioner side="bottom" align="end" sideOffset={4} className="z-50 outline-none">
                <Menu.Popup className="w-60 rounded-lg border border-border bg-popover p-1 text-popover-foreground shadow-md outline-none">
                  {canPromote && (
                    <Item onClick={() => onChangeRole("org:admin")}>Make admin</Item>
                  )}
                  {canDemote && (
                    <Item onClick={() => onChangeRole("org:member")}>Change to member</Item>
                  )}
                  {canTransfer && (
                    <Item onClick={() => onConfirm("transfer")}>Transfer ownership</Item>
                  )}
                  {canRemove && (
                    <Item destructive onClick={() => onConfirm("remove")}>
                      Remove from organization
                    </Item>
                  )}
                </Menu.Popup>
              </Menu.Positioner>
            </Menu.Portal>
          </Menu.Root>
        )}
      </div>
    </li>
  );
}

function Item({
  children,
  destructive,
  onClick,
}: {
  children: React.ReactNode;
  destructive?: boolean;
  onClick: () => void;
}) {
  return (
    <Menu.Item
      onClick={onClick}
      className={cn(
        "flex cursor-default items-center rounded-md px-2 py-1.5 text-sm outline-none",
        destructive
          ? "text-destructive data-[highlighted]:bg-destructive/10"
          : "data-[highlighted]:bg-muted",
      )}
    >
      {children}
    </Menu.Item>
  );
}

function Avatar({ member }: { member: OrgMember }) {
  const initials =
    [member.firstName?.[0], member.lastName?.[0]].filter(Boolean).join("") ||
    member.identifier[0]?.toUpperCase() ||
    "?";

  if (member.imageUrl) {
    // eslint-disable-next-line @next/next/no-img-element -- Clerk's CDN, not a
    // configured `next/image` remote pattern; a 28px avatar is not worth one.
    return (
      <img
        src={member.imageUrl}
        alt=""
        className="size-7 shrink-0 rounded-full object-cover"
      />
    );
  }
  return (
    <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-muted text-xs text-muted-foreground">
      {initials}
    </span>
  );
}

// --- confirmation -----------------------------------------------------------

function ConfirmDialog({
  confirm,
  pending,
  onOpenChange,
  onConfirm,
}: {
  confirm: Confirm;
  pending: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
}) {
  const name = confirm ? memberName(confirm.member) : "";
  const remove = confirm?.kind === "remove";

  return (
    <AlertDialog.Root open={confirm != null} onOpenChange={onOpenChange}>
      <AlertDialog.Portal>
        <AlertDialog.Backdrop className="fixed inset-0 bg-black/40" />
        <AlertDialog.Popup className="fixed top-1/2 left-1/2 w-96 max-w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 rounded-lg border border-border bg-popover p-4 text-popover-foreground shadow-lg outline-none">
          <AlertDialog.Title className="text-sm font-medium">
            {remove ? `Remove ${name}?` : `Make ${name} the owner?`}
          </AlertDialog.Title>
          <AlertDialog.Description className="mt-1 text-sm text-muted-foreground">
            {remove
              ? "They lose access to this organization immediately. Everything they recorded in a case stays, and you can invite them back."
              : `${name} becomes an admin and you become a regular member. You will no longer be able to manage members, settings, or delete cases — only another admin can give that back.`}
          </AlertDialog.Description>
          <div className="mt-4 flex justify-end gap-2">
            <AlertDialog.Close
              disabled={pending}
              className="rounded-md border border-border px-3 py-1.5 text-xs transition-colors hover:border-ring disabled:opacity-60"
            >
              Cancel
            </AlertDialog.Close>
            <button
              type="button"
              onClick={onConfirm}
              disabled={pending}
              className={cn(
                "rounded-md px-3 py-1.5 text-xs transition-colors disabled:opacity-60",
                remove
                  ? "bg-destructive text-destructive-foreground hover:bg-destructive/90"
                  : "bg-primary text-primary-foreground hover:bg-primary/80",
              )}
            >
              {pending ? "Working…" : remove ? "Remove" : "Transfer"}
            </button>
          </div>
        </AlertDialog.Popup>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}

function DotsIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
      <circle cx="8" cy="3" r="1.3" />
      <circle cx="8" cy="8" r="1.3" />
      <circle cx="8" cy="13" r="1.3" />
    </svg>
  );
}
