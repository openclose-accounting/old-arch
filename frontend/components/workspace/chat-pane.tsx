"use client";

import { useEffect, useRef, useState, useTransition } from "react";
import { useRouter } from "next/navigation";

import { Clock, Loader2, Square } from "lucide-react";

import { sendTurn, stopSessionAction } from "@/app/case/[id]/actions";
import { Button } from "@/components/ui/button";
import { ParamLink } from "@/components/workspace/param-link";
import type { ChatResponse, Progress, Reference, TurnRow } from "@/lib/types";
import { hrefForReference, type QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

// Right pane — the conversation.
//
// A client component because two things here are live: the composer, and the
// reply arriving in chunks. Everything else on the page is server-rendered.

// `reAct.md` measures ~200 chunks in ten seconds for one reply, so this polls
// fast while a reply is open and stops entirely when none is. Polling rather
// than LISTEN/NOTIFY is forced: `routing.md` T-05 rules that mechanism out on
// Neon (scale-to-zero kills listeners; pooled connections have no session
// features). See spec2 F-03 — SSE is the other candidate.
const STREAM_POLL_MS = 700;

function ReferenceChips({
  references,
  params,
}: {
  references: Reference[];
  params: QueryParams;
}) {
  if (references.length === 0) return null;
  return (
    <div className="mt-1.5 flex flex-wrap gap-1">
      {references.map((r) => {
        const href = hrefForReference(params, r);
        const label = `${r.ref_type}:${r.ref_id}`;
        return href ? (
          <ParamLink
            key={label}
            href={href}
            className="rounded-md bg-muted px-1.5 py-0.5 text-xs text-muted-foreground hover:text-foreground"
          >
            {r.ref_id}
          </ParamLink>
        ) : (
          <span
            key={label}
            className="rounded-md bg-muted px-1.5 py-0.5 text-xs text-muted-foreground"
          >
            {r.ref_id}
          </span>
        );
      })}
    </div>
  );
}

function Bubble({
  children,
  mine,
}: {
  children: React.ReactNode;
  mine?: boolean;
}) {
  return (
    <div
      className={cn(
        "max-w-[85%] rounded-xl px-3 py-2 text-sm whitespace-pre-wrap",
        mine ? "self-end bg-primary text-primary-foreground" : "self-start bg-muted",
      )}
    >
      {children}
    </div>
  );
}

// One line per category the orchestrator can act in — `activity.py`'s own
// vocabulary, not invented here. `think` is deliberately absent: it renders
// as plain text, no label, in the switch below.
const CATEGORY_LABEL: Record<string, string> = {
  retrieve: "Retrieving",
  plan: "Updating plan",
  dispatch: "Dispatching",
  ask: "Asking",
  reply: "Drafting reply",
};

// The live activity feed — one line per tool call (or reasoning note), oldest
// first, exactly as `loop.py` made them. `think` entries (no tool attached)
// render as plain text; everything else gets its category bolded ahead of
// the description, per `activity.py`'s `describe()`. The trailing spinner is
// the only "is this live" cue this panel needs — it is only ever rendered
// while `chat.working` is true, so its presence already means so.
function ProgressPanel({ progress }: { progress: Progress }) {
  if (progress.activity.length === 0) return null;
  return (
    <div className="self-start max-w-[92%] rounded-xl border border-border bg-muted/50 px-3 py-2">
      <div className="flex flex-col gap-1">
        {progress.activity.map((a, i) => (
          <p key={i} className="text-xs text-muted-foreground">
            {a.category === "think" ? (
              a.description
            ) : (
              <>
                <span className="font-medium text-foreground">
                  {CATEGORY_LABEL[a.category] ?? a.category}
                </span>{" "}
                {a.description}
              </>
            )}
          </p>
        ))}
        <Loader2 className="mt-0.5 size-3.5 animate-spin text-muted-foreground" />
      </div>
    </div>
  );
}

// Re-renders `ResponseTimer` once a second while `active`, so its elapsed
// count ticks — purely a render trigger, it holds no time itself.
function useTick(active: boolean) {
  const [, setTick] = useState(0);
  useEffect(() => {
    if (!active) return;
    const interval = setInterval(() => setTick((t) => t + 1), 1000);
    return () => clearInterval(interval);
  }, [active]);
}

// Timed off the turn's own `created_at` — the moment the message was
// received — not off when this component happened to mount. A page refresh
// re-fetches the same `chat` and recomputes the same elapsed time, so the
// clock survives a reload instead of restarting at 0. While `chat.working`
// it counts up against "now"; once a reply lands, it freezes at
// `reply.created_at - turn.created_at`, which is fixed forever after.
function ResponseTimer({ chat }: { chat: ChatResponse | null }) {
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  useTick(!!chat?.working && mounted);

  if (!chat) return null;
  const lastUserTurn = chat.turns.findLast((t) => t.type === "user");
  if (!lastUserTurn) return null;

  const startedAt = new Date(lastUserTurn.created_at).getTime();

  if (chat.working) {
    // The first render must match SSR. Date.now() is only read after mount;
    // otherwise the dev overlay reports a hydration mismatch on every active
    // response.
    const elapsedSec = mounted
      ? Math.max(0, Math.floor((Date.now() - startedAt) / 1000))
      : null;
    return (
      <p className="flex items-center gap-1 text-xs text-muted-foreground tabular-nums">
        <Clock className="size-3" />
        Responding {elapsedSec === null ? "…" : `${elapsedSec}s`}
      </p>
    );
  }

  const reply = Object.values(chat.replies).find((r) => r.answers_turn === lastUserTurn.turn_id);
  if (!reply) return null;

  const elapsedSec = Math.max(
    0,
    Math.round((new Date(reply.created_at).getTime() - startedAt) / 1000),
  );
  return (
    <p className="flex items-center gap-1 text-xs text-muted-foreground tabular-nums">
      <Clock className="size-3" />
      Responded in {elapsedSec}s
    </p>
  );
}

export function ChatPane({
  caseId,
  sessionId,
  initial,
  params,
}: {
  caseId: string;
  sessionId: string | null;
  initial: ChatResponse | null;
  params: QueryParams;
}) {
  const router = useRouter();
  const [chat, setChat] = useState<ChatResponse | null>(initial);
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  // Separate from `pending` (the composer's own send-in-flight state): the two
  // buttons are never both actionable at once — Stop only shows while
  // `chat.working`, by which point any earlier send has already resolved —
  // but sharing one flag would still disable the wrong button's label while
  // the other's action is in flight.
  const [stopping, startStopTransition] = useTransition();
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => setChat(initial), [initial]);

  // Refresh the server-rendered tree while a turn is in flight — working the
  // plan (`progress`) or streaming the reply (`streaming`). The workspace pane
  // changes at the same time a reply lands — new recon results, closed
  // questions — so refreshing the route is what keeps the two panes agreeing.
  //
  // IN FLIGHT ONLY, which is what the note at the top of this file always said
  // ("stops entirely when none is") and what the code did not do: it fell back
  // to a 4s poll that never ended. `router.refresh()` re-renders the WHOLE
  // route — seven queries and, in dev, the best part of a second — so an idle
  // case re-rendered forever, pinning the dev server's CPU and, worse, racing
  // the user: a refresh started before a click could land after it and put the
  // previous session's tree back, which reads as "I clicked another chat and
  // nothing happened".
  //
  // `chat.working`, not `streaming`/`progress` — both of those are null in the
  // gap between "turn posted" and "the orchestrator's first round commits",
  // and polling on them leaves that gap with no timer running at all: once
  // stopped, nothing tells the client work has started, so a turn posted into
  // an idle pane could sit there forever with the reply already sitting in
  // the database. `working` is server-computed off `turns.handled_by` and
  // stays true across exactly that gap.
  //
  // `visibilityState` guards the rest: a backgrounded tab still fires
  // intervals, and a case left open in another window has no reason to keep
  // re-rendering. It resumes on the next tick when the tab is focused again.
  const inFlight = !!chat?.working;
  useEffect(() => {
    if (!sessionId || !inFlight) return;
    const interval = setInterval(() => {
      if (document.visibilityState === "visible") router.refresh();
    }, STREAM_POLL_MS);
    return () => clearInterval(interval);
  }, [sessionId, inFlight, router]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [chat?.turns.length, chat?.streaming?.chunks.length, chat?.progress]);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!sessionId || !text.trim()) return;
    const body = text;
    setText("");
    setError(null);
    startTransition(async () => {
      const res = await sendTurn(caseId, sessionId, { text: body });
      if (!res.ok) {
        setError(res.error);
        setText(body);
      }
    });
  }

  function stop() {
    if (!sessionId) return;
    startStopTransition(async () => {
      const res = await stopSessionAction(caseId, sessionId);
      if (!res.ok) setError(res.error);
      // The turn is already concluded server-side; show it now, not a poll later.
      else router.refresh();
    });
  }

  const streamingText = chat?.streaming?.done
    ? null
    : chat?.streaming?.chunks.map((c) => c.text).join("");

  return (
    <div className="flex h-full flex-col overflow-hidden border-l border-border">
      <div className="flex-1 overflow-auto p-3">
        {!sessionId ? (
          <p className="text-sm text-muted-foreground">
            No conversation on this case yet.
          </p>
        ) : (
          <div className="flex flex-col gap-3">
            {chat?.compaction && (
              <p className="text-center text-xs text-muted-foreground">
                earlier turns summarised ·{" "}
                {chat.compaction.covers_turns.join(" – ")}
              </p>
            )}

            {chat?.turns.map((t) => (
              <Turn key={t.turn_id} turn={t} chat={chat} params={params} />
            ))}

            {/* Chunks while the reply is open; the stored fold once it closes.
                Never both — `reply` is what the critic passed, and
                re-concatenating chunks for a closed reply would render prose
                that was never approved. */}
            {!streamingText && chat?.progress && <ProgressPanel progress={chat.progress} />}
            {streamingText && <Bubble>{streamingText}</Bubble>}

            <div ref={bottom} />
          </div>
        )}
      </div>

      <form onSubmit={submit} className="flex flex-col gap-2 border-t border-border p-3">
        {error && <p className="text-xs text-destructive">{error}</p>}
        {sessionId && chat?.working && (
          <div className="flex items-center justify-between gap-2">
            <ResponseTimer chat={chat} />
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={stop}
              disabled={stopping}
            >
              <Square className="size-3" />
              {stopping ? "Stopping…" : "Stop"}
            </Button>
          </div>
        )}
        {sessionId && !chat?.working && <ResponseTimer chat={chat} />}
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) submit(e);
          }}
          disabled={!sessionId || pending}
          placeholder={sessionId ? "Ask about this case…" : "Start a conversation first"}
          rows={2}
          className="resize-none rounded-lg border border-border bg-background px-3 py-2 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50"
        />
        {inFlight ? (
          <Button type="button" size="sm" variant="outline" onClick={stop} disabled={stopping}>
            {stopping ? "Stopping…" : "Stop"}
          </Button>
        ) : (
          <Button type="submit" size="sm" disabled={!sessionId || pending || !text.trim()}>
            {pending ? "Sending…" : "Send"}
          </Button>
        )}
      </form>
    </div>
  );
}

function Turn({
  turn,
  chat,
  params,
}: {
  turn: TurnRow;
  chat: ChatResponse;
  params: QueryParams;
}) {
  if (turn.type === "user") {
    return <Bubble mine>{turn.text}</Bubble>;
  }

  if (turn.type === "assistant") {
    // A `turns` row carries a `reply_id`, never the prose — the reply itself
    // lives in `orch_submitTo_user` and is resolved here.
    const reply = turn.reply_id ? chat.replies[turn.reply_id] : undefined;
    if (!reply) return null;
    return (
      <div className="self-start">
        <Bubble>{reply.reply}</Bubble>
        <ReferenceChips references={reply.references} params={params} />
      </div>
    );
  }

  return (
    <p className="self-center text-xs text-muted-foreground">
      {turn.event?.replace(/_/g, " ")}
    </p>
  );
}
