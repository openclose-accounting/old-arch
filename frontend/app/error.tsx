"use client";

import Link from "next/link";
import { useEffect } from "react";

import { Button } from "@/components/ui/button";

// Every uncaught failure below the root layout — most often the backend being
// unreachable, which the page gate (`requireReadyOrganization`) now throws on
// rather than mistaking for "your organization is still being set up".
//
// Generic on purpose: in production Next strips server error messages down to
// a `digest`, so there is nothing reliable to show beyond "it failed, retry".
export default function ErrorPage({
  error,
  unstable_retry,
}: {
  error: Error & { digest?: string };
  unstable_retry: () => void;
}) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col items-center justify-center gap-4 p-8 text-center">
      <h1 className="font-heading text-2xl font-semibold">Something went wrong</h1>
      <p className="text-sm text-muted-foreground">
        We couldn&apos;t load this page. This is usually temporary — try again in a
        moment.
      </p>
      <div className="flex gap-3">
        {/* unstable_retry, not reset: it re-fetches the server segment, which
            is where these errors come from. reset only re-renders the client
            and would fail again with the same stale payload. */}
        <Button onClick={() => unstable_retry()}>Try again</Button>
        <Button variant="outline" nativeButton={false} render={<Link href="/" />}>
          Go to cases
        </Button>
      </div>
      {error.digest && (
        <p className="text-xs text-muted-foreground">Reference: {error.digest}</p>
      )}
    </main>
  );
}
