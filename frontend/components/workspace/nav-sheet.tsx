"use client";

import { ChevronDown, Database, MessageSquarePlus } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { startSession } from "@/app/case/[id]/actions";
import { CaseMenu } from "@/components/dashboard/case-menu";
import { ParamLink } from "@/components/workspace/param-link";
import { ResizeHandle } from "@/components/workspace/resize-handle";
import { SessionMenu } from "@/components/workspace/session-menu";
import { useResizableWidth } from "@/components/workspace/use-resizable-width";
import type { CaseDetail, SessionRow } from "@/lib/types";
import {
  hrefOpeningCaseData,
  hrefOpeningChat,
  isCaseDataView,
  type QueryParams,
} from "@/lib/url";
import { cn } from "@/lib/utils";

// The left nav panel — the one place every top-level destination lives: New
// Chat, the full chat history, and Case Data, with Case Settings pinned to
// the bottom so it reads as "about this case" rather than one more nav item.
// Everything in here that goes somewhere closes the sheet in the same
// navigation (`hrefOpeningChat`/`hrefOpeningCaseData` both clear `nav`) — a
// sheet that stayed open over the view it just linked to would just be in
// the way.
//
// A real flex sibling of the view beside it (see `page.tsx`), not a `fixed`
// overlay with a backdrop: opening it should push the chat/Case Data content
// over, the same way the file and chat panes already resize the layout
// instead of floating above it. No backdrop-click-to-close, and no close
// button of its own, as a result — the header's toggle is the only way to
// shut it, same as `hrefTogglingFiles`/`hrefTogglingChat`.
//
// A client component (unlike `DetailSheet`) because "New Chat" is not a
// link: it has to create the session first, then navigate to it, so it needs
// its own `startTransition`. The "Chats" disclosure is local `useState`
// rather than a URL param — which chat rows are expanded is not state worth
// linking to. Width is the same: dragging the handle is a per-session
// preference, not something worth a URL round trip or a link.
const MIN_WIDTH = 200;
const MAX_WIDTH = 480;
const DEFAULT_WIDTH = 288; // the old fixed `w-72`

export function NavSheet({
  detail,
  sessions,
  currentSession,
  params,
  isAdmin,
}: {
  detail: CaseDetail;
  sessions: SessionRow[];
  currentSession: string | null;
  params: QueryParams;
  isAdmin: boolean;
}) {
  const router = useRouter();
  const [chatsOpen, setChatsOpen] = useState(true);
  const [pending, startTransition] = useTransition();
  const { width, onHandlePointerDown } = useResizableWidth(DEFAULT_WIDTH, MIN_WIDTH, MAX_WIDTH);

  const live = sessions.filter((s) => s.phase !== "deleted");
  const onCaseData = isCaseDataView(params);

  function onNewChat() {
    startTransition(async () => {
      const res = await startSession(detail.case_id, "New conversation");
      // `replace`, matching `ParamLink` — this lands on the same route with a
      // different `session` param, so pushing would put a history entry
      // between the user and the case list for every chat they start.
      if (res.ok) router.replace(hrefOpeningChat(params, res.data.session_id));
    });
  }

  return (
    <>
      <div className="flex h-full shrink-0 flex-col overflow-hidden bg-background" style={{ width }}>
        <div className="border-b border-border px-3 py-3">
          <span className="truncate text-sm font-medium" title={detail.name}>
            {detail.name}
          </span>
        </div>

        <div className="flex flex-1 flex-col gap-0.5 overflow-y-auto p-1.5">
          <button
            type="button"
            onClick={onNewChat}
            disabled={pending}
            className="flex items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm text-foreground outline-none hover:bg-muted disabled:opacity-50"
          >
            <MessageSquarePlus className="size-4 shrink-0 text-muted-foreground" />
            {pending ? "Starting…" : "New Chat"}
          </button>

          <div>
            <button
              type="button"
              onClick={() => setChatsOpen((v) => !v)}
              aria-expanded={chatsOpen}
              className="flex w-full items-center justify-between rounded-md px-2 py-1.5 text-sm text-foreground outline-none hover:bg-muted"
            >
              Chats
              <ChevronDown
                className={cn(
                  "size-3.5 shrink-0 text-muted-foreground transition-transform",
                  chatsOpen && "rotate-180",
                )}
              />
            </button>
            {chatsOpen && (
              <div className="mt-0.5 ml-2 flex max-h-56 flex-col gap-0.5 overflow-y-auto border-l border-border py-0.5 pl-2">
                {live.length === 0 ? (
                  <p className="px-2 py-1 text-xs text-muted-foreground">No conversations yet.</p>
                ) : (
                  // All of session history renders here, newest first — capping the
                  // container to ~5 rows (`max-h-56`) is what makes "top 5, scroll
                  // for the rest" true without ever hiding a row from the DOM.
                  live.map((s) => (
                    // `relative` + a stretched `<ParamLink>` sibling, same pattern as
                    // `case-card.tsx`: the visible "…" trigger needs to be a real
                    // sibling of the link (a <button> inside an <a> is invalid
                    // HTML), painted after it so its clicks land above the link
                    // instead of being swallowed by it (see `session-menu.tsx`).
                    <div
                      key={s.session_id}
                      className={cn(
                        "group/session relative flex items-center gap-1 rounded-md px-2 py-1 text-xs",
                        !onCaseData && s.session_id === currentSession
                          ? "bg-muted text-foreground"
                          : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
                      )}
                    >
                      <ParamLink
                        href={hrefOpeningChat(params, s.session_id)}
                        title={s.title}
                        aria-label={s.title}
                        className="absolute inset-0 rounded-md"
                      />
                      <span className="min-w-0 flex-1 truncate">
                        {s.title}
                        {s.phase === "inactive" ? " (inactive)" : ""}
                      </span>
                      <SessionMenu caseId={detail.case_id} sessionId={s.session_id} currentTitle={s.title} />
                    </div>
                  ))
                )}
              </div>
            )}
          </div>

          <ParamLink
            href={hrefOpeningCaseData(params)}
            className={cn(
              "flex items-center gap-2 rounded-md px-2 py-1.5 text-sm",
              onCaseData ? "bg-muted text-foreground" : "text-foreground hover:bg-muted",
            )}
          >
            <Database className="size-4 shrink-0 text-muted-foreground" />
            Case Data
          </ParamLink>
        </div>

        <div className="border-t border-border p-1.5">
          <CaseMenu caseId={detail.case_id} currentName={detail.name} isAdmin={isAdmin} variant="row" />
        </div>
      </div>

      <ResizeHandle onPointerDown={onHandlePointerDown} label="Resize menu" />
    </>
  );
}
