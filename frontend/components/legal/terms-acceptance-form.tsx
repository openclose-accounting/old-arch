"use client";

import { useFormStatus } from "react-dom";

import { Button } from "@/components/ui/button";

import { acceptCurrentTerms } from "@/app/legal/terms/actions";

function SubmitButton() {
  const { pending } = useFormStatus();
  return (
    <Button type="submit" disabled={pending}>
      {pending ? "Saving acceptance…" : "Accept and continue"}
    </Button>
  );
}

export function TermsAcceptanceForm({ next, version }: { next: string; version: string }) {
  return (
    <form action={acceptCurrentTerms.bind(null, next)} className="flex flex-col gap-4">
      <label className="flex items-start gap-3 text-sm leading-6">
        <input
          required
          name="accept"
          type="checkbox"
          className="mt-1 size-4 shrink-0 accent-primary"
        />
        <span>
          I have read and understood these Terms of Use (version {version}), I have authority to
          accept them for this organization, and I understand that OpenClose is software
          assistance—not a Malaysian accounting, audit, tax, bookkeeping, or statutory-filing
          provider—and that a qualified human must review outputs before reliance or submission.
        </span>
      </label>
      <SubmitButton />
    </form>
  );
}
