import Link from "next/link";

import { Button } from "@/components/ui/button";

// Load-bearing, not decoration: onboarding ends on the dashboard, and a freshly
// provisioned organization has zero cases. Without a route out of this screen the
// product dead-ends on the first thing a new user sees.
export function NoCases() {
  return (
    <div className="flex flex-col items-center gap-4 rounded-xl border border-dashed border-border py-16 text-center">
      <div className="flex flex-col gap-1">
        <h2 className="text-lg font-medium">No cases yet</h2>
        <p className="max-w-sm text-sm text-muted-foreground">
          Upload a client&apos;s workbooks and we&apos;ll extract them, then
          reconcile what they contain.
        </p>
      </div>
      <Button size="lg" render={<Link href="/case/new" />}>
        Create your first case
      </Button>
    </div>
  );
}
