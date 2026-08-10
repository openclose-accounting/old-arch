import { SignUp } from "@clerk/nextjs";

export default function SignUpPage() {
  return (
    <main className="flex min-h-screen items-center justify-center p-8">
      {/* New accounts land in the wizard, not on an empty dashboard. */}
      <SignUp forceRedirectUrl="/onboarding" />
    </main>
  );
}
