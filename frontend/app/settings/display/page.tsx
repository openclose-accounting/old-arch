import { Section } from "@/components/settings/section";
import { ThemeToggle } from "@/components/settings/theme-toggle";

// General > Display. A device preference, not account state — this page
// calls no action and no backend route; `ThemeToggle` writes straight to
// `localStorage` (`lib/theme.ts`).
export default function DisplayPage() {
  return (
    <div className="flex flex-col gap-8">
      <Section
        title="Theme"
        description="Choose how Tax audit looks on this device. System follows your OS setting."
      >
        <ThemeToggle />
      </Section>
    </div>
  );
}
