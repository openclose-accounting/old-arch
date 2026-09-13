"use client";

import { useEffect, useState } from "react";
import { Monitor, Moon, Sun } from "lucide-react";

import { Button } from "@/components/ui/button";
import { getStoredTheme, setStoredTheme, type Theme } from "@/lib/theme";

const OPTIONS: { value: Theme; label: string; icon: typeof Sun }[] = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "System", icon: Monitor },
];

export function ThemeToggle() {
  // Undefined until mounted: the server always renders "system" selected
  // (there is no cookie or header this could read), and swapping to the
  // real stored value after hydration would otherwise flip the selected
  // button under the user's eyes. This just delays showing a selection by
  // one render — `THEME_BOOT_SCRIPT` in the root layout is what actually
  // keeps the PAGE itself from flashing the wrong theme.
  const [theme, setTheme] = useState<Theme | undefined>(undefined);

  useEffect(() => {
    setTheme(getStoredTheme());
  }, []);

  function choose(next: Theme) {
    setTheme(next);
    setStoredTheme(next);
  }

  return (
    <div className="inline-flex gap-1 rounded-lg border border-border bg-muted/40 p-1">
      {OPTIONS.map(({ value, label, icon: Icon }) => (
        <Button
          key={value}
          type="button"
          size="sm"
          variant={theme === value ? "default" : "ghost"}
          aria-pressed={theme === value}
          onClick={() => choose(value)}
          className="gap-1.5"
        >
          <Icon />
          {label}
        </Button>
      ))}
    </div>
  );
}
