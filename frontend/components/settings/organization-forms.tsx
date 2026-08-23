import type { OrganizationSettings } from "@/lib/types";

// The organization's NAME is Clerk's — edited from the organization menu in
// the header, synced into the control plane by a webhook, and only displayed
// here. Nothing else org-level is shown: entity type / country / notes are
// per-case now (`case/new`'s form), not organization-wide.

export function OrganizationNameForm({ org }: { org: OrganizationSettings }) {
  return (
    <div className="flex flex-col gap-3">
      <h2 className="text-sm font-medium">Organization</h2>
      <div className="flex flex-col gap-1.5">
        <span className="text-xs text-muted-foreground">Name</span>
        <p className="text-sm">{org.name}</p>
      </div>
      <p className="text-xs text-muted-foreground">
        Workspace id <code>{org.organization_id}</code> — fixed at creation. Rename
        the organization from the organization menu in the header.
      </p>
    </div>
  );
}
