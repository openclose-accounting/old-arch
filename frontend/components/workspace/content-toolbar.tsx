import { Files, MessageSquare } from "lucide-react";

import { HeaderPortal } from "@/components/shell/header-portal";
import { ParamLink } from "@/components/workspace/param-link";
import {
  hrefTogglingChat,
  hrefTogglingFiles,
  isChatOpen,
  isFilePaneOpen,
  type QueryParams,
} from "@/lib/url";
import { cn } from "@/lib/utils";

// No bar of its own — portals the file/chat pane toggles into the app
// header's `header-case-right` slot (`app/layout.tsx`), to the left of the
// settings icon, so they sit in the one nav bar instead of a toolbar strip
// under it. Chat-view only: Case Data has no chat pane and no file pane to
// hide, so this renders nothing there — see `page.tsx`.

const toggleClass = (active: boolean) =>
  cn(
    "flex size-8 items-center justify-center rounded-md",
    active ? "bg-muted text-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground",
  );

export function ContentToolbar({ params }: { params: QueryParams }) {
  const filesOpen = isFilePaneOpen(params);
  const chatOpen = isChatOpen(params);

  return (
    <HeaderPortal target="header-case-right">
      {/* Both panes are collapsible and both say so the same way — highlighted
          when open, muted when hidden. Files first because it is the leftmost
          pane — the strip reads in pane order. */}
      <ParamLink
        href={hrefTogglingFiles(params)}
        aria-label={filesOpen ? "Hide files" : "Show files"}
        title={filesOpen ? "Hide files" : "Show files"}
        className={toggleClass(filesOpen)}
      >
        <Files className="size-4" />
      </ParamLink>
      <ParamLink
        href={hrefTogglingChat(params)}
        aria-label={chatOpen ? "Hide chat" : "Show chat"}
        title={chatOpen ? "Hide chat" : "Show chat"}
        className={toggleClass(chatOpen)}
      >
        <MessageSquare className="size-4" />
      </ParamLink>
    </HeaderPortal>
  );
}
