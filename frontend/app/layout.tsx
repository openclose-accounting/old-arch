import type { Metadata } from "next";
import "./globals.css";
import { Geist } from "next/font/google";
import { cn } from "@/lib/utils";
import {
  ClerkProvider,
  OrganizationSwitcher,
  Show,
  SignInButton,
  SignUpButton,
  UserButton,
} from "@clerk/nextjs";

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
      <body>
        <ClerkProvider>
          <header className="flex items-center justify-end gap-3 border-b px-4 py-2">
            <Show when="signed-out">
              <SignInButton />
              <SignUpButton />
            </Show>
            <Show when="signed-in">
              {/* the org switcher IS the tenant switcher — routing.md's `organization`.
                  hidePersonal: this app has no personal-account experience — every
                  gate (`lib/auth/require-organization.ts`) redirects a user with no
                  active org straight to `/select-organization`, so offering
                  "Personal account" here would be a choice that leads nowhere.
                  afterCreateOrganizationUrl: its built-in "Create organization"
                  action provisions nothing by itself (Clerk only knows name and
                  logo) — `/organizations` is where the new org waits out
                  `organization.created`'s background provisioning. */}
              <OrganizationSwitcher hidePersonal afterCreateOrganizationUrl="/organizations" />
              <UserButton />
            </Show>
          </header>
          {children}
        </ClerkProvider>
      </body>
    </html>
  );
}
