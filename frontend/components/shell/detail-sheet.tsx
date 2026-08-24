import { ParamLink } from "@/components/workspace/param-link";
import { hrefClosingOverlays, type QueryParams } from "@/lib/url";

// The one physical slide-over. Every overlay in the workspace renders inside it,
// and at most one is open at a time — two stacked slide-overs leaves the one
// underneath with no close affordance.
//
// The sheet owns the only close controls (backdrop and the sticky link); no
// section inside it carries its own.
export function DetailSheet({
  params,
  title,
  children,
}: {
  params: QueryParams;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <ParamLink
        href={hrefClosingOverlays(params)}
        aria-label="close"
        className="absolute inset-0 bg-black/30"
      />
      <div className="relative flex h-full w-full max-w-2xl flex-col overflow-y-auto border-l border-border bg-background shadow-xl">
        <div className="sticky top-0 z-10 flex items-center justify-between border-b border-border bg-background px-4 py-2">
          <span className="text-sm font-medium">{title}</span>
          <ParamLink
            href={hrefClosingOverlays(params)}
            className="text-sm text-muted-foreground hover:text-foreground"
          >
            [× close]
          </ParamLink>
        </div>
        <div className="flex flex-col gap-4 p-4">{children}</div>
      </div>
    </div>
  );
}
