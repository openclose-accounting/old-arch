import Link from "next/link";

import { hrefWithTab, type QueryParams } from "@/lib/url";

const TABS = [
  { key: "overview", label: "Overview" },
  { key: "categorization", label: "Categorization (p3)" },
  { key: "reconciliation", label: "Reconciliation (p4)" },
  { key: "bugs", label: "Bugs" },
] as const;

export function TabNav({
  activeTab,
  params,
  right,
}: {
  activeTab: string;
  params: QueryParams;
  right?: React.ReactNode;
}) {
  return (
    <nav className="flex gap-4 border-b border-border px-4">
      {TABS.map((tab) => {
        const isActive = tab.key === activeTab;
        return (
          <Link
            key={tab.key}
            href={hrefWithTab(params, tab.key)}
            className={
              "-mb-px border-b-2 px-1 py-2 text-sm font-medium " +
              (isActive
                ? "border-foreground text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground")
            }
          >
            {tab.label}
          </Link>
        );
      })}
      {right && <div className="ml-auto">{right}</div>}
    </nav>
  );
}
