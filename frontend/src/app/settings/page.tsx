"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bell,
  Check,
  Copy,
  CreditCard,
  ExternalLink,
  KeyRound,
  Mail,
  Plug,
  Server,
  ShieldCheck,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { AccountSecurityPanel } from "@/components/account-security-panel";
import { EnterpriseSettingsPanel } from "@/components/enterprise-settings-panel";
import { MigrationAndMcpPanel } from "@/components/migration-and-mcp-panel";
import { Action1Panel } from "@/components/action1-panel";
import { AgentUpdatesPanel } from "@/components/agent-updates-panel";
import { Switch } from "@/components/ui/switch";
import {
  setAdminToken,
  api,
  type AlertRule,
  type ApiTokenInfo,
  type AgentTokenInfo,
  type BillingPlan,
  type BillingSubscription,
  type Channel,
  type IssuedBillingLicense,
  type LicenseInfo,
  type NodeSummary,
} from "@/lib/api";
import { DEDICATED_BOX_DETAIL, getPlanDetail, tierRank } from "@/lib/plans";

type SettingsTab = "billing" | "alerts" | "devices" | "integrations" | "enterprise";

const SETTINGS_TABS: {
  id: SettingsTab;
  label: string;
  tagline: string;
  icon: typeof CreditCard;
}[] = [
  {
    id: "billing",
    label: "Billing & Plans",
    tagline: "Compare Cloud & Dedicated Box plans, switch monthly/yearly with proration, or download offline licenses.",
    icon: CreditCard,
  },
  {
    id: "alerts",
    label: "Alerts & Channels",
    tagline: "Configure alert rules, Discord/Slack/SMTP/webhook receivers, and zero-agent appliance Email-to-Alert.",
    icon: Bell,
  },
  {
    id: "devices",
    label: "Devices & Tokens",
    tagline: "Mint agent enrollment tokens, issue RBAC API/portal tokens, clean up retired machines, or save an operator token.",
    icon: KeyRound,
  },
  {
    id: "integrations",
    label: "Integrations & AI",
    tagline: "Connect Action1 RMM patch automation, AI MCP tools (Claude/Cursor), self-host migration, and Cloudflare Edge.",
    icon: Plug,
  },
  {
    id: "enterprise",
    label: "Enterprise & Security",
    tagline: "Manage mobile push devices, GPS geofencing zones, OIDC/SSO identity providers, and SIEM audit exports.",
    icon: ShieldCheck,
  },
];

const KIND_HINT: Record<string, string> = {
  discord: '{ "url": "https://discord.com/api/webhooks/..." }',
  slack: '{ "url": "https://hooks.slack.com/services/..." }',
  webhook: '{ "url": "https://example.com/hook" }',
  smtp: '{ "host": "smtp.example.com", "port": 587, "username": "u", "password": "p", "from": "alerts@x.com", "to": ["ops@x.com"] }',
};

const KIND_DESCRIPTION: Record<string, string> = {
  discord: "Post rich alert embeds into any Discord ops channel using an Incoming Webhook URL.",
  slack: "Deliver firing and resolved notifications to a Slack channel via an Incoming Webhook.",
  webhook: "POST structured alert JSON to ntfy, Gotify, PagerDuty, Home Assistant, or custom automation.",
  smtp: "Send alert emails directly through your own SMTP relay (STARTTLS port 587 or SSL).",
};

const METRIC_DESCRIPTION: Record<string, string> = {
  cpu_usage_pct: "Sustained host CPU utilization percentage across all cores.",
  ram_usage_pct: "Host physical memory utilization percentage.",
  load_1: "1-minute Unix system load average.",
  container_updates_available: "Count of running Docker containers with newer upstream images.",
  node_offline: "Fires when a monitored agent stops heartbeating past the offline threshold.",
  container_crash_loop: "Detects Docker containers repeatedly restarting or exiting non-zero.",
  zfs_state: "Alerts when a ZFS storage pool becomes DEGRADED, FAULTED, or UNAVAIL.",
  disk_health: "Alerts on SMART disk failures or critical storage capacity thresholds.",
};

export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState<SettingsTab>("billing");
  const [channels, setChannels] = useState<Channel[]>([]);
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [tokens, setTokens] = useState<ApiTokenInfo[] | null>(null);
  const [newToken, setNewToken] = useState<string | null>(null);
  const [agentTokens, setAgentTokens] = useState<AgentTokenInfo[] | null>(null);
  const [newAgentToken, setNewAgentToken] = useState<string | null>(null);
  const [billing, setBilling] = useState<BillingSubscription | null>(null);
  const [billingPlans, setBillingPlans] = useState<BillingPlan[]>([]);
  const [license, setLicense] = useState<LicenseInfo | null>(null);
  const [tenantSlug, setTenantSlug] = useState<string>("default");
  const [billingInterval, setBillingInterval] = useState<"month" | "year">("month");
  const [busyPlan, setBusyPlan] = useState<string | null>(null);
  const [billingMsg, setBillingMsg] = useState<string | null>(null);
  const [checkoutEmail, setCheckoutEmail] = useState("");
  const [issuedLicense, setIssuedLicense] = useState<IssuedBillingLicense | null>(null);
  const [nodes, setNodes] = useState<NodeSummary[] | null>(null);
  const [confirmingNode, setConfirmingNode] = useState<string | null>(null);
  const [forgettingNode, setForgettingNode] = useState<string | null>(null);
  const [nodeMsg, setNodeMsg] = useState<string | null>(null);
  const [copiedEmail, setCopiedEmail] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [token, setToken] = useState("");

  // new channel form
  const [name, setName] = useState("");
  const [kind, setKind] = useState<Channel["kind"]>("discord");
  const [config, setConfig] = useState("");
  const [minSev, setMinSev] = useState("WARNING");
  const [channelBusy, setChannelBusy] = useState<string | null>(null);
  const [channelNotice, setChannelNotice] = useState<{
    tone: "success" | "error";
    message: string;
  } | null>(null);

  // Sync optional ?tab=... query parameter on mount
  useEffect(() => {
    if (typeof window === "undefined") return;
    const param = new URLSearchParams(window.location.search).get("tab") as SettingsTab | null;
    if (param && SETTINGS_TABS.some((t) => t.id === param)) {
      setActiveTab(param);
    }
  }, []);

  const selectTab = (tab: SettingsTab) => {
    setActiveTab(tab);
    if (typeof window !== "undefined") {
      const next = new URL(window.location.href);
      next.searchParams.set("tab", tab);
      window.history.replaceState({}, "", next.toString());
    }
  };

  const load = useCallback(async () => {
    try {
      const [c, r] = await Promise.all([api.channels(), api.alertRules()]);
      setChannels(c.channels);
      setRules(r.rules);
      setErr(null);
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Failed to load settings");
    }
    try {
      setLicense(await api.license());
    } catch {
      setLicense(null);
    }
    try {
      const routing = await api.tenantRouting();
      if (routing?.tenant_slug) setTenantSlug(routing.tenant_slug);
    } catch {
      // Optional
    }
    try {
      setTokens((await api.tokens()).tokens);
    } catch {
      setTokens(null);
    }
    try {
      setAgentTokens((await api.agentTokens()).tokens);
    } catch {
      setAgentTokens(null);
    }
    try {
      setBilling(await api.billingSubscription());
    } catch {
      setBilling(null);
    }
    try {
      setBillingPlans((await api.billingPlans()).plans);
    } catch {
      setBillingPlans([]);
    }
    try {
      setNodes((await api.nodes()).nodes);
    } catch {
      setNodes(null);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const guard = async (fn: () => Promise<unknown>) => {
    try {
      await fn();
      await load();
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Action failed");
    }
  };

  const handlePlanCheckout = async (productId: string) => {
    setBusyPlan(productId);
    setErr(null);
    setBillingMsg(null);
    try {
      const result = await api.createBillingCheckout(
        productId,
        checkoutEmail.trim() || undefined,
        billingInterval,
      );
      if (result.url) {
        window.location.assign(result.url);
        return;
      }
      const cadence = (result.interval ?? billingInterval) === "year" ? "yearly" : "monthly";
      if (result.upgraded) {
        setBillingMsg(
          `Switched your existing Stripe subscription to ${result.tier ?? "the selected tier"} (${cadence}) with automatic proration — no duplicate subscription created.`,
        );
        await load();
      } else if (result.already_active) {
        setBillingMsg(`That ${cadence} plan is already active on your Stripe subscription.`);
      }
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Unable to start or switch Stripe plan.");
    } finally {
      setBusyPlan(null);
    }
  };

  const testNotificationChannel = async (channel: Channel) => {
    setChannelBusy(channel.id);
    setChannelNotice(null);
    setErr(null);
    try {
      await api.testChannel(channel.id);
      await load();
      setChannelNotice({
        tone: "success",
        message: `Test notification delivered through ${channel.name}.`,
      });
    } catch (e: unknown) {
      await load();
      setChannelNotice({
        tone: "error",
        message: `Test notification failed for ${channel.name}: ${e instanceof Error ? e.message : "error"}`,
      });
    } finally {
      setChannelBusy(null);
    }
  };

  const addAndTestChannel = async () => {
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(config);
    } catch {
      setChannelNotice({ tone: "error", message: "Channel configuration must be valid JSON." });
      return;
    }

    setChannelBusy("create");
    setChannelNotice(null);
    setErr(null);
    try {
      const created = await api.createChannel({
        name: name.trim(),
        kind,
        config: parsed,
        min_severity: minSev,
      });
      setName("");
      setConfig("");
      try {
        await api.testChannel(created.id);
        await load();
        setChannelNotice({
          tone: "success",
          message: `${created.name} was added and the test notification was delivered.`,
        });
      } catch (e: unknown) {
        await load();
        setChannelNotice({
          tone: "error",
          message: `${created.name} was added, but its test notification failed: ${e instanceof Error ? e.message : "error"}.`,
        });
      }
    } catch (e: unknown) {
      setChannelNotice({
        tone: "error",
        message: `Channel was not added: ${e instanceof Error ? e.message : "error"}`,
      });
    } finally {
      setChannelBusy(null);
    }
  };

  const currentTabMeta = SETTINGS_TABS.find((t) => t.id === activeTab) ?? SETTINGS_TABS[0];
  const retiredNodes = (nodes ?? []).filter((n) => ["OFFLINE", "UNKNOWN"].includes(n.status));
  const alertEmailAddress =
    tenantSlug && tenantSlug !== "default"
      ? `alerts+${tenantSlug}@openmeerkat.com`
      : "alerts@openmeerkat.com";

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-4 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-3 text-sm text-muted-foreground">
            <Link href="/" className="hover:text-foreground hover:underline">
              ← Fleet Dashboard
            </Link>
            <span>·</span>
            <Link href="/portal" className="hover:text-foreground hover:underline">
              Account Portal
            </Link>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-semibold tracking-tight">Workspace Settings</h1>
            {license && (
              <Badge variant="outline" className="uppercase">
                {license.active_tier} · {license.current_nodes_count}/
                {license.is_unlimited ? "∞" : license.max_nodes} devices
              </Badge>
            )}
          </div>
        </div>
      </div>

      {err && (
        <p
          role="alert"
          className="rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-2.5 text-sm text-destructive"
        >
          {err}
        </p>
      )}

      {/* Horizontal Tab Bar */}
      <nav
        aria-label="Settings sections"
        className="flex gap-1.5 overflow-x-auto rounded-lg border bg-muted/30 p-1.5"
      >
        {SETTINGS_TABS.map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;
          let countBadge: number | null = null;
          if (tab.id === "alerts") countBadge = channels.length;
          if (tab.id === "devices" && agentTokens !== null) countBadge = agentTokens.length;

          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              onClick={() => selectTab(tab.id)}
              className={`inline-flex shrink-0 items-center gap-2 rounded-md px-3.5 py-2 text-sm font-medium transition-colors ${
                isActive
                  ? "bg-background text-foreground shadow-sm"
                  : "text-muted-foreground hover:bg-background/50 hover:text-foreground"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{tab.label}</span>
              {countBadge !== null && countBadge > 0 && (
                <span className="rounded-full bg-muted px-1.5 py-0.5 text-[11px] font-normal text-muted-foreground">
                  {countBadge}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      {/* Active Tab Overview Banner */}
      <div className="rounded-lg border bg-card/60 px-4 py-3">
        <p className="text-sm font-medium">{currentTabMeta.label}</p>
        <p className="text-xs text-muted-foreground">{currentTabMeta.tagline}</p>
      </div>

      {/* ====================================================================
          TAB 1: BILLING & PLANS
         ==================================================================== */}
      {activeTab === "billing" && (
        <div className="space-y-6">
          <Card>
            <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <CardTitle className="flex items-center gap-2">
                  <CreditCard className="h-4 w-4" />
                  Managed Cloud Plans &amp; Subscription
                </CardTitle>
                <p className="mt-1 text-xs text-muted-foreground">
                  Every Cloud tier includes hosted Postgres/Redis, automatic HTTPS, randomized agent tokens, and
                  Cloudflare Edge protection. Switching tiers or moving to yearly updates your existing Stripe
                  subscription in-place with automatic proration.
                </p>
              </div>
              <div className="inline-flex shrink-0 items-center rounded-md border bg-muted/40 p-1 text-xs">
                <button
                  type="button"
                  onClick={() => setBillingInterval("month")}
                  className={`rounded px-3 py-1 font-medium transition-colors ${
                    billingInterval === "month"
                      ? "bg-background text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  Monthly
                </button>
                <button
                  type="button"
                  onClick={() => setBillingInterval("year")}
                  className={`inline-flex items-center gap-1.5 rounded px-3 py-1 font-medium transition-colors ${
                    billingInterval === "year"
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
            </CardHeader>
            <CardContent className="space-y-4 text-sm">
              {billing && (
                <div className="flex flex-col gap-3 rounded-lg border bg-muted/20 p-4 sm:flex-row sm:items-center sm:justify-between">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">Active Stripe Subscription</span>
                      <Badge variant="secondary">{billing.status}</Badge>
                      {license && <Badge className="uppercase">{license.active_tier}</Badge>}
                      {billing.cancel_at_period_end && (
                        <Badge variant="warning">cancels at period end</Badge>
                      )}
                    </div>
                    <p className="text-xs text-muted-foreground">
                      Subscription <code className="rounded bg-muted px-1">{billing.stripe_subscription_id}</code>
                      {billing.current_period_end
                        ? ` · renews ${new Date(billing.current_period_end).toLocaleDateString()}`
                        : ""}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={async () => {
                        try {
                          setIssuedLicense(await api.billingLicense());
                          setErr(null);
                        } catch (e: unknown) {
                          setErr(e instanceof Error ? e.message : "Could not fetch issued license");
                        }
                      }}
                    >
                      Retrieve offline license
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={async () => {
                        try {
                          window.location.assign((await api.createBillingPortal()).url);
                        } catch (e: unknown) {
                          setErr(e instanceof Error ? e.message : "Could not open Stripe portal");
                        }
                      }}
                    >
                      Invoices &amp; payment method
                      <ExternalLink className="ml-1.5 h-3.5 w-3.5" />
                    </Button>
                  </div>
                </div>
              )}

              {billingMsg && (
                <p className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-400">
                  {billingMsg}
                </p>
              )}

              {!billing && billingPlans.length > 0 && (
                <div className="max-w-md space-y-1">
                  <label className="text-xs font-medium text-muted-foreground" htmlFor="billing-email-input">
                    Receipt &amp; license delivery email (optional if signed in with an account)
                  </label>
                  <Input
                    id="billing-email-input"
                    aria-label="Billing email"
                    type="email"
                    placeholder="you@domain.com"
                    value={checkoutEmail}
                    onChange={(e) => setCheckoutEmail(e.target.value)}
                  />
                </div>
              )}

              {billingPlans.length > 0 ? (
                <div className="grid gap-4 md:grid-cols-2">
                  {billingPlans.map((plan) => {
                    const detail = getPlanDetail(plan.tier, plan.max_nodes);
                    const activeTier = license?.active_tier ?? "community";
                    const isCurrent = activeTier.trim().toLowerCase() === plan.tier.trim().toLowerCase();
                    const isLowerTier = !isCurrent && tierRank(plan.tier) < tierRank(activeTier);
                    const showingYearly = billingInterval === "year";
                    const buttonLabel =
                      busyPlan === plan.product_id
                        ? billing
                          ? "Switching…"
                          : "Redirecting…"
                        : isCurrent
                          ? billing
                            ? showingYearly
                              ? "Switch to Yearly Billing"
                              : "Switch to Monthly Billing"
                            : "Current Active Tier"
                          : isLowerTier
                            ? billing
                              ? `Downgrade to ${detail.title}${showingYearly ? " (Yearly)" : ""}`
                              : "Included in Your Plan"
                            : billing
                              ? `Upgrade to ${detail.title}${showingYearly ? " (Yearly)" : ""}`
                              : `Upgrade to ${detail.title}${showingYearly ? " Yearly" : ""}`;

                    return (
                      <div
                        key={plan.product_id}
                        className={`flex flex-col justify-between rounded-lg border p-4 ${
                          isCurrent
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
                                <h3 className="text-base font-semibold">{detail.title}</h3>
                                {isCurrent && <Badge>Current Tier</Badge>}
                                {isLowerTier && <Badge variant="secondary">Included</Badge>}
                                {detail.badge && !isCurrent && !isLowerTier && (
                                  <Badge variant="secondary">{detail.badge}</Badge>
                                )}
                              </div>
                              <p className="mt-0.5 text-xs text-muted-foreground">{detail.audience}</p>
                            </div>
                            <div className="text-right">
                              <p className="text-lg font-bold">
                                {showingYearly ? detail.yearly : detail.monthly}
                              </p>
                              {showingYearly && detail.yearlyMonthly && (
                                <p className="text-[11px] font-medium text-emerald-400">
                                  {detail.yearlyMonthly}
                                </p>
                              )}
                            </div>
                          </div>

                          <div className="rounded-md bg-muted/40 px-2.5 py-1.5 text-xs font-medium">
                            {detail.deviceLimit}
                          </div>

                          <ul className="space-y-1.5 text-xs text-muted-foreground">
                            {detail.highlights.map((item) => (
                              <li key={item} className="flex items-start gap-2">
                                <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                                <span>{item}</span>
                              </li>
                            ))}
                          </ul>
                        </div>

                        <Button
                          size="sm"
                          variant={isCurrent || isLowerTier ? "outline" : "default"}
                          className="mt-4 w-full"
                          disabled={busyPlan !== null || ((isCurrent || isLowerTier) && !billing)}
                          onClick={() => void handlePlanCheckout(plan.product_id)}
                        >
                          {buttonLabel}
                        </Button>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p className="text-xs text-muted-foreground">
                  This Hub is running in self-hosted mode without Stripe billing configured. You can apply an offline
                  Ed25519 license from the Fleet Dashboard&apos;s Manage License button.
                </p>
              )}

              {/* Dedicated Single-Tenant Box Callout */}
              <div className="rounded-lg border border-dashed bg-muted/20 p-4">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Server className="h-4 w-4 text-primary" />
                      <h3 className="text-base font-semibold">{DEDICATED_BOX_DETAIL.title}</h3>
                      <Badge variant="outline">{DEDICATED_BOX_DETAIL.badge}</Badge>
                    </div>
                    <p className="text-xs text-muted-foreground">{DEDICATED_BOX_DETAIL.audience}</p>
                  </div>
                  <div className="text-left sm:text-right">
                    <p className="text-lg font-bold">
                      {billingInterval === "year" ? DEDICATED_BOX_DETAIL.yearly : DEDICATED_BOX_DETAIL.monthly}
                    </p>
                    {billingInterval === "year" && (
                      <p className="text-[11px] font-medium text-emerald-400">
                        {DEDICATED_BOX_DETAIL.yearlyMonthly} · save 2 months
                      </p>
                    )}
                  </div>
                </div>
                <ul className="mt-3 grid gap-1.5 text-xs text-muted-foreground sm:grid-cols-2">
                  {DEDICATED_BOX_DETAIL.highlights.map((item) => (
                    <li key={item} className="flex items-start gap-2">
                      <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <a
                    href="https://openmeerkat.com/#pricing"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex h-8 items-center rounded-md border border-input bg-background px-3 text-xs font-medium hover:bg-muted"
                  >
                    Request a Dedicated Box
                    <ExternalLink className="ml-1.5 h-3.5 w-3.5" />
                  </a>
                  <span className="text-xs text-muted-foreground">
                    Provisioned in &lt; 5 minutes with turnkey Docker + Caddy + Cloudflare Edge routing.
                  </span>
                </div>
              </div>

              {issuedLicense && (
                <div className="space-y-2 rounded-md border border-emerald-600/40 bg-emerald-600/10 p-3">
                  <p className="text-xs font-medium">
                    Offline Ed25519 License Issued {new Date(issuedLicense.issued_at).toLocaleString()}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    Email delivery: {issuedLicense.delivery_status.toLowerCase()}
                    {issuedLicense.delivery_email ? ` to ${issuedLicense.delivery_email}` : ""}
                    {issuedLicense.delivered_at
                      ? ` · ${new Date(issuedLicense.delivered_at).toLocaleString()}`
                      : ""}
                  </p>
                  <code className="block max-h-24 overflow-auto break-all text-xs">
                    {issuedLicense.license_token}
                  </code>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      onClick={() => navigator.clipboard.writeText(issuedLicense.license_token)}
                    >
                      Copy license token
                    </Button>
                    {(issuedLicense.delivery_status === "FAILED" ||
                      issuedLicense.delivery_status === "RETRY") && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={async () => {
                          try {
                            await api.retryBillingLicenseDelivery();
                            setIssuedLicense(await api.billingLicense());
                            setErr(null);
                          } catch (e: unknown) {
                            setErr(e instanceof Error ? e.message : "Retry failed");
                          }
                        }}
                      >
                        Retry email delivery
                      </Button>
                    )}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* ====================================================================
          TAB 2: ALERTS & CHANNELS
         ==================================================================== */}
      {activeTab === "alerts" && (
        <div className="space-y-6">
          {/* Legacy Appliance Email-to-Alert Receiver */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Mail className="h-4 w-4" />
                Appliance Email-to-Alert Receiver (Zero-Agent)
              </CardTitle>
              <p className="text-xs text-muted-foreground">
                Bring devices that cannot run an agent — APC/CyberPower UPS units, Synology/TrueNAS boxes, Proxmox
                hosts, Veeam backups, or printers — straight into OpenMeerkat Alerts via Cloudflare Email Routing.
                Severity (CRITICAL/HIGH/WARNING) and recovery (&ldquo;RESOLVED:&rdquo;, &ldquo;restored&rdquo;, &ldquo;[OK]&rdquo;) are
                classified automatically at the edge.
              </p>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <div className="flex flex-col gap-2 rounded-md border bg-muted/30 p-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <p className="text-xs text-muted-foreground">Your workspace alert email address</p>
                  <code className="text-sm font-semibold">{alertEmailAddress}</code>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    navigator.clipboard.writeText(alertEmailAddress);
                    setCopiedEmail(true);
                    setTimeout(() => setCopiedEmail(false), 2000);
                  }}
                >
                  {copiedEmail ? (
                    <>
                      <Check className="mr-1.5 h-3.5 w-3.5 text-emerald-400" />
                      Copied
                    </>
                  ) : (
                    <>
                      <Copy className="mr-1.5 h-3.5 w-3.5" />
                      Copy address
                    </>
                  )}
                </Button>
              </div>
              <p className="text-xs text-muted-foreground">
                Point your appliance&apos;s SMTP alert recipient to this address. Incoming alerts show up on your Fleet
                Dashboard and automatically fan out to your Discord, Slack, Webhook, or SMTP channels below.
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Alert triggers</CardTitle>
              <p className="text-xs text-muted-foreground">
                Evaluated continuously against live agent telemetry. Built-in flap protection suppresses duplicate
                notifications if an identical condition resolves and re-fires rapidly.
              </p>
            </CardHeader>
            <CardContent className="space-y-2">
              {rules.map((r) => (
                <div
                  key={r.id}
                  className="flex min-w-0 flex-col gap-3 rounded-md border p-3 text-sm sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{r.name}</span>
                      <Badge variant="secondary">{r.severity}</Badge>
                      {r.is_builtin && <Badge variant="outline">builtin</Badge>}
                    </div>
                    <p className="text-xs text-muted-foreground">
                      <code>
                        {r.metric} {r.comparator} {r.threshold ?? "—"}
                        {r.duration_sec ? ` for ${r.duration_sec}s` : ""}
                      </code>
                      {METRIC_DESCRIPTION[r.metric] ? ` · ${METRIC_DESCRIPTION[r.metric]}` : ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-3">
                    <Switch
                      aria-label={`${r.enabled ? "Disable" : "Enable"} ${r.name}`}
                      checked={r.enabled}
                      onCheckedChange={(v) => guard(() => api.updateAlertRule(r.id, { enabled: v }))}
                    />
                    {!r.is_builtin && (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => guard(() => api.deleteAlertRule(r.id))}
                      >
                        Delete
                      </Button>
                    )}
                  </div>
                </div>
              ))}
              <NewRuleForm onCreate={(b) => guard(() => api.createAlertRule(b))} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Notification channels</CardTitle>
              <p className="text-xs text-muted-foreground">
                Where OpenMeerkat delivers firing and resolved alerts. Add one or more receivers filtered by minimum
                severity, and send a live test payload at any time.
              </p>
            </CardHeader>
            <CardContent className="space-y-3">
              {channelNotice && (
                <p
                  role={channelNotice.tone === "error" ? "alert" : "status"}
                  aria-live="polite"
                  className={
                    channelNotice.tone === "error" ? "text-sm text-destructive" : "text-sm text-emerald-500"
                  }
                >
                  {channelNotice.message}
                </p>
              )}
              {channels.length === 0 && (
                <p className="text-xs text-muted-foreground">
                  No notification channels configured yet. Add Discord, Slack, a generic webhook, or SMTP below.
                </p>
              )}
              {channels.map((c) => (
                <div key={c.id} className="rounded-md border p-3 text-sm">
                  <div className="flex min-w-0 flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                    <div className="flex min-w-0 flex-wrap items-center gap-2">
                      <span className="font-medium">{c.name}</span>
                      <Badge variant="secondary">{c.kind}</Badge>
                      <Badge variant="outline">≥ {c.min_severity}</Badge>
                      {c.muted_until && new Date(c.muted_until) > new Date() && (
                        <Badge variant="warning">muted</Badge>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Switch
                        aria-label={`${c.enabled ? "Disable" : "Enable"} ${c.name}`}
                        checked={c.enabled}
                        onCheckedChange={(v) => guard(() => api.updateChannel(c.id, { enabled: v }))}
                      />
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={channelBusy !== null}
                        onClick={() => testNotificationChannel(c)}
                      >
                        {channelBusy === c.id ? "Testing…" : "Test"}
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => guard(() => api.muteChannel(c.id, 60))}>
                        Mute 1h
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => guard(() => api.deleteChannel(c.id))}>
                        Delete
                      </Button>
                    </div>
                  </div>
                  {c.last_error && (
                    <p className="mt-1 text-xs text-destructive">last error: {c.last_error}</p>
                  )}
                  {c.last_sent_at && !c.last_error && (
                    <p className="mt-1 text-xs text-muted-foreground">
                      last delivered {new Date(c.last_sent_at).toLocaleString()}
                    </p>
                  )}
                </div>
              ))}

              <div className="space-y-2 rounded-md border border-dashed p-3">
                <p className="text-xs font-medium">Add notification channel</p>
                <p className="text-xs text-muted-foreground">{KIND_DESCRIPTION[kind]}</p>
                <div className="grid gap-2 sm:grid-cols-2">
                  <Input
                    aria-label="Channel name"
                    placeholder="Channel name (e.g. Ops Discord)"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                  />
                  <select
                    aria-label="Channel type"
                    className="h-11 min-w-0 rounded-md border border-input bg-background px-2 text-sm sm:h-9"
                    value={kind}
                    onChange={(e) => setKind(e.target.value as Channel["kind"])}
                  >
                    {["discord", "slack", "webhook", "smtp"].map((k) => (
                      <option key={k} value={k}>
                        {k}
                      </option>
                    ))}
                  </select>
                </div>
                <Input
                  aria-label="Channel configuration JSON"
                  placeholder={KIND_HINT[kind]}
                  value={config}
                  onChange={(e) => setConfig(e.target.value)}
                />
                <div className="flex items-center gap-2">
                  <select
                    aria-label="Minimum severity"
                    className="h-11 rounded-md border border-input bg-background px-2 text-sm sm:h-9"
                    value={minSev}
                    onChange={(e) => setMinSev(e.target.value)}
                  >
                    {["INFO", "WARNING", "HIGH", "CRITICAL"].map((s) => (
                      <option key={s}>{s}</option>
                    ))}
                  </select>
                  <Button
                    size="sm"
                    disabled={!name.trim() || !config.trim() || channelBusy !== null}
                    onClick={addAndTestChannel}
                  >
                    {channelBusy === "create" ? "Adding & testing…" : "Add & test channel"}
                  </Button>
                </div>
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {/* ====================================================================
          TAB 3: DEVICES & TOKENS
         ==================================================================== */}
      {activeTab === "devices" && (
        <div className="space-y-6">
          {agentTokens !== null && (
            <Card>
              <CardHeader>
                <CardTitle>Agent enrollment tokens</CardTitle>
                <p className="text-xs text-muted-foreground">
                  Scoped secrets presented by edge agents (`meerkatnode`) to join a specific room/client group. Revoke a
                  token anytime without impacting other rooms.
                </p>
              </CardHeader>
              <CardContent className="space-y-2">
                {newAgentToken && (
                  <div className="rounded-md border border-emerald-600/40 bg-emerald-600/10 p-2 text-xs">
                    Copy now and set as the agent&apos;s AUTH_TOKEN — shown once:
                    <code className="ml-1 break-all font-mono">{newAgentToken}</code>
                  </div>
                )}
                {agentTokens.map((t) => (
                  <div
                    key={t.id}
                    className="flex min-w-0 flex-col gap-3 rounded-md border p-2.5 text-sm sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="min-w-0">
                      <span className="font-medium">{t.name}</span>{" "}
                      <Badge variant="outline">{t.group_slug}</Badge>
                      {t.revoked && <Badge variant="destructive">revoked</Badge>}
                      <p className="text-xs text-muted-foreground">
                        {t.expires_at ? `expires ${new Date(t.expires_at).toLocaleDateString()}` : "no expiry"}
                        {t.last_used_at
                          ? ` · last used ${new Date(t.last_used_at).toLocaleString()}`
                          : " · never used"}
                      </p>
                    </div>
                    {!t.revoked && (
                      <Button size="sm" variant="ghost" onClick={() => guard(() => api.revokeAgentToken(t.id))}>
                        Revoke
                      </Button>
                    )}
                  </div>
                ))}
                <NewAgentTokenForm
                  onCreate={async (body) => {
                    try {
                      const result = await api.createAgentToken(body);
                      setNewAgentToken(result.token);
                      await load();
                    } catch (e: unknown) {
                      setErr(e instanceof Error ? e.message : "Failed to create enrollment token");
                    }
                  }}
                />
              </CardContent>
            </Card>
          )}

          {tokens !== null && (
            <Card>
              <CardHeader>
                <CardTitle>API tokens &amp; client portals</CardTitle>
                <p className="text-xs text-muted-foreground">
                  Issue Bearer tokens for automation scripts, AI MCP clients (Claude/Cursor), or read-only client
                  portals locked to a single customer room (`viewer` role + group slug).
                </p>
              </CardHeader>
              <CardContent className="space-y-2">
                {newToken && (
                  <div className="rounded-md border border-emerald-600/40 bg-emerald-600/10 p-2 text-xs">
                    Copy now — shown once:
                    <code className="ml-1 break-all font-mono">{newToken}</code>
                  </div>
                )}
                {tokens.map((t) => (
                  <div
                    key={t.id}
                    className="flex min-w-0 flex-col gap-3 rounded-md border p-2.5 text-sm sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="min-w-0">
                      <span className="font-medium">{t.name}</span>{" "}
                      <Badge variant="secondary">{t.role}</Badge>{" "}
                      {t.group_id && <Badge variant="outline">scoped</Badge>}
                      {t.revoked && <Badge variant="destructive">revoked</Badge>}
                      <p className="text-xs text-muted-foreground">
                        by {t.created_by} ·{" "}
                        {t.last_used_at ? `last used ${new Date(t.last_used_at).toLocaleString()}` : "never used"}
                      </p>
                    </div>
                    {!t.revoked && (
                      <Button size="sm" variant="ghost" onClick={() => guard(() => api.revokeToken(t.id))}>
                        Revoke
                      </Button>
                    )}
                  </div>
                ))}
                <NewTokenForm
                  onCreate={async (b) => {
                    try {
                      const res = await api.createToken(b);
                      setNewToken(res.token);
                      await load();
                    } catch (e: unknown) {
                      setErr(e instanceof Error ? e.message : "Failed to create API token");
                    }
                  }}
                />
              </CardContent>
            </Card>
          )}

          {nodes !== null && (
            <Card>
              <CardHeader>
                <CardTitle>Retired nodes ({retiredNodes.length})</CardTitle>
                <p className="text-xs text-muted-foreground">
                  Permanently forget offline machines that have been decommissioned to free device quota and tidy up
                  your fleet matrix. Online or reconnecting nodes cannot be deleted.
                </p>
              </CardHeader>
              <CardContent className="space-y-3 text-sm">
                {nodeMsg && (
                  <p role="status" aria-live="polite" className="text-sm text-muted-foreground">
                    {nodeMsg}
                  </p>
                )}
                {retiredNodes.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No retired nodes to clean up.</p>
                ) : (
                  retiredNodes.map((node) => (
                    <div key={node.node_id} className="rounded-md border p-3">
                      <div className="flex min-w-0 flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                        <div className="min-w-0">
                          <p className="break-words font-medium">{node.hostname}</p>
                          <p className="break-all text-xs text-muted-foreground">
                            {node.node_id} · last seen{" "}
                            {node.last_seen ? new Date(node.last_seen).toLocaleString() : "never"}
                          </p>
                        </div>
                        {confirmingNode !== node.node_id && (
                          <Button
                            size="sm"
                            variant="destructive"
                            onClick={() => {
                              setConfirmingNode(node.node_id);
                              setNodeMsg(null);
                            }}
                          >
                            Forget node
                          </Button>
                        )}
                      </div>
                      {confirmingNode === node.node_id && (
                        <div
                          role="group"
                          aria-label={`Confirm removal of ${node.hostname}`}
                          className="mt-3 space-y-3 rounded-md border border-destructive/40 bg-destructive/5 p-3"
                        >
                          <p>
                            This permanently deletes stored telemetry, alerts, Vault backups, and remote-command
                            history for <strong>{node.hostname}</strong>. A running agent will register itself again.
                          </p>
                          <div className="flex flex-wrap gap-2">
                            <Button
                              size="sm"
                              variant="destructive"
                              disabled={forgettingNode === node.node_id}
                              onClick={async () => {
                                setForgettingNode(node.node_id);
                                setNodeMsg(null);
                                try {
                                  await api.deleteNode(node.node_id);
                                  setNodes(
                                    (current) => current?.filter((item) => item.node_id !== node.node_id) ?? null,
                                  );
                                  setConfirmingNode(null);
                                  setNodeMsg(`${node.hostname} was forgotten.`);
                                  setErr(null);
                                } catch (e: unknown) {
                                  setErr(e instanceof Error ? e.message : "Delete failed");
                                } finally {
                                  setForgettingNode(null);
                                }
                              }}
                            >
                              {forgettingNode === node.node_id ? "Forgetting…" : "Delete stored node"}
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={forgettingNode === node.node_id}
                              onClick={() => setConfirmingNode(null)}
                            >
                              Cancel
                            </Button>
                          </div>
                        </div>
                      )}
                    </div>
                  ))
                )}
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeader>
              <CardTitle>Operator token (Advanced)</CardTitle>
              <p className="text-xs text-muted-foreground">
                Only needed for self-hosted hubs using a static <code>ADMIN_TOKEN</code> or when switching browser
                sessions to a specific API token. Managed Cloud accounts sign in automatically via email &amp; password.
              </p>
            </CardHeader>
            <CardContent className="flex flex-col gap-2 sm:flex-row">
              <Input
                aria-label="Operator token"
                type="password"
                placeholder="ADMIN_TOKEN or API Bearer token"
                value={token}
                onChange={(e) => setToken(e.target.value)}
              />
              <Button
                variant="outline"
                onClick={() => {
                  setAdminToken(token.trim());
                  load();
                }}
              >
                Save
              </Button>
            </CardContent>
          </Card>
        </div>
      )}

      {/* ====================================================================
          TAB 4: INTEGRATIONS & AI
         ==================================================================== */}
      {activeTab === "integrations" && (
        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Activity className="h-4 w-4" />
                Cloudflare Edge Receiver &amp; External Watchdog
              </CardTitle>
              <p className="text-xs text-muted-foreground">
                Agents can connect through Cloudflare&apos;s global Anycast edge at{" "}
                <code>wss://ingest.openmeerkat.com/api/v1/agent/stream</code> for edge auth gating, DDoS shielding, and
                zero-downtime migrations to Dedicated Boxes. An independent Cloudflare Cron Watchdog also probes hub
                health every 5 minutes from outside your VPS network.
              </p>
            </CardHeader>
            <CardContent className="flex flex-wrap items-center gap-3 text-xs">
              <a
                href="https://ingest.openmeerkat.com/watchdog/status"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-8 items-center rounded-md border border-input bg-background px-3 font-medium hover:bg-muted"
              >
                View Live Watchdog Status
                <ExternalLink className="ml-1.5 h-3.5 w-3.5" />
              </a>
              <a
                href="https://ingest.openmeerkat.com/health"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-8 items-center rounded-md border border-input bg-background px-3 font-medium hover:bg-muted"
              >
                Edge Ingest Health
                <ExternalLink className="ml-1.5 h-3.5 w-3.5" />
              </a>
            </CardContent>
          </Card>

          <AgentUpdatesPanel />
          <Action1Panel />
          <MigrationAndMcpPanel />
        </div>
      )}

      {/* ====================================================================
          TAB 5: ENTERPRISE & SECURITY
         ==================================================================== */}
      {activeTab === "enterprise" && (
        <div className="space-y-6">
          <AccountSecurityPanel />
          <EnterpriseSettingsPanel />
        </div>
      )}
    </main>
  );
}

function NewAgentTokenForm({ onCreate }: { onCreate: (b: Record<string, unknown>) => void }) {
  const [name, setName] = useState("");
  const [groupSlug, setGroupSlug] = useState("default");
  const [expires, setExpires] = useState("90");
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-md border border-dashed p-3">
      <Input
        aria-label="Agent token name"
        className="w-full sm:w-40"
        placeholder="Agent token name"
        value={name}
        onChange={(e) => setName(e.target.value)}
      />
      <Input
        aria-label="Agent group slug"
        className="w-full sm:w-36"
        placeholder="group slug"
        value={groupSlug}
        onChange={(e) => setGroupSlug(e.target.value)}
      />
      <Input
        aria-label="Agent token expiration in days"
        className="w-full sm:w-28"
        type="number"
        min="1"
        max="365"
        value={expires}
        onChange={(e) => setExpires(e.target.value)}
      />
      <Button
        size="sm"
        disabled={!name.trim() || !groupSlug.trim()}
        onClick={() => {
          onCreate({
            name: name.trim(),
            group_slug: groupSlug.trim(),
            expires_in_days: expires ? Number(expires) : null,
          });
          setName("");
        }}
      >
        Create enrollment token
      </Button>
    </div>
  );
}

function NewTokenForm({ onCreate }: { onCreate: (b: Record<string, unknown>) => void }) {
  const [name, setName] = useState("");
  const [role, setRole] = useState("viewer");
  const [groupSlug, setGroupSlug] = useState("");
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-md border border-dashed p-3">
      <Input
        aria-label="API token name"
        className="w-full sm:w-40"
        placeholder="Token name"
        value={name}
        onChange={(e) => setName(e.target.value)}
      />
      <select
        aria-label="API token role"
        className="h-11 rounded-md border border-input bg-background px-2 text-sm sm:h-9"
        value={role}
        onChange={(e) => setRole(e.target.value)}
      >
        {["viewer", "admin", "owner"].map((r) => (
          <option key={r}>{r}</option>
        ))}
      </select>
      {role === "viewer" && (
        <Input
          aria-label="API token group slug"
          className="w-full sm:w-40"
          placeholder="group slug (optional)"
          value={groupSlug}
          onChange={(e) => setGroupSlug(e.target.value)}
        />
      )}
      <Button
        size="sm"
        disabled={!name.trim()}
        onClick={() => {
          onCreate({
            name: name.trim(),
            role,
            group_slug: role === "viewer" && groupSlug.trim() ? groupSlug.trim() : null,
          });
          setName("");
          setGroupSlug("");
        }}
      >
        Create token
      </Button>
    </div>
  );
}

function NewRuleForm({ onCreate }: { onCreate: (b: Record<string, unknown>) => void }) {
  const [name, setName] = useState("");
  const [metric, setMetric] = useState("cpu_usage_pct");
  const [comparator, setComparator] = useState("gt");
  const [threshold, setThreshold] = useState("90");
  const [severity, setSeverity] = useState("WARNING");

  return (
    <div className="flex flex-wrap items-center gap-2 rounded-md border border-dashed p-3">
      <Input
        aria-label="Alert rule name"
        className="w-full sm:w-40"
        placeholder="Rule name"
        value={name}
        onChange={(e) => setName(e.target.value)}
      />
      <select
        aria-label="Alert metric"
        className="h-11 min-w-0 rounded-md border border-input bg-background px-2 text-sm sm:h-9"
        value={metric}
        onChange={(e) => setMetric(e.target.value)}
      >
        {["cpu_usage_pct", "ram_usage_pct", "load_1", "container_updates_available"].map((m) => (
          <option key={m}>{m}</option>
        ))}
      </select>
      <select
        aria-label="Alert comparator"
        className="h-11 rounded-md border border-input bg-background px-2 text-sm sm:h-9"
        value={comparator}
        onChange={(e) => setComparator(e.target.value)}
      >
        {["gt", "lt", "eq", "ne"].map((c) => (
          <option key={c}>{c}</option>
        ))}
      </select>
      <Input
        aria-label="Alert threshold"
        className="w-24"
        type="number"
        value={threshold}
        onChange={(e) => setThreshold(e.target.value)}
      />
      <select
        aria-label="Alert severity"
        className="h-11 rounded-md border border-input bg-background px-2 text-sm sm:h-9"
        value={severity}
        onChange={(e) => setSeverity(e.target.value)}
      >
        {["INFO", "WARNING", "HIGH", "CRITICAL"].map((s) => (
          <option key={s}>{s}</option>
        ))}
      </select>
      <Button
        size="sm"
        disabled={!name.trim()}
        onClick={() => {
          onCreate({
            name: name.trim(),
            metric,
            comparator,
            threshold: Number(threshold),
            severity,
          });
          setName("");
        }}
      >
        Add rule
      </Button>
    </div>
  );
}
