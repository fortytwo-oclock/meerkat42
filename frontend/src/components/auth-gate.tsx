"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { api, setAdminToken, type PrincipalInfo } from "@/lib/api";
import {
  ClerkNavControls,
  ClerkSignInWidget,
  isClerkEnabled,
} from "@/components/clerk-provider-bridge";

const PUBLIC_PATHS = new Set(["/login", "/signup", "/auth/mobile"]);
const PUBLIC_BROWSABLE_PATHS = new Set(["/marketplace"]);

export function AuthGate({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const isPublicRoute = PUBLIC_PATHS.has(pathname || "");
  const isPublicBrowsable = PUBLIC_BROWSABLE_PATHS.has(pathname || "");

  const [status, setStatus] = useState<"checking" | "authenticated" | "unauthenticated">("checking");
  const [principal, setPrincipal] = useState<PrincipalInfo | null>(null);
  const [productName, setProductName] = useState("OpenMeerkat");
  const [ssoUrl, setSsoUrl] = useState<string | null>(null);
  const [ssoProvider, setSsoProvider] = useState<string>("SSO");

  const [mode, setMode] = useState<"account" | "token">("account");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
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
    const onAuthChanged = () => {
      checkAuth();
    };
    window.addEventListener("meerkat:auth-changed", onAuthChanged);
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
      window.removeEventListener("meerkat:auth-changed", onAuthChanged);
    };
  }, [checkAuth, pathname]);

  const handleAccountLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.loginAccount({ email: email.trim(), password });
      setAdminToken(res.token);
      setPrincipal(res.principal);
      setPassword("");
      setStatus("authenticated");
      if (isPublicRoute) {
        router.push("/portal");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid email or password.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleTokenLogin = async (e: React.FormEvent) => {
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
    router.push("/login");
  };

  // Dedicated /login and /signup routes handle their own full-page experience.
  if (isPublicRoute) {
    return <>{children}</>;
  }

  // Publicly browsable & indexable routes (e.g. /marketplace) render full SSR
  // content immediately for visitors and search crawlers; authenticated sessions
  // seamlessly receive the full Control Plane navigation bar below.
  if (isPublicBrowsable && status !== "authenticated") {
    return (
      <>
        <header className="sticky top-0 z-20 border-b bg-background/95 backdrop-blur">
          <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-2.5 sm:px-6">
            <div className="flex items-center gap-4">
              <a
                href="https://openmeerkat.com"
                className="text-sm font-semibold tracking-tight hover:text-primary"
              >
                {productName}
              </a>
              <nav className="flex items-center gap-3 text-xs text-muted-foreground">
                <a href="https://openmeerkat.com" className="hover:text-foreground">
                  Home
                </a>
                <Link href="/marketplace" className="font-medium text-foreground">
                  Plugin Marketplace
                </Link>
                <a
                  href="https://github.com/fortytwo-oclock/meerkat42"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="hover:text-foreground"
                >
                  GitHub
                </a>
              </nav>
            </div>
            <div className="flex items-center gap-2">
              <Link href="/login">
                <Button variant="ghost" size="sm">
                  Sign In
                </Button>
              </Link>
              <Link href="/signup">
                <Button size="sm">Start Free</Button>
              </Link>
            </div>
          </div>
        </header>
        {children}
      </>
    );
  }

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
              Sign in with your account or operator API token to access your fleet.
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
                <form onSubmit={handleAccountLogin} className="space-y-3">
                  <div className="space-y-1.5">
                    <label htmlFor="gate-email" className="text-xs font-medium text-muted-foreground">
                      Email
                    </label>
                    <Input
                      id="gate-email"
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
                    <label htmlFor="gate-password" className="text-xs font-medium text-muted-foreground">
                      Password
                    </label>
                    <Input
                      id="gate-password"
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
              <form onSubmit={handleTokenLogin} className="space-y-3">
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
                <span>New to {productName}?</span>
                <Link href="/signup" className="font-medium text-primary underline underline-offset-2">
                  Create a free workspace →
                </Link>
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <>
      {principal && principal.label !== "anonymous" && (
        <div className="border-b border-border/60 bg-muted/30 px-6 py-1.5 text-xs">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-3">
              <span className="text-muted-foreground">
                <strong className="text-foreground">{principal.label}</strong>{" "}
                <Badge variant="outline" className="ml-1 text-[10px] uppercase">
                  {principal.role}
                </Badge>
              </span>
              <nav className="flex items-center gap-2 text-muted-foreground">
                <Link
                  href="/portal"
                  className={`hover:text-foreground ${pathname === "/portal" ? "font-medium text-foreground" : ""}`}
                >
                  Portal
                </Link>
                <span>·</span>
                <Link
                  href="/"
                  className={`hover:text-foreground ${pathname === "/" ? "font-medium text-foreground" : ""}`}
                >
                  Fleet Dashboard
                </Link>
                <span>·</span>
                <Link
                  href="/remote"
                  className={`hover:text-foreground ${pathname === "/remote" ? "font-medium text-foreground" : ""}`}
                >
                  Remote Console
                </Link>
                <span>·</span>
                <Link
                  href="/map"
                  className={`hover:text-foreground ${pathname === "/map" ? "font-medium text-foreground" : ""}`}
                >
                  Geo Map
                </Link>
                <span>·</span>
                <Link
                  href="/marketplace"
                  className={`hover:text-foreground ${pathname === "/marketplace" ? "font-medium text-foreground" : ""}`}
                >
                  Marketplace
                </Link>
                <span>·</span>
                <Link
                  href="/settings"
                  className={`hover:text-foreground ${pathname === "/settings" ? "font-medium text-foreground" : ""}`}
                >
                  Settings
                </Link>
                {principal.is_platform_admin && (
                  <>
                    <span>·</span>
                    <Link
                      href="/admin"
                      className={`hover:text-foreground ${
                        pathname === "/admin"
                          ? "font-semibold text-emerald-400"
                          : "text-emerald-400/90"
                      }`}
                    >
                      Platform Admin
                    </Link>
                  </>
                )}
              </nav>
            </div>
            {isClerkEnabled ? (
              <ClerkNavControls onLocalSignOut={handleLogout} />
            ) : (
              <Button variant="ghost" size="sm" className="h-6 px-2 text-xs" onClick={handleLogout}>
                Sign out
              </Button>
            )}
          </div>
        </div>
      )}
      {children}
    </>
  );
}
