"use client";

import { useState, useTransition } from "react";
import { Menu } from "@base-ui/react/menu";

import { renameSession } from "@/app/case/[id]/actions";
import { cn } from "@/lib/utils";

// The "…" trigger on each chat row in the nav sheet. A sibling of the row's
// stretched `<ParamLink>` (see `nav-sheet.tsx`), not a descendant — same reason as
// `CaseMenu`: a `<button>` inside an `<a>` is invalid HTML, and Base UI's own
// menu button would collide with the row's navigation on every click.
//
// No delete here (not asked for, and case-level delete already covers
// removing a whole conversation's case) and no admin gate — renaming your own
// chat is not the kind of edit `CaseMenu`'s admin posture exists for. Rename
// still swaps the popup's content for an inline field rather than opening a
// second modal — same one-popup shape as `CaseMenu`, so the two "…" menus in
// this app behave identically.

const inputClass =
  "h-7 w-full rounded-md border border-border bg-background px-2 text-sm outline-none " +
  "focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/50";

export function SessionMenu({
  caseId,
  sessionId,
  currentTitle,
}: {
  caseId: string;
  sessionId: string;
  currentTitle: string;
}) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<"menu" | "rename">("menu");
  const [name, setName] = useState(currentTitle);
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  function onOpenChange(next: boolean) {
    setOpen(next);
    if (next) return;
    setMode("menu");
    setName(currentTitle);
    setError(null);
  }

  function onRenameClick(e: React.MouseEvent) {
    e.preventDefault(); // closeOnClick is already false; belt and braces.
    setError(null);
    setMode("rename");
  }

  function submitRename() {
    const trimmed = name.trim();
    if (!trimmed || trimmed === currentTitle) return setOpen(false);
    startTransition(async () => {
      const res = await renameSession(caseId, sessionId, trimmed);
      if (!res.ok) return setError(res.error);
      setOpen(false);
    });
  }

  return (
    <Menu.Root open={open} onOpenChange={onOpenChange}>
      <Menu.Trigger
        aria-label="Chat options"
        // `relative`, matching `case-card.tsx`'s wrapper around `CaseMenu`: the
        // row's own `<ParamLink>` is `absolute inset-0` (see `nav-sheet.tsx`), and an
        // absolutely-positioned box always paints above a plain static/inline
        // sibling regardless of DOM order — only another POSITIONED sibling
        // resolves by DOM order, which is what puts this button's clicks above
        // the link instead of the link swallowing them.
        className={cn(
          "relative flex size-5 shrink-0 items-center justify-center rounded text-muted-foreground outline-none",
          "hover:bg-muted hover:text-foreground focus-visible:bg-muted focus-visible:opacity-100",
          // Visible once open, same as while hovered/focused — a menu whose own
          // trigger fades out from under it while it's still open reads as a bug.
          open ? "opacity-100 bg-muted" : "opacity-0 group-hover/session:opacity-100",
        )}
      >
        <DotsIcon />
      </Menu.Trigger>
      <Menu.Portal>
        {/* `z-50` for the same reason as `case-menu.tsx` — a portalled popup
            with no z-index paints under the file grid's `sticky z-10` cells. */}
        <Menu.Positioner side="bottom" align="end" sideOffset={4} className="z-50 outline-none">
          <Menu.Popup className="w-52 rounded-lg border border-border bg-popover p-1 text-popover-foreground shadow-md outline-none">
            {mode === "rename" ? (
              <div className="flex flex-col gap-1.5 p-1.5">
                <span className="px-0.5 text-xs font-medium">Rename chat</span>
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
              <Menu.Item
                closeOnClick={false}
                onClick={onRenameClick}
                className="flex cursor-default items-center rounded-md px-2 py-1.5 text-sm outline-none data-[highlighted]:bg-muted"
              >
                Rename Chat
              </Menu.Item>
            )}
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}

function DotsIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
      <circle cx="8" cy="3" r="1.3" />
      <circle cx="8" cy="8" r="1.3" />
      <circle cx="8" cy="13" r="1.3" />
    </svg>
  );
}
