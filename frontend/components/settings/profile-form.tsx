"use client";

import { useState, useTransition } from "react";

import { saveProfile } from "@/app/settings/actions";
import { Field, inputClass, Saved } from "@/components/settings/controls";
import { Section } from "@/components/settings/section";
import { Button } from "@/components/ui/button";

// Your own name, edited in this app rather than in Clerk's `<UserButton>`
// popup. Clerk is still where it is stored — `saveProfile` writes it there and
// the `user.updated` webhook projects it into each tenant `users` table — but
// the screen is ours, so there is one place a person looks for their own
// settings instead of two that look nothing alike.
//
// Email is shown, not edited: changing a sign-in address means verifying the
// new one and handling the window where neither works, which is a flow, not a
// field. It stays with the identity provider until there is a reason to rebuild
// it here.

export function ProfileForm({
  initialFirstName,
  initialLastName,
  email,
}: {
  initialFirstName: string;
  initialLastName: string;
  email: string | null;
}) {
  const [firstName, setFirstName] = useState(initialFirstName);
  const [lastName, setLastName] = useState(initialLastName);
  const [pending, start] = useTransition();
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function edit(set: (v: string) => void) {
    return (e: React.ChangeEvent<HTMLInputElement>) => {
      set(e.target.value);
      setSaved(false);
    };
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setError(null);
        start(async () => {
          const res = await saveProfile(firstName, lastName);
          if (res.ok) setSaved(true);
          else setError(res.error);
        });
      }}
    >
      <Section
        title="Your profile"
        description="How your name appears on everything you record in a case."
        action={<Saved show={saved} />}
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="First name">
            <input className={inputClass} value={firstName} onChange={edit(setFirstName)} />
          </Field>
          <Field label="Last name">
            <input className={inputClass} value={lastName} onChange={edit(setLastName)} />
          </Field>
        </div>
        <Field label="Email" hint="Your sign-in address. Contact support to change it.">
          <input className={inputClass} value={email ?? "—"} disabled readOnly />
        </Field>
        {error && (
          <p className="text-xs text-destructive" role="alert">
            {error}
          </p>
        )}
        <Button type="submit" size="sm" className="self-start" disabled={pending}>
          {pending ? "Saving…" : "Save"}
        </Button>
      </Section>
    </form>
  );
}
