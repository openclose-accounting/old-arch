import { SignUp } from "@clerk/nextjs";

export default function SignUpPage() {
  return (
    <main className="flex flex-1 items-center justify-center p-8">
      {/* New accounts land where they can create/join an organization, not on
          an empty dashboard. */}
      <SignUp forceRedirectUrl="/select-organization" />
    </main>
  );
}
