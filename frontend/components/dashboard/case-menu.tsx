"use client";

import { useState, useTransition } from "react";
import { Menu } from "@base-ui/react/menu";

import { deleteCase, renameCase } from "@/app/case/[id]/actions";
import { cn } from "@/lib/utils";

// The "…" trigger on each case card and on the case's own header. A sibling
// of whatever `<Link>` wraps it (see `case-card.tsx`), not a descendant — a
// `<button>` inside an `<a>` is invalid HTML, and Base UI's own menu button
// would collide with the card's navigation on every click otherwise.
//
// Delete is two clicks, not one: the first arms it (`closeOnClick={false}`,
// so the menu stays open and the item itself becomes the confirmation), the
// second actually deletes. A single-click "Delete" inside a "…" menu is the
// shape of a misclick that destroys a case with no undo. Rename needs actual
// text, so it swaps the popup's content for an inline field instead — still
// one popup, never a second modal on top of it.
//
// Both are admin-only. `isAdmin` decides what the button LOOKS like — this
// component never assumes it; `deps.require_admin` on the backend is what a
// non-admin actually can't get past, this is just where they find out early.

const inputClass =
  "h-7 w-full rounded-md border border-border bg-background px-2 text-sm outline-none " +
  "focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/50";

export function CaseMenu({
  caseId,
  currentName,
  isAdmin,
  variant = "icon",
}: {
  caseId: string;
  currentName: string;
  isAdmin: boolean;
  /** "icon" is the "…" button on a case card or the header — unchanged, and
   *  every existing call site gets it by default. "row" is the same menu
   *  (same state, same actions) behind a full-width "Case Settings" row, for
   *  places this sits inside a narrow list rather than a toolbar — the
   *  workspace nav sheet's bottom item. */
  variant?: "icon" | "row";
}) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<"menu" | "rename">("menu");
  const [name, setName] = useState(currentName);
  const [armed, setArmed] = useState(false);
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  function onOpenChange(next: boolean) {
    setOpen(next);
    if (next) return;
    setMode("menu");
    setName(currentName);
    setArmed(false);
    setError(null);
  }

  function onRenameClick(e: React.MouseEvent) {
    e.preventDefault(); // closeOnClick is already false; belt and braces.
    setError(null);
    setMode("rename");
  }

  function submitRename() {
    const trimmed = name.trim();
    if (!trimmed || trimmed === currentName) return setOpen(false);
    startTransition(async () => {
      const res = await renameCase(caseId, trimmed);
      if (!res.ok) return setError(res.error);
      setOpen(false);
    });
  }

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

  return (
    <Menu.Root open={open} onOpenChange={onOpenChange}>
      <Menu.Trigger
        aria-label="Case options"
        className={
          variant === "row"
            ? "flex w-full items-center justify-between rounded-md px-2 py-1.5 text-sm text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:bg-muted"
            : "flex size-7 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:bg-muted"
        }
      >
        {variant === "row" ? (
          <>
            Case Settings
            <DotsIcon />
          </>
        ) : (
          <DotsIcon />
        )}
      </Menu.Trigger>
      <Menu.Portal>
        {/* `z-50` is not decoration. This popup is PORTALLED to the end of
            <body>, so it shares a stacking context with the page — and a
            portalled element with `z-index: auto` still paints BELOW any
            positioned element that has a real z-index, whatever the DOM
            order. The file grid's frozen header and gutter are
            `sticky z-10` (`file-demo-grid.tsx`), so cells were painting over
            this menu. 50 puts it level with the overlay sheets
            (`detail-sheet.tsx`), and being portalled later in the document
            settles ties in its favour. */}
        <Menu.Positioner
          side={variant === "row" ? "right" : "bottom"}
          align="end"
          sideOffset={4}
          className="z-50 outline-none"
        >
          <Menu.Popup className="w-56 rounded-lg border border-border bg-popover p-1 text-popover-foreground shadow-md outline-none">
            {mode === "rename" ? (
              <div className="flex flex-col gap-1.5 p-1.5">
                <span className="px-0.5 text-xs font-medium">Rename case</span>
                <input
                  autoFocus
                  className={inputClass}
                  value={name}
                  disabled={pending}
                  onChange={(e) => setName(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") submitRename();
                    if (e.key === "Escape") {
                      setMode("menu");
                      setError(null);
                    }
                  }}
                />
                {error && <p className="px-0.5 text-xs text-destructive">{error}</p>}
                <div className="flex justify-end gap-1.5 pt-0.5">
                  <button
                    type="button"
                    disabled={pending}
                    onClick={() => {
                      setMode("menu");
                      setError(null);
                    }}
                    className="rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-muted"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={pending || !name.trim()}
                    onClick={submitRename}
                    className="rounded-md bg-primary px-2 py-1 text-xs text-primary-foreground hover:bg-primary/80 disabled:opacity-50"
                  >
                    {pending ? "Saving…" : "Save"}
                  </button>
                </div>
              </div>
            ) : (
              <>
                <Menu.Item
                  closeOnClick={false}
                  disabled={!isAdmin}
                  onClick={onRenameClick}
                  title={!isAdmin ? "Only organization admins can rename a case." : undefined}
                  className="flex cursor-default items-center rounded-md px-2 py-1.5 text-sm outline-none data-[disabled]:cursor-not-allowed data-[disabled]:opacity-50 data-[highlighted]:bg-muted"
                >
                  Rename case
                </Menu.Item>

                <div className="mt-1 flex flex-col gap-1 rounded-md border border-destructive/30 bg-destructive/5 p-1">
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
              </>
            )}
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
