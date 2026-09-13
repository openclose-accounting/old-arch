"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "@/lib/utils";

// The left rail's links. A header, then the pages under it — repeated per
// group.
//
// The groups are built on the SERVER (`app/settings/layout.tsx`), which is why
// this takes them as a prop rather than reading the role itself: a non-admin's
// Organization group is not hidden with CSS, it is never sent. This component
// only decides which item looks current, which is the one thing that needs the
// URL and therefore the one thing that needs to be a client component.

export interface NavItem {
  href: string;
  label: string;
}

export interface NavGroup {
  header: string;
  items: NavItem[];
}

export function SettingsNav({ groups }: { groups: NavGroup[] }) {
  const pathname = usePathname();

  return (
    <nav className="flex flex-col gap-5">
      {groups.map((group) => (
        <div key={group.header} className="flex flex-col gap-0.5">
          <h2 className="px-2 pb-1 text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
            {group.header}
          </h2>
          {group.items.map((item) => {
            const current = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={current ? "page" : undefined}
                className={cn(
                  "rounded-md px-2 py-1.5 text-sm transition-colors outline-none",
                  "focus-visible:ring-3 focus-visible:ring-ring/50",
                  current
                    ? "bg-muted font-medium text-foreground"
                    : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
                )}
              >
                {item.label}
              </Link>
            );
          })}
        </div>
      ))}
    </nav>
  );
}
