"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { FirstPartyAuthCard } from "@/components/first-party-auth-card";
import { api } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [productName, setProductName] = useState("OpenMeerkat");

  useEffect(() => {
    const checkAndRedirect = () => {
      api
        .currentPrincipal()
        .then(() => router.replace("/portal"))
        .catch(() => {});
    };
    checkAndRedirect();
    window.addEventListener("meerkat:auth-changed", checkAndRedirect);
    api
      .branding()
      .then((b) => {
        if (b?.product_name) setProductName(b.product_name);
      })
      .catch(() => {});
    return () => {
      window.removeEventListener("meerkat:auth-changed", checkAndRedirect);
    };
  }, [router]);

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-6">
      <Card className="w-full max-w-md">
        <CardHeader className="space-y-1">
          <div className="flex items-center justify-between">
            <CardTitle className="text-xl">{productName}</CardTitle>
            <Badge variant="outline">Account Portal</Badge>
          </div>
          <p className="text-sm text-muted-foreground">
            Sign in to manage your devices, billing plan, and fleet dashboard.
          </p>
        </CardHeader>
        <CardContent>
          <FirstPartyAuthCard
            defaultIntent="signin"
            allowTokenTab
            returnTo="/portal"
            onAuthenticated={() => router.push("/portal")}
          />
        </CardContent>
      </Card>
    </main>
  );
}
