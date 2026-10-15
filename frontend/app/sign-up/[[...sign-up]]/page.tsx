import { SignUp } from "@clerk/nextjs";
import { redirect } from "next/navigation";
import { localMode } from "@/lib/local-development";

export default function SignUpPage() {
  if (localMode) redirect("/");
  return (
    <main className="flex flex-1 items-center justify-center p-8">
      {/* New accounts land where they can create/join an organization, not on
          an empty dashboard. */}
      <SignUp forceRedirectUrl="/select-organization" />
    </main>
  );
}
