import { ParamLink } from "@/components/workspace/param-link";
import {
  hrefTogglingChat,
  hrefTogglingFiles,
  isChatOpen,
  isFilePaneOpen,
  type QueryParams,
} from "@/lib/url";

// The strip above the chat view's three panes — the file/chat pane toggles.
// Chat-view only: Case Data has no chat pane and no file pane to hide — see
// `page.tsx`.

export function ContentToolbar({ params }: { params: QueryParams }) {
  return (
    <div className="flex items-center justify-end gap-2 border-b border-border px-4 py-2">
      {/* Both panes are collapsible and both say so the same way. Files first
          because it is the leftmost pane — the strip reads in pane order. */}
      <ParamLink
        href={hrefTogglingFiles(params)}
        className="rounded-md px-1.5 py-1 text-xs text-muted-foreground hover:text-foreground"
      >
        {isFilePaneOpen(params) ? "hide files" : "show files"}
      </ParamLink>
      <ParamLink
        href={hrefTogglingChat(params)}
        className="rounded-md px-1.5 py-1 text-xs text-muted-foreground hover:text-foreground"
      >
        {isChatOpen(params) ? "hide chat" : "show chat"}
      </ParamLink>
    </div>
  );
}
