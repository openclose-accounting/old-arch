"use client";

import { useRef, useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import { AlertDialog } from "@base-ui/react/alert-dialog";

import { deleteOrganization } from "@/app/settings/actions";
import { inputClass } from "@/components/settings/controls";
import { DangerZoneItem } from "@/components/settings/danger-zone";
import { Button } from "@/components/ui/button";

// The one genuinely unrecoverable control in this app.
//
// Confirmation is "type the organization's name", not "are you sure": the
// second is a reflex, the first requires reading which organization is about to
// go. The typed value is checked on the SERVER against Clerk's current name —
// what happens here is only so the mistake is caught before the round trip.
//
// The copy says the records outlive the workspace because they do:
// `webhooks.py` acknowledges `organization.deleted` and deliberately does
// nothing with it, so the tenant database is still there afterwards and has to
// be removed by hand.

export function DeleteOrganization({ organizationName }: { organizationName: string }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [confirmation, setConfirmation] = useState("");
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);
  // Base UI's dialog owns initial focus (it deliberately does NOT focus the
  // first tabbable element on touch, to keep the virtual keyboard down), so a
  // plain `autoFocus` on the input is ignored — verified: the field stayed
  // empty until it was clicked. `initialFocus` is the supported way in.
  const confirmRef = useRef<HTMLInputElement>(null);

  const matches = confirmation.trim() === organizationName;

  function onOpenChange(next: boolean) {
    setOpen(next);
    if (next) return;
    setConfirmation("");
    setError(null);
  }

  function submit() {
    setError(null);
    start(async () => {
      const res = await deleteOrganization(confirmation);
      if (!res.ok) return setError(res.error);
      // The session still carries the now-dead organization id, so this cannot
      // go to a page behind `requireReadyOrganization` — it would ask the
      // backend about an organization that no longer exists.
      // `/select-organization` is the one screen that re-reads memberships from
      // scratch and copes with there being none.
      router.replace("/select-organization");
      router.refresh();
    });
  }

  return (
    <>
      <DangerZoneItem
        title="Delete this organization"
        description="Removes the workspace and everyone's access to it. This cannot be undone."
        action={
          <Button variant="destructive" size="sm" onClick={() => onOpenChange(true)}>
            Delete organization
          </Button>
        }
      />

      <AlertDialog.Root open={open} onOpenChange={onOpenChange}>
        <AlertDialog.Portal>
          <AlertDialog.Backdrop className="fixed inset-0 bg-black/40" />
          <AlertDialog.Popup
            initialFocus={confirmRef}
            className="fixed top-1/2 left-1/2 w-96 max-w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 rounded-lg border border-border bg-popover p-4 text-popover-foreground shadow-lg outline-none"
          >
            <AlertDialog.Title className="text-sm font-medium">
              Delete {organizationName}?
            </AlertDialog.Title>
            <AlertDialog.Description className="mt-1 text-sm text-muted-foreground">
              Every member loses access immediately and the workspace cannot be reopened. Case
              records are retained for audit purposes and are not reachable from this app
              afterwards.
            </AlertDialog.Description>

            <label className="mt-4 flex flex-col gap-1.5">
              <span className="text-xs text-muted-foreground">
                Type <span className="font-medium text-foreground">{organizationName}</span> to
                confirm
              </span>
              <input
                ref={confirmRef}
                className={inputClass}
                value={confirmation}
                disabled={pending}
                onChange={(e) => setConfirmation(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && matches) submit();
                }}
              />
            </label>

            {error && (
              <p className="mt-2 text-xs text-destructive" role="alert">
                {error}
              </p>
            )}

            <div className="mt-4 flex justify-end gap-2">
              <AlertDialog.Close
                disabled={pending}
                className="rounded-md border border-border px-3 py-1.5 text-xs transition-colors hover:border-ring disabled:opacity-60"
              >
                Cancel
              </AlertDialog.Close>
              <button
                type="button"
                onClick={submit}
                disabled={pending || !matches}
                className="rounded-md bg-destructive px-3 py-1.5 text-xs text-destructive-foreground transition-colors hover:bg-destructive/90 disabled:opacity-60"
              >
                {pending ? "Deleting…" : "Delete organization"}
              </button>
            </div>
          </AlertDialog.Popup>
        </AlertDialog.Portal>
      </AlertDialog.Root>
    </>
  );
}
