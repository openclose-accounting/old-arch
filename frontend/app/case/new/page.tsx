import Link from "next/link";
import { redirect } from "next/navigation";
import { auth } from "@clerk/nextjs/server";

import { NewCaseForm } from "@/components/case-new/new-case-form";
import { getOnboardingStatus } from "@/lib/api/onboarding";

// The route out of an empty dashboard. Nothing else in the product creates a
// case, and the database ships empty with no backfill — so without this, a
// freshly onboarded organization has nowhere to go.
export default async function NewCasePage() {
  const { userId, orgId } = await auth();
  if (!userId) redirect("/sign-in");
  const status = orgId ? await getOnboardingStatus(orgId) : null;
  if (status?.status !== "ready") redirect("/onboarding");

  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col gap-6 p-8">
      <header className="flex flex-col gap-1">
        <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">
          ← cases
        </Link>
        <h1 className="text-2xl font-semibold">New case</h1>
        <p className="text-sm text-muted-foreground">
          Upload the client&apos;s workbooks. We&apos;ll extract them, then you can
          ask about what they contain.
        </p>
      </header>
      <NewCaseForm />
    </main>
  );
}
