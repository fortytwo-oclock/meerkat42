"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { FirstPartyAuthCard } from "@/components/first-party-auth-card";
import { api, setAdminToken, type PrincipalInfo } from "@/lib/api";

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

  const checkAuth = useCallback(async () => {
    try {
      const me = await api.currentPrincipal();
      setPrincipal(me);
      setStatus("authenticated");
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
    return () => {
      window.removeEventListener("meerkat:auth-changed", onAuthChanged);
    };
  }, [checkAuth, pathname]);

  const handleLogout = async () => {
    try {
      await api.logout();
    } catch {
      // ignore if token already invalid
    }
    setAdminToken("");
    setPrincipal(null);
    setStatus("unauthenticated");
    router.push("/login");
  };

  if (isPublicRoute) {
    return <>{children}</>;
  }

  // Publicly browsable & indexable routes (e.g. /marketplace) render full SSR
  // content immediately for visitors and search crawlers.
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
              Sign in with Google, Passkey, Magic Link / 6-digit code, or password to access your fleet.
            </p>
          </CardHeader>
          <CardContent>
            <FirstPartyAuthCard
              defaultIntent="signin"
              allowTokenTab
              returnTo={pathname || "/portal"}
              onAuthenticated={(me) => {
                setPrincipal(me);
                setStatus("authenticated");
              }}
            />
          </CardContent>
        </Card>
      </div>
    );
  }

  const displayLabel = principal?.email || principal?.label || "Account";

  return (
    <>
      {principal && principal.label !== "anonymous" && (
        <div className="border-b border-border/60 bg-muted/30 px-6 py-1.5 text-xs">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-3">
              <span className="text-muted-foreground">
                <strong className="text-foreground">{displayLabel}</strong>{" "}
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
