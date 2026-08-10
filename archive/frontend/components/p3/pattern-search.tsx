"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { hrefSettingParam } from "@/lib/url";

// free-text search (template + samples) and measure typeahead — the two
// filters that need a text box rather than a link toggle, per p3-spec
// §Screen 1. Debounced so every keystroke doesn't trigger a navigation.
export function PatternSearch() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();

  const [q, setQ] = useState(searchParams.get("q") ?? "");
  const [measure, setMeasure] = useState(searchParams.get("measure") ?? "");
  const qRef = useRef(q);
  const measureRef = useRef(measure);
  qRef.current = q;
  measureRef.current = measure;
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    setQ(searchParams.get("q") ?? "");
    setMeasure(searchParams.get("measure") ?? "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams.toString()]);

  function scheduleNavigate() {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => {
      const params = Object.fromEntries(searchParams.entries());
      let href = hrefSettingParam(params, "q", qRef.current);
      const merged = Object.fromEntries(new URLSearchParams(href.slice(1)).entries());
      href = hrefSettingParam(merged, "measure", measureRef.current);
      router.replace(`${pathname}${href}`);
    }, 300);
  }

  return (
    <div className="flex items-center gap-3 text-xs">
      <input
        type="text"
        placeholder="measure typeahead…"
        value={measure}
        onChange={(e) => {
          setMeasure(e.target.value);
          scheduleNavigate();
        }}
        className="w-40 rounded border border-border bg-background px-2 py-1 outline-none focus-visible:border-ring"
      />
      <input
        type="text"
        placeholder="🔍 search template / sample"
        value={q}
        onChange={(e) => {
          setQ(e.target.value);
          scheduleNavigate();
        }}
        className="w-56 rounded border border-border bg-background px-2 py-1 outline-none focus-visible:border-ring"
      />
    </div>
  );
}
