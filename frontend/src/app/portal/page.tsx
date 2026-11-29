"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  Check,
  Copy,
  CreditCard,
  ExternalLink,
  LayoutDashboard,
  Mail,
  Monitor,
  Plus,
  Server,
  Settings,
  ShieldCheck,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { AddDeviceModal } from "@/components/add-device-modal";
import { RemoteConsoleEmbed } from "@/components/remote-console-embed";
import { AgentUpdatesPanel } from "@/components/agent-updates-panel";
import { api, type Group, type RemoteAccessStatus } from "@/lib/api";
import { DEDICATED_BOX_DETAIL, getPlanDetail, tierRank } from "@/lib/plans";

type PortalData = Awaited<ReturnType<typeof api.portalSummary>>;
type PortalTab = "overview" | "remote" | "plans" | "edge";

const PORTAL_TABS: { id: PortalTab; label: string; icon: typeof LayoutDashboard }[] = [
  { id: "overview", label: "Workspace Overview", icon: LayoutDashboard },
  { id: "remote", label: "Remote Console", icon: Monitor },
  { id: "plans", label: "Plans & Scaling", icon: CreditCard },
  { id: "edge", label: "Connect, Edge & Alerts", icon: Activity },
];

export default function PortalPage() {
  const [activeTab, setActiveTab] = useState<PortalTab>("overview");
  const [data, setData] = useState<PortalData | null>(null);
  const [remoteStatus, setRemoteStatus] = useState<RemoteAccessStatus | null>(null);
  const [groups, setGroups] = useState<Group[]>([]);
  const [loading, setLoading] = useState(true);
  const [addOpen, setAddOpen] = useState(false);
  const [interval, setInterval] = useState<"month" | "year">("month");
  const [busyPlan, setBusyPlan] = useState<string | null>(null);
  const [billingErr, setBillingErr] = useState<string | null>(null);
  const [billingMsg, setBillingMsg] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [summary, grpRes, raStatus] = await Promise.all([
        api.portalSummary(),
        api.groups(),
        api.remoteAccessStatus().catch(() => null),
      ]);
      setData(summary);
      setGroups(grpRes.groups || []);
      setRemoteStatus(raStatus);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  function copyValue(key: string, value: string) {
    navigator.clipboard.writeText(value);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 2000);
  }

  async function startCheckout(productId: string) {
    setBusyPlan(productId);
    setBillingErr(null);
    setBillingMsg(null);
    try {
      const res = await api.createBillingCheckout(productId, undefined, interval);
      if (res.url) {
        window.location.href = res.url;
        return;
      }
      const cadence = (res.interval ?? interval) === "year" ? "yearly" : "monthly";
      if (res.upgraded) {
        setBillingMsg(
          `Switched your existing Stripe subscription to ${res.tier ?? "the new plan"} (${cadence}) with automatic proration — no duplicate subscription created.`,
        );
        await load();
      } else if (res.already_active) {
        setBillingMsg(`That ${cadence} plan is already active on your Stripe subscription.`);
      }
    } catch (e) {
      setBillingErr(e instanceof Error ? e.message : "Unable to update Stripe subscription.");
    } finally {
      setBusyPlan(null);
    }
  }

  async function openBillingPortal() {
    setBusyPlan("portal");
    setBillingErr(null);
    try {
      const { url } = await api.createBillingPortal();
      window.location.href = url;
    } catch (e) {
      setBillingErr(e instanceof Error ? e.message : "Unable to open Stripe billing portal.");
      setBusyPlan(null);
    }
  }

  if (loading || !data) {
    return (
      <main className="mx-auto max-w-6xl p-6">
        <p className="text-sm text-muted-foreground">Loading your OpenMeerkat portal…</p>
      </main>
    );
  }

  const anyAnnual = data.billing.plans.some((p) => p.annual_available);
  const currentPlanDetail = getPlanDetail(data.license.active_tier, data.license.max_nodes);
  const quotaPct = data.license.is_unlimited
    ? 0
    : Math.min(
        100,
        Math.round((data.license.current_nodes_count / Math.max(1, data.license.max_nodes)) * 100),
      );
  const alertEmail =
    data.tenant.slug && data.tenant.slug !== "default"
      ? `alerts+${data.tenant.slug}@openmeerkat.com`
      : "alerts@openmeerkat.com";

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-4 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-semibold tracking-tight">{data.tenant.name}</h1>
            <Badge variant="outline" className="uppercase">
              {data.license.active_tier}
            </Badge>
          </div>
          <p className="text-sm text-muted-foreground">
            Workspace slug: <code className="rounded bg-muted px-1.5 py-0.5">{data.tenant.slug}</code>
            {data.tenant.vanity_subdomain_url && (
              <>
                {" · "}
                <a
                  href={data.tenant.vanity_subdomain_url}
                  className="underline underline-offset-2"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {data.tenant.vanity_subdomain_url}
                </a>
              </>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" onClick={() => setAddOpen(true)}>
            <Plus className="mr-1.5 h-4 w-4" />
            Add Device
          </Button>
          <Link href="/">
            <Button>
              Open Fleet Dashboard
              <ArrowRight className="ml-1.5 h-4 w-4" />
            </Button>
          </Link>
        </div>
      </div>

      {/* Portal Tabs */}
      <nav
        aria-label="Portal sections"
        className="flex gap-1.5 overflow-x-auto rounded-lg border bg-muted/30 p-1.5"
      >
        {PORTAL_TABS.map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              onClick={() => setActiveTab(tab.id)}
              className={`inline-flex shrink-0 items-center gap-2 rounded-md px-3.5 py-2 text-sm font-medium transition-colors ${
                isActive
                  ? "bg-background text-foreground shadow-sm"
                  : "text-muted-foreground hover:bg-background/50 hover:text-foreground"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </nav>

      {/* ====================================================================
          TAB 1: WORKSPACE OVERVIEW
         ==================================================================== */}
      {activeTab === "overview" && (
        <div className="space-y-6">
          <div className="grid gap-4 md:grid-cols-3">
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-sm font-medium text-muted-foreground">
                  <Server className="h-4 w-4" />
                  Devices Connected
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2">
                <div className="flex items-baseline justify-between">
                  <span className="text-2xl font-bold">
                    {data.fleet.online_nodes} / {data.fleet.total_nodes}
                  </span>
                  <span className="text-xs text-muted-foreground">online</span>
                </div>
                <div className="text-xs text-muted-foreground">
                  Quota:{" "}
                  {data.license.is_unlimited
                    ? "Unlimited devices"
                    : `${data.license.current_nodes_count} of ${data.license.max_nodes} devices used`}
                </div>
                {!data.license.is_unlimited && (
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
                    <div className="h-full bg-primary transition-all" style={{ width: `${quotaPct}%` }} />
                  </div>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-sm font-medium text-muted-foreground">
                  <ShieldCheck className="h-4 w-4" />
                  Active Plan Capabilities
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-foreground">{currentPlanDetail.title}</span>
                  <Badge variant="secondary">{currentPlanDetail.deviceLimit}</Badge>
                </div>
                <p className="text-muted-foreground">{currentPlanDetail.audience}</p>
                <div className="flex items-center justify-between pt-1">
                  <span className="text-muted-foreground">Active enrollment tokens</span>
                  <span className="font-medium">{data.fleet.active_agent_tokens}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-muted-foreground">Client rooms / groups</span>
                  <span className="font-medium">{data.fleet.groups_count}</span>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-sm font-medium text-muted-foreground">
                  <Settings className="h-4 w-4" />
                  Jump Directly To
                </CardTitle>
              </CardHeader>
              <CardContent className="flex flex-col gap-2">
                <Link href="/settings?tab=alerts">
                  <Button variant="outline" size="sm" className="w-full justify-between">
                    Alerts, Channels &amp; Email-to-Alert
                    <ArrowRight className="h-3.5 w-3.5" />
                  </Button>
                </Link>
                <Link href="/settings?tab=integrations">
                  <Button variant="outline" size="sm" className="w-full justify-between">
                    Action1 RMM &amp; AI MCP Tools
                    <ArrowRight className="h-3.5 w-3.5" />
                  </Button>
                </Link>
                <Button
                  variant="outline"
                  size="sm"
                  className="w-full justify-between"
                  onClick={() => setActiveTab("plans")}
                >
                  {tierRank(data.license.active_tier) >= tierRank("enterprise")
                    ? "View Plans & Billing"
                    : "Compare Plans & Upgrade"}
                  <ArrowRight className="h-3.5 w-3.5" />
                </Button>
                {data.billing.has_subscription && (
                  <Button
                    variant="outline"
                    size="sm"
                    className="w-full justify-between"
                    onClick={openBillingPortal}
                    disabled={busyPlan === "portal"}
                  >
                    {busyPlan === "portal" ? "Opening Stripe…" : "Manage Billing & Invoices"}
                    <ExternalLink className="h-3.5 w-3.5" />
                  </Button>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  className="w-full justify-between"
                  onClick={() => setActiveTab("remote")}
                >
                  Open Integrated Remote Console
                  <Monitor className="h-3.5 w-3.5" />
                </Button>
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">What&apos;s Included on Your Current Tier ({currentPlanDetail.title})</CardTitle>
            </CardHeader>
            <CardContent>
              <ul className="grid gap-2 text-sm text-muted-foreground sm:grid-cols-2">
                {currentPlanDetail.highlights.map((item) => (
                  <li key={item} className="flex items-start gap-2">
                    <Check className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </div>
      )}

      {/* ====================================================================
          TAB 2: INTEGRATED REMOTE CONSOLE (MESHCENTRAL)
         ==================================================================== */}
      {activeTab === "remote" && <RemoteConsoleEmbed />}

      {/* ====================================================================
          TAB 3: PLANS & SCALING
         ==================================================================== */}
      {activeTab === "plans" && (
        <div className="space-y-6">
          {data.billing.stripe_configured && data.billing.plans.length > 0 && (
            <Card>
              <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <CardTitle className="flex items-center gap-2 text-base">
                    <CreditCard className="h-4 w-4" />
                    Managed Cloud Plans &amp; Device Scaling
                  </CardTitle>
                  <p className="text-xs text-muted-foreground">
                    Switch tiers or move to yearly billing anytime — Stripe automatically prorates your existing
                    subscription with zero duplicate charges.
                  </p>
                </div>

                {anyAnnual && (
                  <div className="inline-flex shrink-0 items-center rounded-md border bg-muted/40 p-1 text-xs">
                    <button
                      type="button"
                      onClick={() => setInterval("month")}
                      className={`rounded px-3 py-1 font-medium transition-colors ${
                        interval === "month"
                          ? "bg-background text-foreground shadow-sm"
                          : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      Monthly
                    </button>
                    <button
                      type="button"
                      onClick={() => setInterval("year")}
                      className={`inline-flex items-center gap-1.5 rounded px-3 py-1 font-medium transition-colors ${
                        interval === "year"
                          ? "bg-background text-foreground shadow-sm"
                          : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      Yearly
                      <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
                        2 mo free
                      </Badge>
                    </button>
                  </div>
                )}
              </CardHeader>
              <CardContent className="space-y-4">
                {billingMsg && (
                  <p className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
                    {billingMsg}
                  </p>
                )}
                {billingErr && (
                  <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                    {billingErr}
                  </p>
                )}
                <div className="grid gap-4 md:grid-cols-2">
                  {data.billing.plans.map((plan) => {
                    const meta = getPlanDetail(plan.tier, plan.max_nodes);
                    const activeTier = data.license.active_tier;
                    const isCurrentTier =
                      activeTier.trim().toLowerCase() === plan.tier.trim().toLowerCase();
                    const isLowerTier = !isCurrentTier && tierRank(plan.tier) < tierRank(activeTier);
                    const showingYearly = interval === "year" && plan.annual_available;
                    const buttonLabel =
                      busyPlan === plan.product_id
                        ? data.billing.has_subscription
                          ? "Switching…"
                          : "Redirecting…"
                        : isCurrentTier
                          ? data.billing.has_subscription
                            ? showingYearly
                              ? "Switch to Yearly"
                              : "Switch to Monthly"
                            : "Active Plan"
                          : isLowerTier
                            ? data.billing.has_subscription
                              ? `Downgrade to ${meta.title}${showingYearly ? " (Yearly)" : ""}`
                              : "Included in Your Plan"
                            : `Upgrade to ${meta.title}${showingYearly ? " (Yearly)" : ""}`;

                    return (
                      <div
                        key={plan.product_id}
                        className={`flex flex-col justify-between rounded-lg border p-4 ${
                          isCurrentTier
                            ? "border-primary bg-primary/5"
                            : isLowerTier
                              ? "bg-muted/20 opacity-85"
                              : "bg-background"
                        }`}
                      >
                        <div className="space-y-3">
                          <div className="flex items-start justify-between gap-2">
                            <div>
                              <div className="flex items-center gap-2">
                                <span className="text-base font-semibold">{meta.title}</span>
                                {isCurrentTier && <Badge>Current Tier</Badge>}
                                {isLowerTier && <Badge variant="secondary">Included</Badge>}
                                {meta.badge && !isCurrentTier && !isLowerTier && (
                                  <Badge variant="secondary">{meta.badge}</Badge>
                                )}
                              </div>
                              <p className="text-xs text-muted-foreground">{meta.audience}</p>
                            </div>
                            <div className="text-right">
                              <p className="text-lg font-bold">{showingYearly ? meta.yearly : meta.monthly}</p>
                              {showingYearly && meta.yearlyMonthly && (
                                <p className="text-[11px] font-medium text-emerald-400">
                                  {meta.yearlyMonthly}
                                </p>
                              )}
                            </div>
                          </div>

                          <div className="rounded-md bg-muted/40 px-2.5 py-1.5 text-xs font-medium">
                            {meta.deviceLimit}
                          </div>

                          <ul className="space-y-1.5 text-xs text-muted-foreground">
                            {meta.highlights.map((item) => (
                              <li key={item} className="flex items-start gap-2">
                                <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                                <span>{item}</span>
                              </li>
                            ))}
                          </ul>
                        </div>

                        <Button
                          size="sm"
                          variant={isCurrentTier || isLowerTier ? "outline" : "default"}
                          className="mt-4 w-full"
                          disabled={
                            busyPlan !== null ||
                            ((isCurrentTier || isLowerTier) && !data.billing.has_subscription)
                          }
                          onClick={() => void startCheckout(plan.product_id)}
                        >
                          {buttonLabel}
                        </Button>
                      </div>
                    );
                  })}
                </div>
              </CardContent>
            </Card>
          )}

          {/* Remote Control & Web Terminal Add-on (MeshCentral) */}
          {remoteStatus && (
            <Card className="border-emerald-500/35 bg-emerald-500/5">
              <CardHeader className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                <div>
                  <CardTitle className="flex flex-wrap items-center gap-2 text-base">
                    <Monitor className="h-4 w-4 text-emerald-400" />
                    Remote Control &amp; Web Terminal Add-on
                    <Badge variant="outline">MeshCentral · Tenant Isolated</Badge>
                    {remoteStatus.entitled && (
                      <Badge className="bg-emerald-500/20 text-emerald-300">
                        {remoteStatus.source === "enterprise"
                          ? "Included in Enterprise"
                          : "Active"}
                      </Badge>
                    )}
                  </CardTitle>
                  <p className="text-xs text-muted-foreground">
                    Browser-based Remote Desktop (KVM), Web Terminal, and File Transfer — strictly isolated per workspace. Included free in Enterprise, or add to Starter, Power, or Team.
                  </p>
                </div>
                <div className="text-left sm:text-right">
                  <p className="text-lg font-bold">
                    {remoteStatus.source === "enterprise"
                      ? "Included"
                      : interval === "year" && remoteStatus.addon.annual_available
                        ? remoteStatus.addon.yearly_label
                        : remoteStatus.addon.monthly_label}
                  </p>
                  {remoteStatus.source !== "enterprise" &&
                    interval === "year" &&
                    remoteStatus.addon.annual_available && (
                      <p className="text-[11px] font-medium text-emerald-400">
                        $12.50/mo · save 2 months
                      </p>
                    )}
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                <ul className="grid gap-2 text-xs text-muted-foreground sm:grid-cols-2">
                  {[
                    "Isolated MeshCentral device group & scoped user per tenant",
                    "1-click Remote Desktop (KVM), Web Terminal & File Transfer",
                    "Zero-login AES-256-GCM SSO directly from any device page",
                    "Remote MeshAgent deployment via OpenMeerkat Go Edge Agent",
                  ].map((item) => (
                    <li key={item} className="flex items-start gap-2">
                      <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
                {remoteStatus.entitled ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <Link href="/">
                      <Button size="sm" variant="outline">
                        Open Fleet &amp; Launch Remote Session
                        <ArrowRight className="ml-1.5 h-3.5 w-3.5" />
                      </Button>
                    </Link>
                    {remoteStatus.source === "addon" && (
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={busyPlan !== null}
                        onClick={() => void openBillingPortal()}
                      >
                        Manage Add-on Billing
                      </Button>
                    )}
                  </div>
                ) : (
                  <Button
                    size="sm"
                    disabled={busyPlan !== null || !remoteStatus.addon.stripe_available}
                    onClick={async () => {
                      setBusyPlan("remote_access_addon");
                      setBillingErr(null);
                      try {
                        const res = await api.remoteAccessAddonCheckout(
                          interval === "year" && remoteStatus.addon.annual_available
                            ? "year"
                            : "month",
                        );
                        if (res.url) {
                          window.location.href = res.url;
                        }
                      } catch (e) {
                        setBillingErr(
                          e instanceof Error
                            ? e.message
                            : "Unable to start Remote Access add-on checkout.",
                        );
                      } finally {
                        setBusyPlan(null);
                      }
                    }}
                  >
                    {busyPlan === "remote_access_addon"
                      ? "Opening Stripe Checkout…"
                      : `Add Remote Access (${
                          interval === "year" && remoteStatus.addon.annual_available
                            ? remoteStatus.addon.yearly_label
                            : remoteStatus.addon.monthly_label
                        })`}
                  </Button>
                )}
              </CardContent>
            </Card>
          )}

          {/* Dedicated Single-Tenant Box Card */}
          <Card className="border-dashed">
            <CardHeader className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
              <div>
                <CardTitle className="flex items-center gap-2 text-base">
                  <Server className="h-4 w-4 text-primary" />
                  {DEDICATED_BOX_DETAIL.title}
                  <Badge variant="outline">{DEDICATED_BOX_DETAIL.badge}</Badge>
                </CardTitle>
                <p className="text-xs text-muted-foreground">{DEDICATED_BOX_DETAIL.audience}</p>
              </div>
              <div className="text-left sm:text-right">
                <p className="text-lg font-bold">
                  {interval === "year" ? DEDICATED_BOX_DETAIL.yearly : DEDICATED_BOX_DETAIL.monthly}
                </p>
                {interval === "year" && (
                  <p className="text-[11px] font-medium text-emerald-400">
                    {DEDICATED_BOX_DETAIL.yearlyMonthly} · save 2 months
                  </p>
                )}
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              <ul className="grid gap-2 text-xs text-muted-foreground sm:grid-cols-2">
                {DEDICATED_BOX_DETAIL.highlights.map((item) => (
                  <li key={item} className="flex items-start gap-2">
                    <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
              <a
                href="https://openmeerkat.com/#pricing"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-9 items-center rounded-md border border-input bg-background px-4 text-xs font-medium hover:bg-muted"
              >
                Request Dedicated Box Provisioning
                <ExternalLink className="ml-1.5 h-3.5 w-3.5" />
              </a>
            </CardContent>
          </Card>
        </div>
      )}

      {/* ====================================================================
          TAB 3: CONNECT, EDGE & ALERTS
         ==================================================================== */}
      {activeTab === "edge" && (
        <div className="grid gap-4 md:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Mail className="h-4 w-4" />
                Appliance Email-to-Alert
              </CardTitle>
              <p className="text-xs text-muted-foreground">
                Forward SMTP alerts from UPS units, Synology/TrueNAS, Proxmox, Veeam, or printers directly into your
                OpenMeerkat Alerts feed — zero agent required.
              </p>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div className="flex items-center justify-between gap-2 rounded-md border bg-muted/40 px-3 py-2">
                <code className="truncate font-mono text-xs">{alertEmail}</code>
                <Button size="sm" variant="ghost" onClick={() => copyValue("email", alertEmail)}>
                  {copiedKey === "email" ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                </Button>
              </div>
              <p className="text-muted-foreground">
                Subjects containing <code>On Battery</code>, <code>Degraded</code>, or <code>Failed</code> trigger
                CRITICAL/HIGH alerts automatically; <code>RESOLVED:</code> or <code>Restored</code> clears them.
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <ShieldCheck className="h-4 w-4" />
                AI MCP Server Endpoint
              </CardTitle>
              <p className="text-xs text-muted-foreground">
                Connect Claude Desktop, Cursor, or Windsurf to inspect fleet telemetry, restart containers, and deploy
                Action1 patches via natural language (12 MCP tools).
              </p>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div className="flex items-center justify-between gap-2 rounded-md border bg-muted/40 px-3 py-2">
                <code className="truncate font-mono text-xs">{data.tenant.mcp_endpoint}</code>
                <Button size="sm" variant="ghost" onClick={() => copyValue("mcp", data.tenant.mcp_endpoint)}>
                  {copiedKey === "mcp" ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                </Button>
              </div>
              <Link href="/settings?tab=integrations" className="inline-flex items-center text-primary hover:underline">
                Open MCP &amp; Action1 Setup
                <ArrowRight className="ml-1 h-3.5 w-3.5" />
              </Link>
            </CardContent>
          </Card>

          <Card className="md:col-span-2">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Activity className="h-4 w-4" />
                Cloudflare Global Edge Ingest &amp; External Watchdog
              </CardTitle>
              <p className="text-xs text-muted-foreground">
                Global Anycast agent ingestion with edge authentication shielding, seamless shared-to-dedicated box
                routing, custom ingest hostnames (<code>ingest.yourdomain.com</code> on Enterprise/Dedicated), and an
                external 5-minute Dead-Man&apos;s Switch Watchdog.
              </p>
            </CardHeader>
            <CardContent className="flex flex-wrap items-center gap-3 text-xs">
              <div className="flex items-center gap-2 rounded-md border bg-muted/40 px-3 py-1.5">
                <code className="font-mono">wss://ingest.openmeerkat.com/api/v1/agent/stream</code>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => copyValue("ingest", "wss://ingest.openmeerkat.com/api/v1/agent/stream")}
                >
                  {copiedKey === "ingest" ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                </Button>
              </div>
              <a
                href="https://ingest.openmeerkat.com/watchdog/status"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-8 items-center rounded-md border border-input bg-background px-3 font-medium hover:bg-muted"
              >
                Live Watchdog Status
                <ExternalLink className="ml-1.5 h-3.5 w-3.5" />
              </a>
            </CardContent>
          </Card>

          <Card className="md:col-span-2">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Server className="h-4 w-4 text-emerald-400" />
                Mobile &amp; Desktop Apps (iOS, Android, Windows &amp; PWA)
              </CardTitle>
              <p className="text-xs text-muted-foreground">
                Monitor your fleet, acknowledge alerts, and keep checking in even when your phone screen turns off.
                Install the native app or add this portal to your Home Screen as a zero-install PWA.
              </p>
            </CardHeader>
            <CardContent className="flex flex-wrap items-center gap-3 text-xs">
              <a
                href="/downloads/openmeerkat-android.apk"
                download="openmeerkat-android.apk"
                className="inline-flex h-9 items-center rounded-md bg-primary px-4 font-medium text-primary-foreground hover:opacity-90"
              >
                Download Android APK (v1.0.4)
                <ExternalLink className="ml-1.5 h-3.5 w-3.5" />
              </a>
              <a
                href="https://openmeerkat.com/testflight/"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-9 items-center rounded-md border border-input bg-background px-4 font-medium text-foreground hover:bg-muted"
              >
                iPhone / iPad / Mac (TestFlight)
                <ExternalLink className="ml-1.5 h-3.5 w-3.5" />
              </a>
              <a
                href="https://apps.microsoft.com/detail/9NFXH2PKGGRV"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-9 items-center rounded-md border border-input bg-background px-4 font-medium text-foreground hover:bg-muted"
              >
                Windows (Microsoft Store)
                <ExternalLink className="ml-1.5 h-3.5 w-3.5" />
              </a>
              <span className="text-muted-foreground">
                Or tap <strong>Install App</strong> / <strong>Add to Home Screen</strong> in your mobile browser for the
                zero-install PWA.
              </span>
            </CardContent>
          </Card>

          <div className="md:col-span-2">
            <AgentUpdatesPanel />
          </div>
        </div>
      )}

      <AddDeviceModal open={addOpen} onClose={() => setAddOpen(false)} groups={groups} />
    </main>
  );
}
