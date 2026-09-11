// Small shared bits of the Settings forms. Here rather than duplicated per
// panel so a text field looks the same on Profile as it does on Members.

export const inputClass =
  "h-9 w-full rounded-lg border border-border bg-background px-3 text-sm outline-none " +
  "focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 " +
  "disabled:opacity-60";

/** The quiet "saved" marker that replaces a success toast. It clears itself on
 *  the next keystroke — the caller sets it false in `onChange`. */
export function Saved({ show }: { show: boolean }) {
  if (!show) return null;
  return <span className="text-xs text-muted-foreground">saved</span>;
}

export function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: React.ReactNode;
  hint?: string;
}) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-xs text-muted-foreground">{label}</span>
      {children}
      {hint && <span className="text-xs text-muted-foreground">{hint}</span>}
    </label>
  );
}
