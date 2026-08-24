"use client";

import { AlertDialog } from "@base-ui/react/alert-dialog";

import type { CaseFileRow } from "@/lib/types";

// The confirm popup for file deletion — a real modal (Base UI's `AlertDialog`,
// focus-trapped, backdrop-blocked) rather than a two-click arm-in-place menu
// item, since this is shared by two very different trigger sites (a tab-strip
// chip, a vertical file-list row) and a modal is the one shape that reads the
// same regardless of what summoned it. Shared by `FilePane` and
// `CaseDataFileList` — one instance per pane, driven by `useFileActions`.
export function DeleteFileDialog({
  confirming,
  deleting,
  deleteError,
  onOpenChange,
  onConfirm,
}: {
  confirming: CaseFileRow | null;
  deleting: boolean;
  deleteError: string | null;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
}) {
  return (
    <AlertDialog.Root open={confirming != null} onOpenChange={onOpenChange}>
      <AlertDialog.Portal>
        <AlertDialog.Backdrop className="fixed inset-0 bg-black/40" />
        <AlertDialog.Popup className="fixed top-1/2 left-1/2 w-80 -translate-x-1/2 -translate-y-1/2 rounded-lg border border-border bg-popover p-4 text-popover-foreground shadow-lg outline-none">
          <AlertDialog.Title className="text-sm font-medium">
            Delete {confirming?.filename}?
          </AlertDialog.Title>
          <AlertDialog.Description className="mt-1 text-sm text-muted-foreground">
            This removes the file and everything extracted from it. This cannot be undone.
          </AlertDialog.Description>
          {deleteError && (
            <p className="mt-2 text-xs text-destructive" role="alert">
              {deleteError}
            </p>
          )}
          <div className="mt-4 flex justify-end gap-2">
            <AlertDialog.Close
              disabled={deleting}
              className="rounded-md border border-border px-3 py-1.5 text-xs transition-colors hover:border-ring disabled:opacity-60"
            >
              Cancel
            </AlertDialog.Close>
            <button
              type="button"
              onClick={onConfirm}
              disabled={deleting}
              className="rounded-md bg-destructive px-3 py-1.5 text-xs text-destructive-foreground transition-colors hover:bg-destructive/90 disabled:opacity-60"
            >
              {deleting ? "Deleting…" : "Delete"}
            </button>
          </div>
        </AlertDialog.Popup>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
