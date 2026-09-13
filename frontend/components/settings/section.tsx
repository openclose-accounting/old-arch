// The one heading shape every Settings panel uses. Extracted because the
// alternative is four pages each inventing their own spacing, which is how a
// settings screen starts looking like four settings screens.

export function Section({
  title,
  description,
  action,
  children,
}: {
  title: string;
  description?: string;
  /** Rendered at the right of the heading row — a "saved" marker, a button. */
  action?: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <section className="flex flex-col gap-3">
      <div className="flex items-start justify-between gap-4">
        <div className="flex flex-col gap-0.5">
          <h2 className="text-sm font-medium">{title}</h2>
          {description && <p className="text-xs text-muted-foreground">{description}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}
