import Link from "next/link";

import { NewCaseForm } from "@/components/case-new/new-case-form";
import { requireReadyOrganization } from "@/lib/auth/require-organization";

// The route out of an empty dashboard. Nothing else in the product creates a
// case, and the database ships empty with no backfill — so without this, a
// freshly onboarded organization has nowhere to go.
export default async function NewCasePage() {
  await requireReadyOrganization("/case/new");

  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-6 p-8">
      <header className="flex flex-col gap-1">
        <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">
          ← cases
        </Link>
        <h1 className="font-heading text-2xl font-semibold">New case</h1>
        <p className="text-sm text-muted-foreground">
          Upload the client&apos;s workbooks. We&apos;ll extract them, then you can
          ask about what they contain.
        </p>
      </header>
      <NewCaseForm />
    </main>
  );
}
