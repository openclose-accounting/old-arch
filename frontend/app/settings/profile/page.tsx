import { currentUser } from "@clerk/nextjs/server";

import { ProfileForm } from "@/components/settings/profile-form";

// General > Profile. The only Settings page every role can reach — the gate is
// the layout's, and this adds none of its own.
export default async function ProfilePage() {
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
