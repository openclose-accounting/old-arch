import Link from "next/link";

import { Button } from "@/components/ui/button";

// Reached by `notFound()` — a case id that doesn't exist in the ACTIVE
// organization (`app/case/[id]/page.tsx`), which after switching organizations
// is often a case that belongs to the other one — and by unknown URLs.
export default function NotFound() {
  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col items-center justify-center gap-4 p-8 text-center">
      <h1 className="font-heading text-2xl font-semibold">Not found</h1>
      <p className="text-sm text-muted-foreground">
        This page doesn&apos;t exist, or it belongs to a different organization
        than the one you have open.
      </p>
      <Button nativeButton={false} render={<Link href="/" />}>
        Go to cases
      </Button>
    </main>
  );
}
