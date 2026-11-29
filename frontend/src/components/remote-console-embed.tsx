"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Check,
  Copy,
  Download,
  ExternalLink,
  Maximize2,
  Minimize2,
  Monitor,
  RefreshCw,
  ShieldCheck,
  Terminal,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { api, type RemoteAccessStatus } from "@/lib/api";

type ConsoleSession = Awaited<ReturnType<typeof api.remoteAccessConsoleSession>>;

export function RemoteConsoleEmbed({ fullPage = false }: { fullPage?: boolean }) {
  const [status, setStatus] = useState<RemoteAccessStatus | null>(null);
  const [session, setSession] = useState<ConsoleSession | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showInstall, setShowInstall] = useState(false);
  const [installOs, setInstallOs] = useState<"windows" | "linux" | "macos">("windows");
  const [copied, setCopied] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [checkoutBusy, setCheckoutBusy] = useState<"month" | "year" | null>(null);

  const openConsole = useCallback(async (isRefresh = false) => {
    if (isRefresh) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }
    setError(null);
    try {
      const st = await api.remoteAccessStatus();
      setStatus(st);
      if (st.configured && st.entitled) {
        const sess = await api.remoteAccessConsoleSession(true);
        setSession(sess);
      } else {
        setSession(null);
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Unable to load Remote Console.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void openConsole(false);
  }, [openConsole]);

  async function handleAddonCheckout(interval: "month" | "year") {
    setCheckoutBusy(interval);
    setError(null);
    try {
      const res = await api.remoteAccessAddonCheckout(interval);
      if (res.url) {
        window.location.href = res.url;
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Unable to start checkout.");
      setCheckoutBusy(null);
    }
  }

  async function handlePopOut() {
    try {
      // Mint a fresh popout SSO URL right when clicked so the token is always fresh
      const fresh = await api.remoteAccessConsoleSession(false);
      window.open(fresh.popout_url || fresh.url, "_blank", "noopener,noreferrer");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Unable to open Remote Console in a new tab.");
    }
  }

  const installCommand = session?.install_commands
    ? installOs === "windows"
      ? session.install_commands.windows_ps1
      : installOs === "linux"
        ? session.install_commands.linux_sh
        : session.install_commands.macos_sh
    : "";

  async function copyInstall() {
    if (!installCommand) return;
    try {
      await navigator.clipboard.writeText(installCommand);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      /* ignore clipboard error */
    }
  }

  if (loading) {
    return (
      <Card>
        <CardContent className="flex min-h-[360px] items-center justify-center p-8 text-sm text-muted-foreground">
          <RefreshCw className="mr-2 h-4 w-4 animate-spin" />
          Signing you into your isolated MeshCentral Remote Console…
        </CardContent>
      </Card>
    );
  }

  if (!status?.configured) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <Monitor className="h-4 w-4" />
            Remote Console (MeshCentral)
          </CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-muted-foreground">
          MeshCentral remote access is not configured on this Hub yet.
        </CardContent>
      </Card>
    );
  }

  if (!status.entitled) {
    return (
      <Card className="border-primary/30">
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <CardTitle className="flex items-center gap-2 text-lg">
                  <Monitor className="h-5 w-5 text-primary" />
                  Integrated Remote Control &amp; Web Terminal
                </CardTitle>
                <Badge variant="outline">Tenant-Isolated MeshCentral</Badge>
              </div>
              <p className="text-xs text-muted-foreground">
                Access your entire tenant-isolated MeshCentral console right inside OpenMeerkat — full Remote Desktop,
                Web Terminal, File Transfer, Device Groups, and MeshAgent rollout with automatic zero-login SSO.
              </p>
            </div>
            <div className="text-right">
              <p className="text-lg font-bold">${status.addon.monthly_usd}/mo</p>
              <p className="text-[11px] text-muted-foreground">
                or ${status.addon.yearly_usd}/yr · Included free in Enterprise
              </p>
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-3 text-xs sm:grid-cols-3">
            <div className="rounded-md border p-3">
              <p className="font-medium text-foreground">Strict Tenant Isolation</p>
              <p className="mt-1 text-muted-foreground">
                Your workspace gets its own dedicated MeshCentral device group and non-admin user — zero cross-tenant
                visibility.
              </p>
            </div>
            <div className="rounded-md border p-3">
              <p className="font-medium text-foreground">Zero-Login Portal SSO</p>
              <p className="mt-1 text-muted-foreground">
                No extra passwords to manage. OpenMeerkat signs you straight into your isolated console via encrypted
                AES-256-GCM tokens.
              </p>
            </div>
            <div className="rounded-md border p-3">
              <p className="font-medium text-foreground">Desktop, Terminal &amp; Files</p>
              <p className="mt-1 text-muted-foreground">
                Remote Desktop, live shell terminal, file browser, and 1-click MeshAgent deployment across Windows,
                macOS, and Linux.
              </p>
            </div>
          </div>

          {error && (
            <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
              {error}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            {status.addon.stripe_available && (
              <>
                <Button
                  disabled={checkoutBusy !== null}
                  onClick={() => void handleAddonCheckout("month")}
                >
                  {checkoutBusy === "month"
                    ? "Opening Stripe…"
                    : `Enable Remote Access ($${status.addon.monthly_usd}/mo)`}
                </Button>
                {status.addon.annual_available && (
                  <Button
                    variant="outline"
                    disabled={checkoutBusy !== null}
                    onClick={() => void handleAddonCheckout("year")}
                  >
                    {checkoutBusy === "year"
                      ? "Opening Stripe…"
                      : `Annual ($${status.addon.yearly_usd}/yr · Save 2 Months)`}
                  </Button>
                )}
              </>
            )}
            <Link href="/portal">
              <Button variant="ghost">View Enterprise Plan</Button>
            </Link>
          </div>
        </CardContent>
      </Card>
    );
  }

  const wrapperClass = expanded
    ? "fixed inset-0 z-50 flex flex-col bg-background p-3"
    : "flex flex-col space-y-3";

  const frameHeightClass = expanded
    ? "flex-1 min-h-0"
    : fullPage
      ? "h-[calc(100vh-12rem)] min-h-[620px]"
      : "h-[74vh] min-h-[600px]";

  return (
    <div className={wrapperClass}>
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border bg-card px-3.5 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <Monitor className="h-4 w-4 text-primary" />
          <span className="text-sm font-semibold">MeshCentral Remote Console</span>
          <Badge variant="outline" className="gap-1 text-[11px]">
            <ShieldCheck className="h-3 w-3 text-emerald-500" />
            Tenant Isolated
          </Badge>
          {session?.mesh_username && (
            <Badge variant="secondary" className="font-mono text-[11px]">
              {session.mesh_username}
            </Badge>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            size="sm"
            variant={showInstall ? "default" : "outline"}
            onClick={() => setShowInstall((v) => !v)}
          >
            <Download className="mr-1.5 h-3.5 w-3.5" />
            Add Remote Agent
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={refreshing}
            onClick={() => void openConsole(true)}
            title="Mint a fresh automatic SSO session"
          >
            <RefreshCw className={`mr-1.5 h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
            Refresh SSO
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={() => void handlePopOut()}
            title="Open auto-authenticated console in a new browser tab"
          >
            <ExternalLink className="mr-1.5 h-3.5 w-3.5" />
            Pop Out
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={() => setExpanded((v) => !v)}
            title={expanded ? "Exit full screen" : "Expand full screen"}
          >
            {expanded ? (
              <Minimize2 className="h-3.5 w-3.5" />
            ) : (
              <Maximize2 className="h-3.5 w-3.5" />
            )}
          </Button>
        </div>
      </div>

      {showInstall && session?.install_commands && (
        <div className="space-y-2.5 rounded-lg border bg-muted/30 p-3.5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <Terminal className="h-3.5 w-3.5 text-primary" />
              <span className="font-medium">
                Install MeshAgent into your isolated tenant group
              </span>
              <div className="ml-2 inline-flex rounded-md border bg-background p-0.5">
                {(["windows", "linux", "macos"] as const).map((osKey) => (
                  <button
                    key={osKey}
                    type="button"
                    onClick={() => setInstallOs(osKey)}
                    className={`rounded px-2 py-0.5 text-[11px] font-medium capitalize ${
                      installOs === osKey
                        ? "bg-primary text-primary-foreground"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    {osKey === "macos" ? "macOS" : osKey}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex items-center gap-2">
              <Link
                href="/settings?tab=integrations"
                className="text-[11px] text-primary hover:underline"
              >
                Push via Action1 →
              </Link>
              <Button size="sm" variant="outline" onClick={() => void copyInstall()}>
                {copied ? <Check className="mr-1 h-3 w-3" /> : <Copy className="mr-1 h-3 w-3" />}
                {copied ? "Copied" : "Copy"}
              </Button>
            </div>
          </div>
          <pre className="overflow-x-auto rounded-md border bg-background p-2.5 font-mono text-[11px] leading-relaxed">
            {installCommand}
          </pre>
          <p className="text-[11px] text-muted-foreground">
            Tip: You can also click <strong>Add Agent</strong> directly inside the MeshCentral console below, or push
            both OpenMeerkat Edge Agent + MeshAgent together from{" "}
            <Link href="/settings?tab=integrations" className="underline">
              Settings → Action1
            </Link>
            .
          </p>
        </div>
      )}

      {error && (
        <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {error}
        </div>
      )}

      {session?.url && (
        <div className={`overflow-hidden rounded-lg border bg-black ${frameHeightClass}`}>
          <iframe
            key={session.url}
            src={session.url}
            title="OpenMeerkat Tenant-Isolated MeshCentral Console"
            className="h-full w-full border-0"
            allow="clipboard-read; clipboard-write; fullscreen; microphone; camera"
          />
        </div>
      )}
    </div>
  );
}
