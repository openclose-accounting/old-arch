import { currentUser } from "@clerk/nextjs/server";

import { ProfileForm } from "@/components/settings/profile-form";
import { localMode } from "@/lib/local-development";

// General > Profile. The only Settings page every role can reach — the gate is
// the layout's, and this adds none of its own.
export default async function ProfilePage() {
  if (localMode) return <section><h1 className="text-xl font-semibold">Local operator</h1><p>This installation uses one local identity. Sign-in and hosted account management are disabled.</p></section>;
  const user = await currentUser();

  return (
    <div className="flex flex-col gap-8">
      <ProfileForm
        initialFirstName={user?.firstName ?? ""}
        initialLastName={user?.lastName ?? ""}
        email={user?.primaryEmailAddress?.emailAddress ?? null}
      />
    </div>
  );
}
