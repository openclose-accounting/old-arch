"use client";

import { useRef, useState } from "react";

import { apiUrl } from "@/lib/api";
import type { CaseFileRow } from "@/lib/types";
import { cn } from "@/lib/utils";

// The chat composer's "@ to reference a file" autocomplete (Cursor/Claude
// style): typing "@" opens a filtered dropdown of the case's files;
// Tab/Enter accepts the highlighted suggestion and inserts it in place of
// the partial query, Arrow keys move the selection, Escape dismisses.
// Plain Enter (no open dropdown) sends the message; Shift+Enter inserts a
// newline.
export function MentionComposer({
  caseId,
  files,
  onOptimisticSend,
}: {
  caseId: string;
  files: CaseFileRow[];
  onOptimisticSend: (text: string, eventId: string) => void;
}) {
  const [value, setValue] = useState("");
  const [sending, setSending] = useState(false);
  const [suggestions, setSuggestions] = useState<CaseFileRow[]>([]);
  const [activeIndex, setActiveIndex] = useState(0);
  const [mentionStart, setMentionStart] = useState<number | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  function updateMentionState(text: string, cursor: number) {
    const before = text.slice(0, cursor);
    const match = before.match(/@([^\s@]*)$/);
    if (!match) {
      setSuggestions([]);
      setMentionStart(null);
      return;
    }
    const query = match[1].toLowerCase();
    const matches = files.filter((f) => f.file.toLowerCase().includes(query)).slice(0, 6);
    setSuggestions(matches);
    setMentionStart(cursor - match[0].length);
    setActiveIndex(0);
  }

  function handleChange(e: React.ChangeEvent<HTMLTextAreaElement>) {
    const text = e.target.value;
    setValue(text);
    updateMentionState(text, e.target.selectionStart ?? text.length);
  }

  function acceptSuggestion(file: CaseFileRow) {
    if (mentionStart === null || !textareaRef.current) return;
    const cursor = textareaRef.current.selectionStart ?? value.length;
    const before = value.slice(0, mentionStart);
    const after = value.slice(cursor);
    const inserted = `@${file.file} `;
    setValue(before + inserted + after);
    setSuggestions([]);
    setMentionStart(null);
    requestAnimationFrame(() => {
      const pos = before.length + inserted.length;
      textareaRef.current?.focus();
      textareaRef.current?.setSelectionRange(pos, pos);
    });
  }

  async function handleSend() {
    const text = value.trim();
    if (!text) return;
    setSending(true);
    const eventId = `ev-ui-${Date.now()}`;
    onOptimisticSend(text, eventId);
    setValue("");
    setSuggestions([]);
    try {
      await fetch(apiUrl(`/cases/${caseId}/recon/chat`), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ event_id: eventId, ts: new Date().toISOString(), raw_text: text }),
      });
    } finally {
      setSending(false);
    }
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (suggestions.length > 0) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setActiveIndex((i) => (i + 1) % suggestions.length);
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        setActiveIndex((i) => (i - 1 + suggestions.length) % suggestions.length);
        return;
      }
      if (e.key === "Tab" || e.key === "Enter") {
        e.preventDefault();
        acceptSuggestion(suggestions[activeIndex]);
        return;
      }
      if (e.key === "Escape") {
        setSuggestions([]);
        setMentionStart(null);
        return;
      }
    }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  }

  return (
    <div className="relative border-t border-border p-2">
      {suggestions.length > 0 && (
        <div className="absolute bottom-full left-2 right-2 mb-1 max-h-40 overflow-y-auto rounded-md border border-border bg-background shadow-lg">
          {suggestions.map((f, i) => (
            <button
              key={f.file}
              type="button"
              onMouseDown={(e) => {
                e.preventDefault();
                acceptSuggestion(f);
              }}
              className={cn(
                "block w-full truncate px-2 py-1.5 text-left text-xs",
                i === activeIndex ? "bg-muted" : "hover:bg-muted",
              )}
            >
              {f.file}
            </button>
          ))}
        </div>
      )}
      <div className="flex gap-2">
        <textarea
          ref={textareaRef}
          value={value}
          onChange={handleChange}
          onKeyDown={handleKeyDown}
          rows={2}
          placeholder="Message… @ to reference a file"
          className="flex-1 resize-none rounded-md border border-border bg-background px-2 py-1.5 text-sm outline-none focus:border-foreground"
        />
        <button
          type="button"
          onClick={handleSend}
          disabled={sending || !value.trim()}
          className="self-end rounded-md border border-border px-3 py-1.5 text-sm hover:bg-muted disabled:opacity-50"
        >
          Send
        </button>
      </div>
    </div>
  );
}
