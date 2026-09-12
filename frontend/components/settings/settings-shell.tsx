import { SettingsNav, type NavGroup } from "@/components/settings/settings-nav";

// The Settings chrome, with no auth in it: a full-height rail pinned left, the
// page in the main area to the right.
//
// Split from `app/settings/layout.tsx` so the layout is only the gate and the
// group list, and this is only the shape. That separation is what lets the
// chrome be rendered and looked at without a session.
//
// `h-[calc(100dvh-var(--app-header-h))]` rather than `flex-1` because the two
// columns scroll INDEPENDENTLY — the rail stays put while a long members list
// moves, which is the whole point of a rail. The root layout reserves
// `--app-header-h` for the header above. Below `md` the rail goes full width
// and the page flows under it; a 224px sidebar on a phone leaves nothing for
// the content.

export function SettingsShell({
  organizationName,
  groups,
  children,
}: {
  organizationName: string;
  groups: NavGroup[];
  children: React.ReactNode;
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col md:h-[calc(100dvh-var(--app-header-h))] md:flex-row">
      <aside className="flex shrink-0 flex-col gap-6 border-b border-border p-4 md:w-56 md:overflow-y-auto md:border-r md:border-b-0">
        {/* No back link: the header's wordmark already goes to the case list
            from every page, and a second, differently-worded way out sitting
            directly above the nav read as one of the nav items. */}
        <div className="flex flex-col gap-1">
          <h1 className="font-heading text-base font-semibold">Settings</h1>
          <p className="truncate text-xs text-muted-foreground" title={organizationName}>
            {organizationName}
          </p>
        </div>

        <SettingsNav groups={groups} />
      </aside>

      <main className="min-w-0 flex-1 md:overflow-y-auto">
        <div className="mx-auto w-full max-w-2xl p-8">{children}</div>
      </main>
    </div>
  );
}
