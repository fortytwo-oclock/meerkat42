"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { FirstPartyAuthCard } from "@/components/first-party-auth-card";
import { api } from "@/lib/api";

export default function SignupPage() {
  const router = useRouter();

  useEffect(() => {
    api
      .currentPrincipal()
      .then(() => router.replace("/portal"))
      .catch(() => {});
  }, [router]);

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-6">
      <Card className="w-full max-w-md">
        <CardHeader className="space-y-1">
          <div className="flex items-center justify-between">
            <CardTitle className="text-xl">Create your OpenMeerkat Workspace</CardTitle>
            <Badge variant="outline">Get Started</Badge>
          </div>
          <p className="text-sm text-muted-foreground">
            Creates an isolated workspace with first-party sign-in. Start monitoring immediately
            and add Passkeys or Authenticator 2FA anytime.
          </p>
        </CardHeader>
        <CardContent>
          <FirstPartyAuthCard
            defaultIntent="signup"
            allowTokenTab={false}
            returnTo="/portal"
            onAuthenticated={() => router.push("/portal")}
          />
        </CardContent>
      </Card>
    </main>
  );
}
