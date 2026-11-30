"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Building2,
  CheckCircle2,
  CreditCard,
  Package,
  RefreshCw,
  Search,
  Server,
  ShieldAlert,
  ShieldCheck,
  Users,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { api, type PlatformAdminOverview, type PlatformAdminTenantRow } from "@/lib/api";

type AdminTab = "overview" | "workspaces" | "users" | "activity";

const TIER_OPTIONS = ["community", "home", "power", "team", "enterprise", "dedicated"] as const;

function formatDate(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}

export default function PlatformAdminPage() {
  const [data, setData] = useState<PlatformAdminOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [tab, setTab] = useState<AdminTab>("overview");
  const [search, setSearch] = useState("");
  const [busyTenant, setBusyTenant] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.platformAdminOverview();
      setData(res);
    } catch (e) {
      setError(
        e instanceof Error
          ? e.message
          : "Platform Administrator access is required to view this dashboard.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const filteredTenants = useMemo(() => {
    const list = data?.tenants ?? [];
    const q = search.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (t) =>
        t.name.toLowerCase().includes(q) ||
        t.slug.toLowerCase().includes(q) ||
        t.active_tier.toLowerCase().includes(q) ||
        t.owner_emails.some((e) => e.toLowerCase().includes(q)),
    );
  }, [data, search]);

  const filteredUsers = useMemo(() => {
    const list = data?.users ?? [];
    const q = search.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (u) =>
        u.email.toLowerCase().includes(q) ||
        u.display_name.toLowerCase().includes(q) ||
        u.tenant_slug.toLowerCase().includes(q) ||
        u.tenant_name.toLowerCase().includes(q),
    );
  }, [data, search]);

  async function handleChangeTier(tenant: PlatformAdminTenantRow, newTier: string) {
    if (newTier === tenant.active_tier) return;
    setBusyTenant(tenant.id);
    setNotice(null);
    setError(null);
    try {
      await api.platformAdminSetTier(
        tenant.id,
        newTier,
        365,
        `Platform Admin tier update (${tenant.active_tier} -> ${newTier})`,
      );
      setNotice(`Updated "${tenant.name}" (${tenant.slug}) to ${newTier.toUpperCase()} tier.`);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to update workspace tier.");
    } finally {
      setBusyTenant(null);
    }
  }

  async function handleToggleActive(tenant: PlatformAdminTenantRow) {
    setBusyTenant(tenant.id);
    setNotice(null);
    setError(null);
    try {
      await api.platformAdminSetStatus(tenant.id, !tenant.is_active);
      setNotice(
        !tenant.is_active
          ? `Reactivated workspace "${tenant.name}".`
          : `Suspended workspace "${tenant.name}".`,
      );
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to update workspace status.");
    } finally {
      setBusyTenant(null);
    }
  }

  if (loading && !data) {
    return (
      <main className="mx-auto max-w-7xl p-6">
        <p className="text-sm text-muted-foreground">Loading Platform Admin console…</p>
      </main>
    );
  }

  if (error && !data) {
    return (
      <main className="mx-auto max-w-2xl p-6">
        <Card className="border-destructive/40">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base text-destructive">
              <ShieldAlert className="h-5 w-5" />
              Platform Administrator Access Required
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm text-muted-foreground">
            <p>{error}</p>
            <p className="text-xs">
              Configure <code>PLATFORM_ADMIN_EMAILS</code> in your Hub environment or sign in with
              the root operator token to unlock cross-tenant analytics.
            </p>
          </CardContent>
        </Card>
      </main>
    );
  }

  if (!data) return null;
  const { kpis } = data;

  return (
    <main className="mx-auto max-w-7xl space-y-6 p-4 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
              <ShieldCheck className="h-6 w-6 text-emerald-400" />
              Platform Admin Console
            </h1>
            <Badge variant={kpis.stripe_mode === "live" ? "success" : "warning"} className="uppercase">
              Stripe {kpis.stripe_mode}
            </Badge>
          </div>
          <p className="text-xs text-muted-foreground">
            Cross-tenant workspaces, accounts, subscriptions, device usage, and webhook health ·
            Updated {formatDate(data.generated_at)}
          </p>
        </div>

        <Button size="sm" variant="outline" disabled={loading} onClick={() => void load()}>
          <RefreshCw className={`mr-1.5 h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </Button>
      </div>

      {notice && (
        <div className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {error}
        </div>
      )}

      {/* Navigation Tabs */}
      <nav className="flex flex-wrap gap-1.5 rounded-lg border bg-muted/30 p-1.5">
        {(
          [
            ["overview", "Overview", Activity],
            ["workspaces", `Workspaces (${data.tenants.length})`, Building2],
            ["users", `Users (${data.users.length})`, Users],
            ["activity", "Audit & Webhooks", CreditCard],
          ] as const
        ).map(([id, label, Icon]) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`inline-flex items-center gap-1.5 rounded-md px-3.5 py-1.5 text-sm font-medium transition-colors ${
              tab === id
                ? "bg-background text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <Icon className="h-4 w-4" />
            {label}
          </button>
        ))}
      </nav>

      {/* TAB 1: OVERVIEW */}
      {tab === "overview" && (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                  <Building2 className="h-4 w-4" />
                  Workspaces
                </CardTitle>
              </CardHeader>
              <CardContent>
                <p className="text-2xl font-bold">
                  {kpis.active_tenants}{" "}
                  <span className="text-sm font-normal text-muted-foreground">
                    / {kpis.total_tenants} total
                  </span>
                </p>
                <p className="mt-1 text-xs text-muted-foreground">
                  {kpis.active_subscriptions} paid · {kpis.trialing_subscriptions} trialing
                </p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                  <Users className="h-4 w-4" />
                  User Accounts
                </CardTitle>
              </CardHeader>
              <CardContent>
                <p className="text-2xl font-bold">{kpis.total_users}</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  {kpis.mfa_enabled_users} 2FA enabled · +{kpis.recent_signups_7d} in last 7 days
                </p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                  <CreditCard className="h-4 w-4" />
                  Estimated MRR
                </CardTitle>
              </CardHeader>
              <CardContent>
                <p className="text-2xl font-bold">${kpis.estimated_mrr_usd.toFixed(0)} / mo</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  {kpis.webhook_failures_24h > 0
                    ? `${kpis.webhook_failures_24h} Stripe webhook failure(s) in 24h`
                    : "0 Stripe webhook failures in 24h"}
                </p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                  <Server className="h-4 w-4" />
                  Fleet Devices Connected
                </CardTitle>
              </CardHeader>
              <CardContent>
                <p className="text-2xl font-bold">
                  {kpis.online_nodes}{" "}
                  <span className="text-sm font-normal text-muted-foreground">
                    / {kpis.total_nodes} online
                  </span>
                </p>
                <p className="mt-1 text-xs text-muted-foreground">
                  {kpis.stale_nodes} stale · {kpis.offline_nodes} offline
                </p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                  <Package className="h-4 w-4" />
                  Installed Plugins
                </CardTitle>
              </CardHeader>
              <CardContent>
                <p className="text-2xl font-bold">{kpis.installed_plugins_count}</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  Active open-source &amp; custom collectors across workspaces
                </p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                  <AlertTriangle className="h-4 w-4" />
                  Active Firing Alerts
                </CardTitle>
              </CardHeader>
              <CardContent>
                <p className="text-2xl font-bold">{kpis.active_alerts_count}</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  Open alerts across all monitored fleets
                </p>
              </CardContent>
            </Card>
          </div>

          <div className="grid gap-4 md:grid-cols-3">
            <Card>
              <CardHeader>
                <CardTitle className="text-sm">Workspaces by Tier</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                {Object.entries(data.tier_breakdown).length === 0 ? (
                  <p className="text-muted-foreground">No workspaces yet.</p>
                ) : (
                  Object.entries(data.tier_breakdown).map(([tier, count]) => (
                    <div key={tier} className="flex items-center justify-between">
                      <span className="uppercase text-muted-foreground">{tier}</span>
                      <Badge variant="secondary">{count}</Badge>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-sm">Devices by Platform</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                {Object.entries(data.nodes_by_platform).length === 0 ? (
                  <p className="text-muted-foreground">No devices reported yet.</p>
                ) : (
                  Object.entries(data.nodes_by_platform).map(([plat, count]) => (
                    <div key={plat} className="flex items-center justify-between">
                      <span className="uppercase text-muted-foreground">{plat}</span>
                      <Badge variant="outline">{count}</Badge>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-sm">Devices by Class</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                {Object.entries(data.nodes_by_class).length === 0 ? (
                  <p className="text-muted-foreground">No devices reported yet.</p>
                ) : (
                  Object.entries(data.nodes_by_class).map(([cls, count]) => (
                    <div key={cls} className="flex items-center justify-between">
                      <span className="capitalize text-muted-foreground">{cls.replace("_", " ")}</span>
                      <Badge variant="outline">{count}</Badge>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      )}

      {/* TAB 2: WORKSPACES & USAGE */}
      {tab === "workspaces" && (
        <div className="space-y-4">
          <div className="relative max-w-sm">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter workspaces by name, slug, email, tier…"
              className="pl-8"
            />
          </div>

          <div className="overflow-x-auto rounded-lg border">
            <table className="w-full text-left text-xs">
              <thead className="border-b bg-muted/40 text-muted-foreground">
                <tr>
                  <th className="px-3 py-2.5 font-medium">Workspace</th>
                  <th className="px-3 py-2.5 font-medium">Owners</th>
                  <th className="px-3 py-2.5 font-medium">Tier / Comp</th>
                  <th className="px-3 py-2.5 font-medium">Billing</th>
                  <th className="px-3 py-2.5 font-medium">Devices</th>
                  <th className="px-3 py-2.5 font-medium">Plugins / Alerts</th>
                  <th className="px-3 py-2.5 font-medium">Last Login</th>
                  <th className="px-3 py-2.5 font-medium text-right">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {filteredTenants.map((t) => (
                  <tr key={t.id} className="hover:bg-muted/20">
                    <td className="px-3 py-2.5">
                      <div className="font-medium text-foreground">{t.name}</div>
                      <div className="font-mono text-[11px] text-muted-foreground">{t.slug}</div>
                    </td>
                    <td className="px-3 py-2.5">
                      {t.owner_emails.length > 0 ? (
                        t.owner_emails.map((email) => (
                          <div key={email} className="text-foreground">
                            {email}
                          </div>
                        ))
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                      <div className="text-[11px] text-muted-foreground">
                        {t.users_count} user{t.users_count === 1 ? "" : "s"}
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      <select
                        aria-label={`Tier for ${t.slug}`}
                        disabled={busyTenant === t.id}
                        value={t.active_tier}
                        onChange={(e) => void handleChangeTier(t, e.target.value)}
                        className="h-8 rounded-md border border-input bg-background px-2 text-xs uppercase"
                      >
                        {TIER_OPTIONS.map((tier) => (
                          <option key={tier} value={tier}>
                            {tier}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="px-3 py-2.5">
                      <Badge
                        variant={
                          t.subscription_status === "active"
                            ? "success"
                            : t.subscription_status === "trialing"
                              ? "secondary"
                              : "outline"
                        }
                        className="uppercase"
                      >
                        {t.subscription_status}
                      </Badge>
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="font-medium">
                        {t.nodes_online} / {t.nodes_total} online
                      </div>
                      <div className="text-[11px] text-muted-foreground">
                        Quota: {t.max_nodes < 0 ? "Unlimited" : t.max_nodes}
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      <div>{t.plugins_count} plugins</div>
                      <div className="text-[11px] text-muted-foreground">
                        {t.active_alerts} firing alert{t.active_alerts === 1 ? "" : "s"}
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-muted-foreground">
                      {formatDate(t.last_login_at)}
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      <Button
                        size="sm"
                        variant={t.is_active ? "outline" : "default"}
                        className="h-7 text-xs"
                        disabled={busyTenant === t.id}
                        onClick={() => void handleToggleActive(t)}
                      >
                        {t.is_active ? "Suspend" : "Reactivate"}
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 3: USERS */}
      {tab === "users" && (
        <div className="space-y-4">
          <div className="relative max-w-sm">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search users by email, name, or workspace…"
              className="pl-8"
            />
          </div>

          <div className="overflow-x-auto rounded-lg border">
            <table className="w-full text-left text-xs">
              <thead className="border-b bg-muted/40 text-muted-foreground">
                <tr>
                  <th className="px-3 py-2.5 font-medium">User</th>
                  <th className="px-3 py-2.5 font-medium">Workspace</th>
                  <th className="px-3 py-2.5 font-medium">Role</th>
                  <th className="px-3 py-2.5 font-medium">Auth</th>
                  <th className="px-3 py-2.5 font-medium">Created</th>
                  <th className="px-3 py-2.5 font-medium">Last Login</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {filteredUsers.map((u) => (
                  <tr key={u.id} className="hover:bg-muted/20">
                    <td className="px-3 py-2.5">
                      <div className="font-medium text-foreground">{u.email}</div>
                      <div className="text-[11px] text-muted-foreground">{u.display_name}</div>
                    </td>
                    <td className="px-3 py-2.5">
                      <div>{u.tenant_name}</div>
                      <div className="font-mono text-[11px] text-muted-foreground">
                        {u.tenant_slug}
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      <Badge variant="outline" className="uppercase">
                        {u.role}
                      </Badge>
                    </td>
                    <td className="px-3 py-2.5">
                      {u.totp_enabled ? (
                        <Badge variant="success">2FA Enabled</Badge>
                      ) : u.email_verified ? (
                        <Badge variant="outline">Verified</Badge>
                      ) : (
                        <Badge variant="secondary">Standard</Badge>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-muted-foreground">
                      {formatDate(u.created_at)}
                    </td>
                    <td className="px-3 py-2.5 text-muted-foreground">
                      {formatDate(u.last_login_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 4: AUDIT & BILLING WEBHOOKS */}
      {tab === "activity" && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="text-sm">Recent Platform Audit Events</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-xs">
              {data.recent_audit.length === 0 ? (
                <p className="text-muted-foreground">No audit events recorded yet.</p>
              ) : (
                data.recent_audit.map((ev) => (
                  <div
                    key={ev.id}
                    className="flex items-start justify-between gap-2 rounded-md border bg-muted/20 p-2.5"
                  >
                    <div className="min-w-0 space-y-0.5">
                      <div className="font-medium text-foreground">
                        <code className="text-[11px]">{ev.action}</code>{" "}
                        <span className="text-muted-foreground">· {ev.tenant_slug}</span>
                      </div>
                      <div className="truncate text-[11px] text-muted-foreground">
                        {ev.actor} → {ev.target_type}:{ev.target_id}
                      </div>
                    </div>
                    <span className="shrink-0 text-[10px] text-muted-foreground">
                      {formatDate(ev.created_at)}
                    </span>
                  </div>
                ))
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-sm">Recent Stripe Webhooks</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-xs">
              {data.recent_webhooks.length === 0 ? (
                <p className="text-muted-foreground">No Stripe webhook events received yet.</p>
              ) : (
                data.recent_webhooks.map((wh) => (
                  <div
                    key={wh.event_id}
                    className="flex items-start justify-between gap-2 rounded-md border bg-muted/20 p-2.5"
                  >
                    <div className="min-w-0 space-y-0.5">
                      <div className="flex items-center gap-1.5 font-medium text-foreground">
                        {wh.status === "PROCESSED" ? (
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                        ) : (
                          <AlertTriangle className="h-3.5 w-3.5 text-amber-400" />
                        )}
                        <code className="text-[11px]">{wh.event_type}</code>
                        <Badge variant="outline" className="text-[10px]">
                          {wh.livemode ? "LIVE" : "TEST"}
                        </Badge>
                      </div>
                      {wh.error && (
                        <p className="truncate text-[11px] text-destructive">{wh.error}</p>
                      )}
                    </div>
                    <Badge
                      variant={
                        wh.status === "PROCESSED"
                          ? "success"
                          : wh.status === "FAILED"
                            ? "destructive"
                            : "secondary"
                      }
                    >
                      {wh.status}
                    </Badge>
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </main>
  );
}
