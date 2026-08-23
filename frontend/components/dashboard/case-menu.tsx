"use client";

import { useState, useTransition } from "react";
import { Menu } from "@base-ui/react/menu";

import { deleteCase } from "@/app/case/[id]/actions";
import { cn } from "@/lib/utils";

// The "…" trigger on each case card. A sibling of the card's stretched `<Link>`
// (see `case-card.tsx`), not a descendant — a `<button>` inside an `<a>` is
// invalid HTML, and Base UI's own menu button would collide with the card's
// navigation on every click otherwise.
//
// Delete is two clicks, not one: the first arms it (`closeOnClick={false}`,
// so the menu stays open and the item itself becomes the confirmation), the
// second actually deletes. A single-click "Delete" inside a "…" menu is the
// shape of a misclick that destroys a case with no undo.

export function CaseMenu({ caseId, isAdmin }: { caseId: string; isAdmin: boolean }) {
  const [armed, setArmed] = useState(false);
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  function onDeleteClick(e: React.MouseEvent) {
    if (!armed) {
      e.preventDefault(); // closeOnClick is already false; belt and braces.
      setArmed(true);
      return;
    }
    startTransition(async () => {
      const res = await deleteCase(caseId);
      // A redirect on success throws internally and never reaches here — only
      // the failure path returns a value to show.
      if (!res.ok) setError(res.error);
    });
  }

  function onOpenChange(open: boolean) {
    if (open) return;
    setArmed(false);
    setError(null);
  }

  return (
    <Menu.Root onOpenChange={onOpenChange}>
      <Menu.Trigger
        aria-label="Case options"
        className="flex size-7 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:bg-muted"
      >
        <DotsIcon />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner
          side="bottom"
          align="end"
          sideOffset={4}
          className="outline-none"
        >
          <Menu.Popup className="w-56 rounded-lg border border-border bg-popover p-1 text-popover-foreground shadow-md outline-none">
            <div className="flex flex-col gap-1 rounded-md border border-destructive/30 bg-destructive/5 p-1">
              <span className="px-2 pt-1 text-[10px] font-medium tracking-wide text-destructive uppercase">
                Danger zone
              </span>
              <Menu.Item
                closeOnClick={false}
                disabled={!isAdmin || pending}
                onClick={onDeleteClick}
                title={!isAdmin ? "Only organization admins can delete a case." : undefined}
                className={cn(
                  "flex cursor-default items-center justify-between rounded-md px-2 py-1.5 text-sm outline-none",
                  "data-[disabled]:cursor-not-allowed data-[disabled]:opacity-50",
                  armed
                    ? "bg-destructive text-destructive-foreground data-[highlighted]:bg-destructive"
                    : "text-destructive data-[highlighted]:bg-destructive/10",
                )}
              >
                {pending ? "Deleting…" : armed ? "Click again to confirm" : "Delete case"}
              </Menu.Item>
              {error && <p className="px-2 pb-1 text-xs text-destructive">{error}</p>}
            </div>
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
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
