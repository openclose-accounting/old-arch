"use client";

import { useState, useTransition } from "react";

import { saveOrganization } from "@/app/settings/actions";
import { Button } from "@/components/ui/button";
import type { OrganizationSettings } from "@/lib/types";

// TWO forms, not one, and the split is deliberate: the organization's NAME is
// routing metadata in the control plane, while entity type / country / notes are
// case metadata inside the tenant database. `organization_metadata` has no name
// column by design. Keeping them visually separate keeps that boundary legible
// instead of implying one record.

const inputClass =
  "h-9 rounded-lg border border-border bg-background px-3 text-sm outline-none " +
  "focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50";

function Saved({ show }: { show: boolean }) {
  if (!show) return null;
  return <span className="text-xs text-muted-foreground">saved</span>;
}

export function OrganizationNameForm({ org }: { org: OrganizationSettings }) {
  const [name, setName] = useState(org.name);
  const [pending, start] = useTransition();
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setError(null);
        start(async () => {
          const res = await saveOrganization({ name });
          if (res.ok) setSaved(true);
          else setError(res.error);
        });
      }}
      className="flex flex-col gap-3"
    >
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-medium">Organization</h2>
        <Saved show={saved} />
      </div>
      <label className="flex flex-col gap-1.5">
        <span className="text-xs text-muted-foreground">Name</span>
        <input
          className={inputClass}
          value={name}
          onChange={(e) => {
            setName(e.target.value);
            setSaved(false);
          }}
        />
      </label>
      <p className="text-xs text-muted-foreground">
        Workspace id <code>{org.organization_id}</code> — fixed at creation.
      </p>
      {error && <p className="text-xs text-destructive">{error}</p>}
      <Button type="submit" size="sm" className="self-start" disabled={pending}>
        {pending ? "Saving…" : "Save"}
      </Button>
    </form>
  );
}

export function OrganizationProfileForm({ org }: { org: OrganizationSettings }) {
  const [entityType, setEntityType] = useState(org.entity_type);
  const [country, setCountry] = useState(org.country);
  const [notes, setNotes] = useState(org.client_notes.join("\n"));
  const [pending, start] = useTransition();
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setError(null);
        start(async () => {
          const res = await saveOrganization({
            entity_type: entityType,
            country,
            client_notes: notes.split("\n").filter((n) => n.trim()),
          });
          if (res.ok) setSaved(true);
          else setError(res.error);
        });
      }}
      className="flex flex-col gap-3"
    >
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-medium">Profile</h2>
        <Saved show={saved} />
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="flex flex-col gap-1.5">
          <span className="text-xs text-muted-foreground">Entity type</span>
          <input
            className={inputClass}
            value={entityType}
            onChange={(e) => {
              setEntityType(e.target.value);
              setSaved(false);
            }}
          />
        </label>
        <label className="flex flex-col gap-1.5">
          <span className="text-xs text-muted-foreground">Country</span>
          <input
            className={inputClass}
            value={country}
            onChange={(e) => {
              setCountry(e.target.value);
              setSaved(false);
            }}
          />
        </label>
      </div>
      <label className="flex flex-col gap-1.5">
        <span className="text-xs text-muted-foreground">Notes — one per line</span>
        <textarea
          className={`${inputClass} h-24 resize-none py-2`}
          value={notes}
          onChange={(e) => {
            setNotes(e.target.value);
            setSaved(false);
          }}
        />
      </label>
      {error && <p className="text-xs text-destructive">{error}</p>}
      <Button type="submit" size="sm" className="self-start" disabled={pending}>
        {pending ? "Saving…" : "Save"}
      </Button>
    </form>
  );
}
