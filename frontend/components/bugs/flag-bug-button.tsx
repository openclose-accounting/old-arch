"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { apiUrl } from "@/lib/api";
import type { BugCategory, BugRefs } from "@/lib/types";

// mirrors clientapi/bugs.py CATEGORIES — the server rejects anything else
const CATEGORIES: BugCategory[] = [
  "wrong_measure",
  "missing_registry_measure",
  "bad_hint",
  "bad_suggestion",
  "structural",
  "wrong_pairing",
  "catalogue_gap",
  "extraction_gap",
  "other",
];

// The 🐛 entry point on Pattern Detail, Tie Detail, and exception rows.
// Snapshot is captured server-side at create time — the dialog only asks
// for the human half (category + title + description).
export function FlagBugButton({
  caseId,
  refs,
  defaultCategory,
}: {
  caseId: string;
  refs: BugRefs;
  defaultCategory?: BugCategory;
}) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState<BugCategory>(defaultCategory ?? "other");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<string | null>(null);

  async function submit() {
    setPending(true);
    setError(null);
    try {
      const res = await fetch(apiUrl(`/cases/${caseId}/bugs`), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refs, category, title, description }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail ?? `POST failed: ${res.status}`);
      }
      const bug = await res.json();
      setCreated(bug.bug_id);
      setOpen(false);
      setTitle("");
      setDescription("");
      router.refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setPending(false);
    }
  }

  const refLabel = refs.pattern_id
    ? `pattern ${refs.pattern_id}`
    : refs.tie_id
      ? `tie ${refs.tie_id}`
      : `exception ${refs.exception_id}`;

  return (
    <span className="relative inline-block">
      <button
        onClick={() => setOpen(!open)}
        className="rounded border border-border px-2 py-1 text-xs hover:bg-accent"
      >
        🐛 Flag as bug
      </button>
      {created && !open && (
        <span className="ml-2 text-xs text-muted-foreground">filed {created} ✓</span>
      )}
      {open && (
        <div className="absolute bottom-full left-0 z-40 mb-1 w-96 space-y-2 rounded border border-border bg-background p-3 text-left shadow-lg">
          <div className="text-xs text-muted-foreground">
            New bug on <span className="font-mono">{refLabel}</span> — snapshot frozen automatically
          </div>
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value as BugCategory)}
            className="w-full rounded border border-border bg-background px-2 py-1 text-xs"
          >
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="title (required)"
            className="w-full rounded border border-border bg-background px-2 py-1 text-xs"
          />
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="description — what did you see, what should have happened"
            rows={3}
            className="w-full rounded border border-border bg-background px-2 py-1 text-xs"
          />
          {error && <div className="text-xs text-destructive">{error}</div>}
          <div className="flex gap-2">
            <button
              onClick={submit}
              disabled={pending || !title.trim()}
              className="rounded border border-border px-2 py-1 text-xs font-medium hover:bg-accent disabled:cursor-not-allowed disabled:opacity-50"
            >
              {pending ? "Filing…" : "File bug"}
            </button>
            <button
              onClick={() => setOpen(false)}
              className="rounded px-2 py-1 text-xs text-muted-foreground hover:text-foreground"
            >
              cancel
            </button>
          </div>
        </div>
      )}
    </span>
  );
}
