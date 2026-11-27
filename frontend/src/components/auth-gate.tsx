"use client";

import { useCallback, useEffect, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { api, setAdminToken, type PrincipalInfo } from "@/lib/api";

export function AuthGate({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<"checking" | "authenticated" | "unauthenticated">("checking");
  const [principal, setPrincipal] = useState<PrincipalInfo | null>(null);
  const [productName, setProductName] = useState("OpenMeerkat");
  const [ssoUrl, setSsoUrl] = useState<string | null>(null);
  const [ssoProvider, setSsoProvider] = useState<string>("SSO");
  const [tokenInput, setTokenInput] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const checkAuth = useCallback(async () => {
    try {
      const me = await api.currentPrincipal();
      setPrincipal(me);
      setStatus("authenticated");
      setError(null);
    } catch {
      setPrincipal(null);
      setStatus("unauthenticated");
    }
  }, []);

  useEffect(() => {
    checkAuth();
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
  }, [checkAuth]);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = tokenInput.trim();
    if (!trimmed) {
      setError("Enter your Admin or API token to sign in.");
      return;
    }
    setSubmitting(true);
    setError(null);
    setAdminToken(trimmed);
    try {
      const me = await api.currentPrincipal();
      setPrincipal(me);
      setTokenInput("");
      setStatus("authenticated");
    } catch {
      setAdminToken("");
      setError("Invalid or revoked token. Please check your credentials and try again.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleLogout = () => {
    setAdminToken("");
    setPrincipal(null);
    setStatus("unauthenticated");
  };

  if (status === "checking") {
    return (
      <div className="flex min-h-screen items-center justify-center p-6">
        <p className="text-sm text-muted-foreground">Verifying session…</p>
      </div>
    );
  }

  if (status === "unauthenticated") {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background p-6">
        <Card className="w-full max-w-md">
          <CardHeader className="space-y-1">
            <div className="flex items-center justify-between">
              <CardTitle className="text-xl">{productName}</CardTitle>
              <Badge variant="outline">Sign In</Badge>
            </div>
            <p className="text-sm text-muted-foreground">
              Enter your operator or API token to access this Hub.
            </p>
          </CardHeader>
          <CardContent className="space-y-4">
            <form onSubmit={handleLogin} className="space-y-3">
              <div className="space-y-1.5">
                <label htmlFor="hub-login-token" className="text-xs font-medium text-muted-foreground">
                  Access Token
                </label>
                <Input
                  id="hub-login-token"
                  type="password"
                  autoComplete="current-password"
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
                {submitting ? "Signing in…" : "Sign In"}
              </Button>
            </form>

            {ssoUrl && (
              <div className="border-t pt-4">
                <a href={ssoUrl} className="block">
                  <Button type="button" variant="outline" className="w-full">
                    Continue with {ssoProvider}
                  </Button>
                </a>
              </div>
            )}

            <p className="text-center text-xs text-muted-foreground">
              Protected by Hub RBAC ·{" "}
              <a href="https://openmeerkat.com" className="underline underline-offset-2">
                openmeerkat.com
              </a>
            </p>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <>
      {principal && principal.label !== "anonymous" && (
        <div className="border-b border-border/60 bg-muted/30 px-6 py-1.5 text-xs">
          <div className="mx-auto flex max-w-7xl items-center justify-between gap-2">
            <span className="text-muted-foreground">
              Signed in as <strong className="text-foreground">{principal.label}</strong>{" "}
              <Badge variant="outline" className="ml-1 text-[10px] uppercase">
                {principal.role}
              </Badge>
            </span>
            <Button variant="ghost" size="sm" className="h-6 px-2 text-xs" onClick={handleLogout}>
              Sign out
            </Button>
          </div>
        </div>
      )}
      {children}
    </>
  );
}
