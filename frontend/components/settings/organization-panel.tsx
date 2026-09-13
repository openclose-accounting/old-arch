"use client";

import { useState, useTransition } from "react";
import { useRouter } from "next/navigation";

import { renameOrganization } from "@/app/settings/actions";
import { Field, inputClass, Saved } from "@/components/settings/controls";
import { Section } from "@/components/settings/section";
import { Button } from "@/components/ui/button";

// The organization's name, edited here instead of in Clerk's own
// `<OrganizationSwitcher>` popup.
//
// Clerk still stores it — it is routing metadata, and `settings.py` has no name
// column for that reason — but the round trip is ours: the action writes to
// Clerk, Clerk's `organization.updated` webhook carries the new name into the
// control plane, and nothing writes it in two places.

export function OrganizationPanel({
  organizationId,
  initialName,
}: {
  organizationId: string;
  initialName: string;
}) {
  const router = useRouter();
  const [name, setName] = useState(initialName);
  const [pending, start] = useTransition();
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const unchanged = name.trim() === initialName;

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setError(null);
        start(async () => {
          const res = await renameOrganization(name);
          if (!res.ok) return setError(res.error);
          setSaved(true);
          router.refresh();
        });
      }}
    >
      <Section
        title="Organization"
        description="The name your team sees in the header and on every case."
        action={<Saved show={saved} />}
      >
        <Field label="Name">
          <input
            className={inputClass}
            value={name}
            disabled={pending}
            onChange={(e) => {
              setName(e.target.value);
              setSaved(false);
            }}
          />
        </Field>
        <Field
          label="Workspace id"
          hint="Fixed when the organization was created. Support may ask for this."
        >
          <input className={inputClass} value={organizationId} disabled readOnly />
        </Field>
        {error && (
          <p className="text-xs text-destructive" role="alert">
            {error}
          </p>
        )}
        <Button
          type="submit"
          size="sm"
          className="self-start"
          disabled={pending || unchanged || !name.trim()}
        >
          {pending ? "Saving…" : "Save"}
        </Button>
      </Section>
    </form>
  );
}
