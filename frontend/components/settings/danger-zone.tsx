// Danger zone — the one place on a settings screen where a click is not
// recoverable, fenced off so it reads as a different kind of surface before
// anyone looks at what is in it.
//
// It is a container, not a behaviour: confirmation is each item's own job
// (`DeleteOrganization` asks you to type the name), because what makes an
// action safe differs per action and a generic "are you sure" teaches people to
// click through it. What this guarantees is only that the destructive controls
// are together, last on the page, and visibly separate from the settings above.

export function DangerZone({ children }: { children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-sm font-medium text-destructive">Danger zone</h2>
      <div className="divide-y divide-destructive/20 rounded-lg border border-destructive/30 bg-destructive/5">
        {children}
      </div>
    </section>
  );
}

export function DangerZoneItem({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  /** The control itself — usually a `destructive` Button opening a dialog. */
  action: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex flex-col gap-0.5">
        <h3 className="text-sm font-medium">{title}</h3>
        <p className="text-xs text-muted-foreground">{description}</p>
      </div>
      <div className="shrink-0">{action}</div>
    </div>
  );
}
