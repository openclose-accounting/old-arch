import type { LucideIcon } from "lucide-react";

import { ParamLink } from "@/components/workspace/param-link";
import { cn } from "@/lib/utils";

// A tab that sticks out from the very edge of the SCREEN, not just its own
// panel — `fixed` to the viewport rather than positioned relative to
// whatever container happens to render it, the way a bookmark tab sticks out
// past the edge of a page regardless of where in the book it is. Always on
// screen, open or closed, so there is one consistent place to reach for
// either panel rather than the tab vanishing the moment it is needed again.
export function EdgeTab({
  side,
  label,
  icon: Icon,
  href,
}: {
  side: "left" | "right";
  label: string;
  icon: LucideIcon;
  href: string;
}) {
  return (
    <ParamLink
      href={href}
      title={label}
      aria-label={label}
      className={cn(
        // Clears `CaseHeader` (a `py-2` bar) with some breathing room after
        // it — near the top of the screen, not flush against the header.
        "fixed top-24 z-40 flex items-center gap-1 border border-border bg-muted px-1.5 py-3 text-muted-foreground shadow-sm transition-colors hover:bg-border hover:text-foreground",
        side === "left" ? "left-0 rounded-r-lg border-l-0" : "right-0 rounded-l-lg border-r-0",
      )}
    >
      <Icon className="size-3.5 shrink-0" />
    </ParamLink>
  );
}
