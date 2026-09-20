import { SignInButton, SignUpButton } from "@clerk/nextjs";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { Logo } from "@/components/shell/logo";
import { COMPANY_NAME } from "@/lib/brand";

// What a signed-out visitor sees at `/`. Kept deliberately thin — this is an
// entry point, not marketing copy — since Clerk's own widgets do the actual
// sign-in/sign-up work once someone clicks through.
export function LandingPage() {
  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col items-center justify-center gap-6 p-8 text-center">
      <div className="flex flex-col items-center gap-4">
        {/* Inline SVG (not `<img>`) so `text-foreground` reaches its
            `fill="currentColor"` and the card flips dark-on-light /
            light-on-dark with the theme instead of disappearing on a
            near-black page. See `components/shell/logo.tsx`. */}
        <Logo className="w-56 aspect-[16/9] rounded-2xl text-foreground shadow-md" />
        <h1 className="sr-only">{COMPANY_NAME}</h1>
        <p className="text-sm text-muted-foreground">
          Sign in to your account, then continue to your organization.
        </p>
      </div>
      <div className="flex gap-3">
        <SignInButton>
          <Button variant="outline">Sign in</Button>
        </SignInButton>
        <SignUpButton>
          <Button>Sign up</Button>
        </SignUpButton>
      </div>
      <p className="max-w-sm text-xs leading-5 text-muted-foreground">
        OpenClose is software assistance, not Malaysian accounting, audit, tax, bookkeeping, or
        statutory-filing advice. See the <Link className="underline underline-offset-4" href="/legal/terms">Terms of Use</Link>{" "}
        and <Link className="underline underline-offset-4" href="/legal/privacy">Privacy Notice</Link>.
      </p>
    </main>
  );
}
