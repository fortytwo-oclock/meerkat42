"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { api, setAdminToken } from "@/lib/api";
import { ClerkSignUpWidget, isClerkEnabled } from "@/components/clerk-provider-bridge";

export default function SignupPage() {
  const router = useRouter();
  const [workspaceName, setWorkspaceName] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!isClerkEnabled) return;
    const onAuthChanged = () => {
      api
        .currentPrincipal()
        .then(() => router.replace("/portal"))
        .catch(() => {});
    };
    window.addEventListener("meerkat:auth-changed", onAuthChanged);
    return () => {
      window.removeEventListener("meerkat:auth-changed", onAuthChanged);
    };
  }, [router]);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.registerAccount({
        email: email.trim(),
        password,
        workspace_name: workspaceName.trim() || undefined,
        display_name: displayName.trim() || undefined,
      });
      setAdminToken(res.token);
      router.push("/portal");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create account.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-6">
      <Card className="w-full max-w-md">
        <CardHeader className="space-y-1">
          <div className="flex items-center justify-between">
            <CardTitle className="text-xl">Create your OpenMeerkat Workspace</CardTitle>
            <Badge variant="outline">Get Started</Badge>
          </div>
          <p className="text-sm text-muted-foreground">
            Creates an isolated workspace with randomized per-account credentials. Start monitoring
            immediately and scale device limits anytime.
          </p>
        </CardHeader>
        <CardContent className="space-y-4">
          {isClerkEnabled ? (
            <ClerkSignUpWidget />
          ) : (
            <>
              <form onSubmit={onSubmit} className="space-y-3">
                <div className="space-y-1.5">
                  <label htmlFor="signup-workspace" className="text-xs font-medium text-muted-foreground">
                    Workspace / Fleet Name
                  </label>
                  <Input
                    id="signup-workspace"
                    placeholder="Home Lab, Acme IT, Studio Fleet…"
                    value={workspaceName}
                    onChange={(e) => setWorkspaceName(e.target.value)}
                    autoFocus
                  />
                </div>
                <div className="space-y-1.5">
                  <label htmlFor="signup-name" className="text-xs font-medium text-muted-foreground">
                    Your Name
                  </label>
                  <Input
                    id="signup-name"
                    placeholder="Alex Rivera"
                    value={displayName}
                    onChange={(e) => setDisplayName(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <label htmlFor="signup-email" className="text-xs font-medium text-muted-foreground">
                    Email Address
                  </label>
                  <Input
                    id="signup-email"
                    type="email"
                    autoComplete="email"
                    placeholder="you@example.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                  />
                </div>
                <div className="space-y-1.5">
                  <label htmlFor="signup-password" className="text-xs font-medium text-muted-foreground">
                    Password (min 8 characters)
                  </label>
                  <Input
                    id="signup-password"
                    type="password"
                    autoComplete="new-password"
                    placeholder="••••••••"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    minLength={8}
                    required
                  />
                </div>

                {error && (
                  <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                    {error}
                  </p>
                )}

                <Button type="submit" className="w-full" disabled={submitting}>
                  {submitting ? "Creating workspace…" : "Create Free Workspace"}
                </Button>
              </form>

              <div className="flex items-center justify-between border-t pt-3 text-xs text-muted-foreground">
                <span>Already have an account?</span>
                <Link href="/login" className="font-medium text-primary underline underline-offset-2">
                  Sign in →
                </Link>
              </div>
            </>
          )}
        </CardContent>
      </Card>
    </main>
  );
}
