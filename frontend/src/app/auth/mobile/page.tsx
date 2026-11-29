"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { CheckCircle2, ExternalLink, ShieldCheck } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ClerkMobileAuthBridge, isClerkEnabled } from "@/components/clerk-provider-bridge";

function MobileAuthContent() {
  const searchParams = useSearchParams();
  const stateParam = (searchParams.get("state") || "").trim();
  const isCircleApp = (searchParams.get("app") || "").trim().toLowerCase() === "circle";
  const appLabel = isCircleApp ? "Meerkat Circle" : "OpenMeerkat";
  const [done, setDone] = useState<{
    email: string;
    tenantName: string;
    redirectUrl: string;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleCompleted = useCallback(
    (info: { email: string; tenantName: string; redirectUrl: string }) => {
      setError(null);
      setDone(info);
    },
    [],
  );

  const handleError = useCallback((msg: string) => {
    setError(msg);
  }, []);

  // Automatically trigger the native app deep-link (dismisses ASWebAuthenticationSession on iOS
  // and returns to the app on Android; desktop users complete automatically via polling).
  useEffect(() => {
    if (!done?.redirectUrl) return;
    const timer = setTimeout(() => {
      window.location.href = done.redirectUrl;
    }, 250);
    return () => clearTimeout(timer);
  }, [done]);

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-4 sm:p-6">
      <Card className="w-full max-w-md">
        <CardHeader className="space-y-1">
          <div className="flex items-center justify-between">
            <CardTitle className="flex items-center gap-2 text-lg">
              <ShieldCheck className="h-5 w-5 text-emerald-400" />
              {appLabel} App Sign-In
            </CardTitle>
            <Badge variant="outline">
              {isCircleApp ? "Friends & Family" : "Mobile & Desktop"}
            </Badge>
          </div>
          <p className="text-xs text-muted-foreground">
            Sign in with Google, Apple, GitHub, or email to connect your {appLabel} app automatically.
          </p>
        </CardHeader>
        <CardContent className="space-y-4">
          {!stateParam ? (
            <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
              Missing sign-in session. Please launch sign-in from the {appLabel} app.
            </p>
          ) : !isClerkEnabled ? (
            <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
              Clerk sign-in is not configured on this Hub. Use Email &amp; Password inside the {appLabel} app.
            </p>
          ) : done ? (
            <div className="space-y-4 py-2 text-center">
              <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-emerald-500/15 text-emerald-400">
                <CheckCircle2 className="h-7 w-7" />
              </div>
              <div className="space-y-1">
                <p className="text-base font-semibold text-foreground">You&apos;re signed in!</p>
                <p className="text-xs text-muted-foreground">
                  Connected <strong>{done.email}</strong> ({done.tenantName}). Returning you to the{" "}
                  {appLabel} app…
                </p>
              </div>
              <a href={done.redirectUrl} className="block">
                <Button className="w-full">
                  Open {appLabel} App
                  <ExternalLink className="ml-1.5 h-4 w-4" />
                </Button>
              </a>
              <p className="text-[11px] text-muted-foreground">
                On Windows or macOS, you can also close this tab — your {appLabel} app signs in automatically.
              </p>
            </div>
          ) : (
            <>
              {error && (
                <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                  {error}
                </p>
              )}
              <ClerkMobileAuthBridge
                stateParam={stateParam}
                onCompleted={handleCompleted}
                onError={handleError}
              />
            </>
          )}
        </CardContent>
      </Card>
    </main>
  );
}

export default function MobileAuthPage() {
  return (
    <Suspense
      fallback={
        <main className="flex min-h-screen items-center justify-center bg-background p-6 text-sm text-muted-foreground">
          Loading sign-in…
        </main>
      }
    >
      <MobileAuthContent />
    </Suspense>
  );
}
