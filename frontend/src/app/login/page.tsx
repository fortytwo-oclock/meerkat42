"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { api, setAdminToken } from "@/lib/api";
import { ClerkSignInWidget, isClerkEnabled } from "@/components/clerk-provider-bridge";

export default function LoginPage() {
  const router = useRouter();
  const [productName, setProductName] = useState("OpenMeerkat");
  const [ssoUrl, setSsoUrl] = useState<string | null>(null);
  const [ssoProvider, setSsoProvider] = useState("SSO");
  const [mode, setMode] = useState<"account" | "token">("account");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [tokenInput, setTokenInput] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
    api
      .ssoConfig()
      .then((s) => {
        if (s?.enabled && s.authorization_endpoint) {
          setSsoUrl("/api/v1/sso/login");
          setSsoProvider(s.provider_name || "SSO");
        }
      })
      .catch(() => {});
    return () => {
      window.removeEventListener("meerkat:auth-changed", checkAndRedirect);
    };
  }, [router]);

  async function onAccountSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.loginAccount({ email: email.trim(), password });
      setAdminToken(res.token);
      router.push("/portal");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid email or password.");
    } finally {
      setSubmitting(false);
    }
  }

  async function onTokenSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = tokenInput.trim();
    if (!trimmed) {
      setError("Enter your API or Admin token.");
      return;
    }
    setSubmitting(true);
    setError(null);
    setAdminToken(trimmed);
    try {
      await api.currentPrincipal();
      router.push("/portal");
    } catch {
      setAdminToken("");
      setError("Invalid or revoked token.");
    } finally {
      setSubmitting(false);
    }
  }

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
        <CardContent className="space-y-4">
          <div className="grid grid-cols-2 gap-1 rounded-md border bg-muted/40 p-1 text-xs">
            <button
              type="button"
              onClick={() => {
                setMode("account");
                setError(null);
              }}
              className={`rounded py-1.5 font-medium transition-colors ${
                mode === "account"
                  ? "bg-background text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {isClerkEnabled ? "Account / Social" : "Email & Password"}
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("token");
                setError(null);
              }}
              className={`rounded py-1.5 font-medium transition-colors ${
                mode === "token"
                  ? "bg-background text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              API / Admin Token
            </button>
          </div>

          {mode === "account" ? (
            isClerkEnabled ? (
              <ClerkSignInWidget />
            ) : (
              <form onSubmit={onAccountSubmit} className="space-y-3">
                <div className="space-y-1.5">
                  <label htmlFor="login-email" className="text-xs font-medium text-muted-foreground">
                    Email
                  </label>
                  <Input
                    id="login-email"
                    type="email"
                    autoComplete="email"
                    placeholder="you@example.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                    autoFocus
                  />
                </div>
                <div className="space-y-1.5">
                  <label htmlFor="login-password" className="text-xs font-medium text-muted-foreground">
                    Password
                  </label>
                  <Input
                    id="login-password"
                    type="password"
                    autoComplete="current-password"
                    placeholder="••••••••"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                  />
                </div>
                {error && (
                  <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                    {error}
                  </p>
                )}
                <Button type="submit" className="w-full" disabled={submitting}>
                  {submitting ? "Signing in…" : "Sign In"}
                </Button>
              </form>
            )
          ) : (
            <form onSubmit={onTokenSubmit} className="space-y-3">
              <div className="space-y-1.5">
                <label htmlFor="login-token" className="text-xs font-medium text-muted-foreground">
                  Access Token
                </label>
                <Input
                  id="login-token"
                  type="password"
                  placeholder="omk_admin_… or cpt_…"
                  value={tokenInput}
                  onChange={(e) => setTokenInput(e.target.value)}
                  autoFocus
                />
              </div>
              {error && (
                <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                  {error}
                </p>
              )}
              <Button type="submit" className="w-full" disabled={submitting}>
                {submitting ? "Signing in…" : "Sign In with Token"}
              </Button>
            </form>
          )}

          {ssoUrl && (
            <div className="border-t pt-4">
              <a href={ssoUrl} className="block">
                <Button type="button" variant="outline" className="w-full">
                  Continue with {ssoProvider}
                </Button>
              </a>
            </div>
          )}

          {!isClerkEnabled && (
            <div className="flex items-center justify-between border-t pt-3 text-xs text-muted-foreground">
              <span>Need an account?</span>
              <Link href="/signup" className="font-medium text-primary underline underline-offset-2">
                Create workspace →
              </Link>
            </div>
          )}
        </CardContent>
      </Card>
    </main>
  );
}
