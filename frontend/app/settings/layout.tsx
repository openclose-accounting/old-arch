import { SettingsShell } from "@/components/settings/settings-shell";
import type { NavGroup } from "@/components/settings/settings-nav";
import { isOrgAdmin } from "@/lib/auth/organization";
import { requireReadyOrganization } from "@/lib/auth/require-organization";

// The gate and the nav for every Settings page. The shape itself is
// `SettingsShell`.
//
// The gate lives here rather than in each page so a new page under
// `/settings/*` cannot forget it.
//
// Role gating is subtractive and total: a member is not shown a disabled
// Organization group, they are not shown one at all, and the pages behind it
// redirect. What actually stops a member is the role check inside every action
// (`adminContext` in `actions.ts`) — this is where they find out early.

export default async function SettingsLayout({ children }: { children: React.ReactNode }) {
  const status = await requireReadyOrganization("/settings");
  const admin = await isOrgAdmin();

  const groups: NavGroup[] = [
    { header: "General", items: [
      { href: "/settings/profile", label: "Profile" },
      { href: "/settings/display", label: "Display" },
    ] },
  ];
  if (admin) {
    groups.push({
      header: "Organization",
      items: [
        { href: "/settings/members", label: "Members" },
        { href: "/settings/organization", label: "Organization settings" },
      ],
    });
  }

  return (
    <SettingsShell organizationName={status.name ?? "—"} groups={groups}>
      {children}
    </SettingsShell>
  );
}
