import { SignInButton, SignUpButton } from "@clerk/nextjs";

import { Button } from "@/components/ui/button";

// What a signed-out visitor sees at `/`. Kept deliberately thin — this is an
// entry point, not marketing copy — since Clerk's own widgets do the actual
// sign-in/sign-up work once someone clicks through.
export function LandingPage() {
  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col items-center justify-center gap-6 p-8 text-center">
      <div className="flex flex-col gap-2">
        <h1 className="text-2xl font-semibold">Tax audit</h1>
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
    </main>
  );
}
