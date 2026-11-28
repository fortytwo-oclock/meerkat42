"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, CreditCard, ExternalLink, Plus, Server, Settings, ShieldCheck } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { AddDeviceModal } from "@/components/add-device-modal";
import { api, type Group } from "@/lib/api";

type PortalData = Awaited<ReturnType<typeof api.portalSummary>>;

const PLAN_LABELS: Record<
  string,
  { title: string; monthly: string; yearly: string; yearlyMonthly: string; blurb: string }
> = {
  home: {
    title: "Home Cloud",
    monthly: "$5 / mo",
    yearly: "$50 / yr",
    yearlyMonthly: "$4.17/mo effective",
    blurb: "Up to 10 devices · home servers & family PCs",
  },
  power: {
    title: "Power User",
    monthly: "$12 / mo",
    yearly: "$120 / yr",
    yearlyMonthly: "$10/mo effective",
    blurb: "Up to 30 devices · homelabs & studios",
  },
  team: {
    title: "Team / MSP",
    monthly: "$29 / mo",
    yearly: "$290 / yr",
    yearlyMonthly: "$24.17/mo effective",
    blurb: "Up to 100 devices · team RBAC & alerts",
  },
  enterprise: {
    title: "Enterprise",
    monthly: "$99 / mo",
    yearly: "$990 / yr",
    yearlyMonthly: "$82.50/mo effective",
    blurb: "Unlimited devices · SSO, Geofencing, SIEM & White-label",
  },
};

export default function PortalPage() {
  const [data, setData] = useState<PortalData | null>(null);
  const [groups, setGroups] = useState<Group[]>([]);
  const [loading, setLoading] = useState(true);
  const [addOpen, setAddOpen] = useState(false);
  const [interval, setInterval] = useState<"month" | "year">("month");
  const [busyPlan, setBusyPlan] = useState<string | null>(null);
  const [billingErr, setBillingErr] = useState<string | null>(null);
  const [billingMsg, setBillingMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [summary, grpRes] = await Promise.all([api.portalSummary(), api.groups()]);
      setData(summary);
      setGroups(grpRes.groups || []);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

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
  const quotaPct = data.license.is_unlimited
    ? 0
    : Math.min(
        100,
        Math.round((data.license.current_nodes_count / Math.max(1, data.license.max_nodes)) * 100),
      );

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-6">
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
              Security &amp; AI MCP
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-muted-foreground">Active enrollment tokens</span>
              <span className="font-medium">{data.fleet.active_agent_tokens}</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-muted-foreground">Client groups</span>
              <span className="font-medium">{data.fleet.groups_count}</span>
            </div>
            <div className="truncate rounded bg-muted/60 px-2 py-1 font-mono text-[11px]">
              {data.tenant.mcp_endpoint}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="flex items-center gap-2 text-sm font-medium text-muted-foreground">
              <Settings className="h-4 w-4" />
              Quick Links
            </CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            <Link href="/settings">
              <Button variant="outline" size="sm" className="w-full justify-between">
                Settings, Action1 &amp; MCP
                <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            </Link>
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
          </CardContent>
        </Card>
      </div>

      {data.billing.stripe_configured && data.billing.plans.length > 0 && (
        <Card>
          <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <CardTitle className="flex items-center gap-2 text-base">
                <CreditCard className="h-4 w-4" />
                Managed Cloud Plans &amp; Device Scaling
              </CardTitle>
              <p className="text-xs text-muted-foreground">
                Switch plans or move to yearly billing anytime with automatic Stripe proration.
              </p>
            </div>

            {anyAnnual && (
              <div className="inline-flex items-center rounded-md border bg-muted/40 p-1 text-xs">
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
          <CardContent className="space-y-3">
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
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {data.billing.plans.map((plan) => {
                const meta = PLAN_LABELS[plan.tier] ?? {
                  title: plan.tier,
                  monthly: "Custom",
                  yearly: "Custom",
                  yearlyMonthly: "",
                  blurb: `Up to ${plan.max_nodes} devices`,
                };
                const isCurrentTier = data.license.active_tier === plan.tier;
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
                      : data.billing.has_subscription
                        ? `Switch to ${meta.title}${showingYearly ? " (Yearly)" : ""}`
                        : `Start ${meta.title}${showingYearly ? " Yearly" : ""}`;

                return (
                  <div
                    key={plan.product_id}
                    className={`flex flex-col justify-between rounded-lg border p-4 ${
                      isCurrentTier ? "border-primary bg-primary/5" : "bg-background"
                    }`}
                  >
                    <div className="space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="text-sm font-semibold">{meta.title}</span>
                        {isCurrentTier && <Badge>Current Tier</Badge>}
                      </div>
                      <p className="text-lg font-bold">
                        {showingYearly ? meta.yearly : meta.monthly}
                      </p>
                      {showingYearly && meta.yearlyMonthly && (
                        <p className="text-[11px] font-medium text-emerald-400">
                          {meta.yearlyMonthly} · save 2 months
                        </p>
                      )}
                      <p className="text-xs text-muted-foreground">{meta.blurb}</p>
                    </div>
                    <Button
                      size="sm"
                      variant={isCurrentTier ? "outline" : "default"}
                      className="mt-4 w-full"
                      disabled={
                        busyPlan !== null ||
                        (isCurrentTier && !data.billing.has_subscription)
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

      <AddDeviceModal open={addOpen} onClose={() => setAddOpen(false)} groups={groups} />
    </main>
  );
}
