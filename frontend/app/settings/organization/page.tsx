import { redirect } from "next/navigation";
import { auth } from "@clerk/nextjs/server";

import { DangerZone } from "@/components/settings/danger-zone";
import { DeleteOrganization } from "@/components/settings/delete-organization";
import { OrganizationPanel } from "@/components/settings/organization-panel";
import { getSettings } from "@/lib/api/settings";
import { localMode, developmentOrganizationId } from "@/lib/local-development";

// Organization > Organization settings. Admin-only, same as Members.
//
// The name comes from our backend's `/settings` (the control plane's copy,
// which the `organization.updated` webhook keeps in step with Clerk) rather
// than from Clerk directly. That response also carries a workspace health block
// — schema version, region, db status — which is deliberately NOT rendered:
// it described the plumbing to someone who cannot act on any of it, and a
// settings page is not a status page.
export default async function OrganizationSettingsPage() {
  if (localMode) return <section><h1 className="text-xl font-semibold">Local workspace</h1><p>{developmentOrganizationId}</p><p>This workspace uses the configured local database. Hosted organization controls are disabled.</p></section>;
  const { orgId, orgRole } = await auth();
  if (!orgId) redirect("/select-organization");
  if (orgRole !== "org:admin") redirect("/settings/profile");

  const { organization } = await getSettings();

  return (
    <div className="flex flex-col gap-8">
      <OrganizationPanel
        organizationId={organization.organization_id}
        initialName={organization.name}
      />

      <DangerZone>
        <DeleteOrganization organizationName={organization.name} />
      </DangerZone>
    </div>
  );
}
