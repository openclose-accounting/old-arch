"use client";

import { Dialog } from "@base-ui/react/dialog";

import { NewCaseForm } from "@/components/case-new/new-case-form";
import { Button } from "@/components/ui/button";

// The two "start a case" entry points (dashboard header, empty-state) each
// render one of these instead of a `<Link href="/case/new">`: opening the
// form as an overlay keeps the dashboard behind it instead of throwing it
// away for a route that comes right back on cancel. `/case/new` itself still
// exists as a real page — direct links and `requireReadyOrganization`
// redirects still need somewhere to land.
export function NewCaseDialog({
  children,
  size = "default",
}: {
  children: React.ReactNode;
  size?: "default" | "lg";
}) {
  return (
    <Dialog.Root>
      <Button size={size} render={<Dialog.Trigger />}>
        {children}
      </Button>
      <Dialog.Portal>
        <Dialog.Backdrop className="fixed inset-0 bg-black/40" />
        <Dialog.Popup className="fixed top-1/2 left-1/2 flex max-h-[85vh] w-full max-w-2xl -translate-x-1/2 -translate-y-1/2 flex-col gap-6 overflow-y-auto rounded-xl border border-border bg-popover p-6 text-popover-foreground shadow-lg outline-none">
          <Dialog.Title className="text-2xl font-semibold">New case</Dialog.Title>
          <Dialog.Description className="-mt-4 text-sm text-muted-foreground">
            Upload the client&apos;s workbooks. We&apos;ll extract them, then you can
            ask about what they contain.
          </Dialog.Description>
          <NewCaseForm />
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
