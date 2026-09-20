import type { Metadata } from "next";
import Link from "next/link";
import Script from "next/script";
import "./globals.css";
import { Geist_Mono, Newsreader, Ubuntu } from "next/font/google";
import { cn } from "@/lib/utils";
import { ClerkProvider, Show } from "@clerk/nextjs";

import { AppMenu } from "@/components/shell/app-menu";
import { THEME_BOOT_SCRIPT } from "@/lib/theme";
import { COMPANY_NAME } from "@/lib/brand";

const geistMono = Geist_Mono({subsets:['latin'],variable:'--font-geist-mono'});
// Intellectual serif for assistant/agent text (Newsreader ≈ Tiempos editorial),
// ported from agentic-research's `--font-claire` — see chat-pane.tsx.
const claireSerif = Newsreader({
  variable: "--font-claire-serif",
  subsets: ["latin"],
  weight: ["400", "600", "700"],
  display: "swap",
});
// Body + heading typeface — replaces Geist Sans everywhere. Bound to
// `--font-sans` itself (not a separate variable) since that's the slot
// `@theme inline` in globals.css already forwards into the `font-sans`
// utility and `html`'s base styles.
const ubuntu = Ubuntu({
  variable: "--font-sans",
  subsets: ["latin"],
  weight: ["400", "500", "700"],
});

export const metadata: Metadata = {
  title: COMPANY_NAME,
  description: "Evidence-first reconciliation workspace",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    // suppressHydrationWarning: THEME_BOOT_SCRIPT below deliberately adds/removes
    // `dark` on this element before React hydrates, which otherwise reads as a
    // server/client mismatch on every load — the class difference is the whole
    // point, not a bug (the same tradeoff next-themes documents for this pattern).
    <html
      lang="en"
      suppressHydrationWarning
      className={cn("font-sans", geistMono.variable, claireSerif.variable, ubuntu.variable)}
    >
      {/* A column that is at least one viewport tall: pages take the space
          under the header with `flex-1` rather than `min-h-screen`, which
          stacked a full viewport UNDER the header and always scrolled. The case
          workspace, which must fit exactly, subtracts `--app-header-h`. */}
      <body className="flex min-h-dvh flex-col [--app-header-h:3rem]">
        {/* Runs before anything else in <body> paints — a synchronous inline
            script blocks rendering of its later siblings, which is what
            keeps the page from flashing light before switching to dark
            (`lib/theme.ts`). Must stay the first thing here. */}
        <Script id="openclose-theme-boot" strategy="beforeInteractive">
          {THEME_BOOT_SCRIPT}
        </Script>
        {/* signInUrl/signUpUrl: without them Clerk's buttons and redirects go to
            its hosted Account Portal, while the page gates sent people to this
            app's own `/sign-in` — two different sign-in screens for one app.
            (`proxy.ts` sets the same pair for middleware redirects.) */}
        <ClerkProvider
          signInUrl="/sign-in"
          signUpUrl="/sign-up"
          signInFallbackRedirectUrl="/"
          signUpFallbackRedirectUrl="/select-organization"
        >
          {/* Signed-in only. Signed out, every page is a sign-in surface of its
              own (the landing page, Clerk's forms), and a header offering
              "Sign in" above a sign-in form was a second, redundant copy. */}
          <Show when="signed-in">
            <header className="flex h-(--app-header-h) shrink-0 items-center justify-between gap-3 border-b px-4">
              <div className="flex items-center gap-2">
                <Link href="/" className="font-heading text-sm font-semibold">
                  {COMPANY_NAME}
                </Link>
                {/* Case-page controls (nav toggle, period) portal in here from
                    `CaseHeader` — see `header-portal.tsx`. Empty and hidden on
                    every other page. */}
                <div id="header-case-left" className="flex items-center gap-2 empty:hidden" />
              </div>
              <div className="flex items-center gap-2">
                {/* Case-page pane toggles (file/chat icons) portal in here from
                    `ContentToolbar`. Empty and hidden outside the chat view. */}
                <div id="header-case-right" className="flex items-center gap-2 empty:hidden" />
                {/* One control, not two. Clerk's `<OrganizationSwitcher>`
                    and `<UserButton>` both lived here and both opened settings
                    surfaces of their own that competed with `/settings`; the
                    organization you are in is now the first line of this menu.
                    See `app-menu.tsx`. */}
                <AppMenu />
              </div>
            </header>
          </Show>
          {children}
        </ClerkProvider>
      </body>
    </html>
  );
}
