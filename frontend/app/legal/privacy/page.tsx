import Link from "next/link";

export default function PrivacyPage() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-8 p-6 md:p-10">
      <header className="flex flex-col gap-2 border-b border-border pb-6">
        <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">OpenClose legal</p>
        <h1 className="font-heading text-3xl font-semibold">Privacy Notice</h1>
        <p className="text-sm text-muted-foreground">Version 2026-09-20.v1 · effective 2026-09-20</p>
      </header>

      <section className="flex flex-col gap-6 text-sm leading-7">
        <p>
          This notice explains the personal data OpenClose processes to provide the service. It is
          a product draft and must be completed with the operator&apos;s exact registered legal
          identity, privacy contact, retention schedule, vendor safeguards, cross-border transfer
          basis, and Bahasa Malaysia version before Malaysian production launch.
        </p>

        <section className="flex flex-col gap-2">
          <h2 className="font-heading text-lg font-semibold">Data we may process</h2>
          <p>
            Account and organization details; identity-provider identifiers; membership and role;
            service activity and security information; uploaded accounting documents and records;
            extracted results, review decisions, notes, and audit history; billing and support
            information; and the terms version, document hash, accepting user, organization, and
            server timestamp recorded when terms are accepted.
          </p>
        </section>

        <section className="flex flex-col gap-2">
          <h2 className="font-heading text-lg font-semibold">Purposes and sharing</h2>
          <p>
            We use data to authenticate users, provision and secure organizations, provide
            reconciliation workflows, maintain auditability, support users, prevent misuse,
            improve reliability, meet legal obligations, and enforce the agreement. We may use
            infrastructure, identity, storage, AI-processing, support, billing, and security
            providers, and may disclose data where legally required.
          </p>
        </section>

        <section className="flex flex-col gap-2">
          <h2 className="font-heading text-lg font-semibold">Retention, security, and rights</h2>
          <p>
            We retain data for the customer relationship, auditability, dispute handling, backups,
            and legal obligations, then delete or anonymize it where practical. We use access
            controls, tenant separation, and logging, but no service guarantees absolute security.
            Subject to applicable law, you may request access to or correction of personal data by
            using the operator&apos;s published privacy contact.
          </p>
        </section>
      </section>

      <footer className="flex flex-wrap gap-x-4 gap-y-2 border-t border-border pt-6 text-sm text-muted-foreground">
        <Link className="underline underline-offset-4 hover:text-foreground" href="/legal/terms">Terms of Use</Link>
        <Link className="underline underline-offset-4 hover:text-foreground" href="/">OpenClose</Link>
      </footer>
    </main>
  );
}
