"use client";

// The visual half of every drag-to-resize panel: the painted 1px divider,
// plus a wider invisible strip either side of it so the hit target is bigger
// than what's drawn — a bare 1px target would miss constantly, matching the
// usual resizable-pane pattern (VS Code's sidebar, etc). The drag tracking
// itself is `useResizableWidth`; this is just where its `onHandlePointerDown`
// gets attached.
export function ResizeHandle({
  onPointerDown,
  label,
}: {
  onPointerDown: (e: React.PointerEvent) => void;
  label: string;
}) {
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      onPointerDown={onPointerDown}
      className="relative w-1 shrink-0 cursor-col-resize bg-border transition-colors hover:bg-ring active:bg-ring"
    >
      <div className="absolute inset-y-0 -left-1.5 -right-1.5" />
    </div>
  );
}
