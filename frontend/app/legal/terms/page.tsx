import Link from "next/link";
import { auth } from "@/lib/auth/session";

import { LegalDocument } from "@/components/legal/legal-document";
import { TermsAcceptanceForm } from "@/components/legal/terms-acceptance-form";
import { getTermsDocument, getTermsStatus } from "@/lib/api/legal";
import { requireReadyOrganization } from "@/lib/auth/require-organization";
import { safeNext } from "@/lib/auth/next-path";
import { localMode } from "@/lib/local-development";

export default async function TermsPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string | string[] }>;
}) {
  const next = safeNext((await searchParams).next);
  const { userId } = await auth();
  const document = await getTermsDocument();
  let status = null;

  if (userId) {
    // This page is the one legal exception to the normal gate: it must be
    // reachable before the current document has been accepted.
    await requireReadyOrganization("/legal/terms", { enforceTerms: false });
    if (!localMode) status = await getTermsStatus();
  }

  const acceptedAt = status?.accepted_at
    ? new Date(status.accepted_at).toLocaleString("en-MY", {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "Asia/Kuala_Lumpur",
      })
    : null;

  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-8 p-6 md:p-10">
      <header className="flex flex-col gap-2 border-b border-border pb-6">
        <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">OpenClose legal</p>
        <h1 className="font-heading text-3xl font-semibold">Terms of Use</h1>
        <p className="text-sm text-muted-foreground">
          Version {document.version} · effective {document.effective_date} · document hash {document.sha256.slice(0, 16)}…
        </p>
      </header>

      {status && !status.accepted && (
        <section className="flex flex-col gap-4 rounded-xl border border-primary/30 bg-primary/5 p-5">
          <div className="flex flex-col gap-1">
            <h2 className="font-heading text-lg font-semibold">Acceptance required</h2>
            <p className="text-sm leading-6 text-muted-foreground">
              Read the terms below before continuing to the workspace. Acceptance is saved for this
              organization and this exact document version.
            </p>
          </div>
          <TermsAcceptanceForm next={next} version={document.version} />
        </section>
      )}

      {status?.accepted && (
        <section className="rounded-xl border border-border bg-muted/30 p-5 text-sm leading-6">
          Current version accepted{acceptedAt ? ` on ${acceptedAt}` : ""}. You can continue to the{" "}
          <Link className="underline underline-offset-4" href={next}>workspace</Link>.
        </section>
      )}

      <LegalDocument markdown={document.markdown} />

      <footer className="flex flex-wrap gap-x-4 gap-y-2 border-t border-border pt-6 text-sm text-muted-foreground">
        <Link className="underline underline-offset-4 hover:text-foreground" href="/legal/privacy">Privacy Notice</Link>
        <Link className="underline underline-offset-4 hover:text-foreground" href="/">OpenClose</Link>
      </footer>
    </main>
  );
}
