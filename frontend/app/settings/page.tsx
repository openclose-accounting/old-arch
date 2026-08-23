import Link from "next/link";
import { auth, currentUser } from "@clerk/nextjs/server";

import {
  OrganizationNameForm,
  OrganizationProfileForm,
} from "@/components/settings/organization-forms";
import { ProfileForm } from "@/components/settings/profile-form";
import { getSettings } from "@/lib/api/settings";
import { requireReadyOrganization } from "@/lib/auth/require-organization";

export default async function SettingsPage() {
  await requireReadyOrganization();
  const [{ orgRole }, user] = await Promise.all([auth(), currentUser()]);

  const { organization, members, health } = await getSettings();

  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col gap-8 p-8">
      <header className="flex flex-col gap-1">
        <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">
          ← cases
        </Link>
        <h1 className="text-2xl font-semibold">Settings</h1>
      </header>

      <ProfileForm
        initialFirstName={user?.firstName ?? ""}
        initialLastName={user?.lastName ?? ""}
      />
      <OrganizationNameForm org={organization} />
      <OrganizationProfileForm org={organization} isAdmin={orgRole === "org:admin"} />

      <section className="flex flex-col gap-3">
        <h2 className="text-sm font-medium">Members</h2>
        {/* Read-only: `users` is a projection of Clerk and nothing here writes
            it. Rows arrive through the webhook. */}
        <ul className="divide-y divide-border rounded-lg border border-border">
          {members.map((m) => (
            <li key={m.user_id} className="flex items-center justify-between px-3 py-2 text-sm">
              <span>
                {[m.first_name, m.last_name].filter(Boolean).join(" ") || m.email || m.user_id}
              </span>
              <span className="text-xs text-muted-foreground">
                {m.last_active_at
                  ? new Date(m.last_active_at).toLocaleDateString()
                  : "never signed in"}
              </span>
            </li>
          ))}
        </ul>
        <p className="text-xs text-muted-foreground">
          Invite people from the organization menu in the header.
        </p>
      </section>

      <section className="flex flex-col gap-2">
        <h2 className="text-sm font-medium">Workspace</h2>
        <dl className="rounded-lg border border-border text-sm">
          {[
            ["status", health.db_status],
            ["schema", health.schema_version ?? "—"],
            ["region", health.region_id],
            [
              "provisioned",
              health.provisioned_at
                ? new Date(health.provisioned_at).toLocaleDateString()
                : "—",
            ],
          ].map(([k, v]) => (
            <div key={k} className="flex justify-between border-b border-border px-3 py-2 last:border-0">
              <dt className="text-muted-foreground">{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      </section>
    </main>
  );
}
