import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";
import { Geist } from "next/font/google";
import { cn } from "@/lib/utils";
import { ClerkProvider, OrganizationSwitcher, Show, UserButton } from "@clerk/nextjs";

const geist = Geist({subsets:['latin'],variable:'--font-sans'});

export const metadata: Metadata = {
  title: "tax audit",
  description: "Audit UI for the tax pipeline",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={cn("font-sans", geist.variable)}>
      {/* A column that is at least one viewport tall: pages take the space
          under the header with `flex-1` rather than `min-h-screen`, which
          stacked a full viewport UNDER the header and always scrolled. The case
          workspace, which must fit exactly, subtracts `--app-header-h`. */}
      <body className="flex min-h-dvh flex-col [--app-header-h:3rem]">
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
              <Link href="/" className="text-sm font-semibold">
                Tax audit
              </Link>
              <div className="flex items-center gap-3">
                {/* the org switcher IS the tenant switcher — routing.md's
                    `organization`. hidePersonal: this app has no
                    personal-account experience — every gate
                    (`lib/auth/require-organization.ts`) redirects a user with
                    no active org straight to `/select-organization`.
                    afterCreateOrganizationUrl: Clerk's "Create organization"
                    provisions nothing by itself — `/organizations` is where
                    the new org waits out provisioning. */}
                <OrganizationSwitcher
                  hidePersonal
                  afterCreateOrganizationUrl="/organizations"
                  afterSelectOrganizationUrl="/"
                />
                <UserButton />
              </div>
            </header>
          </Show>
          {children}
        </ClerkProvider>
      </body>
    </html>
  );
}
