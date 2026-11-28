"use client";

import { useCallback, useEffect, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";

type Action1Status = Awaited<ReturnType<typeof api.action1Status>>;

export function Action1Panel() {
  const [status, setStatus] = useState<Action1Status | null>(null);
  const [endpointCount, setEndpointCount] = useState<number | null>(null);
  const [updateCount, setUpdateCount] = useState<number | null>(null);
  const [vulnCount, setVulnCount] = useState<number | null>(null);

  // Per-tenant credentials form (overrides Hub env vars when saved)
  const [showConfig, setShowConfig] = useState(false);
  const [region, setRegion] = useState("NorthAmerica");
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [orgId, setOrgId] = useState("");

  // Deployment push form
  const [endpointIds, setEndpointIds] = useState("");
  const [deployName, setDeployName] = useState("OpenMeerkat On-Demand Update Push");
  const [autoReboot, setAutoReboot] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const s = await api.action1Status();
      setStatus(s);
      setRegion(s.region || "NorthAmerica");
      setClientId(s.client_id || "");
      setOrgId(s.default_org_id || "");
      if (!s.configured) {
        setShowConfig(true);
      }
      if (s.configured) {
        const [ep, up, vu] = await Promise.allSettled([
          api.action1Endpoints(),
          api.action1Updates(),
          api.action1Vulnerabilities("Critical"),
        ]);
        if (ep.status === "fulfilled") setEndpointCount(ep.value.total);
        if (up.status === "fulfilled") setUpdateCount(up.value.total);
        if (vu.status === "fulfilled") setVulnCount(vu.value.total);
      } else {
        setEndpointCount(null);
        setUpdateCount(null);
        setVulnCount(null);
      }
    } catch {
      // Unauthenticated or unavailable
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSaveConfig = async () => {
    setBusy("save");
    setNotice(null);
    try {
      const updated = await api.updateAction1Config({
        region,
        client_id: clientId.trim(),
        client_secret: clientSecret.trim() || undefined,
        default_org_id: orgId.trim() || undefined,
      });
      setStatus(updated);
      setClientSecret("");
      setShowConfig(false);
      setNotice({
        tone: "ok",
        text: "Action1 API credentials saved for your workspace.",
      });
      await load();
    } catch (e: unknown) {
      setNotice({
        tone: "err",
        text: e instanceof Error ? e.message : "Failed to save Action1 credentials.",
      });
    } finally {
      setBusy(null);
    }
  };

  const handleClearConfig = async () => {
    setBusy("clear");
    setNotice(null);
    try {
      await api.clearAction1Config();
      setClientId("");
      setClientSecret("");
      setOrgId("");
      setNotice({
        tone: "ok",
        text: "Cleared Dashboard Action1 credentials (reverts to server env vars if configured).",
      });
      await load();
    } catch (e: unknown) {
      setNotice({
        tone: "err",
        text: e instanceof Error ? e.message : "Failed to clear Action1 credentials.",
      });
    } finally {
      setBusy(null);
    }
  };

  const handlePushUpdates = async () => {
    setBusy("deploy");
    setNotice(null);
    try {
      const ids = endpointIds
        .split(",")
        .map((x) => x.trim())
        .filter(Boolean);
      const res = await api.action1DeployUpdates({
        name: deployName.trim() || "OpenMeerkat On-Demand Update Push",
        endpoint_ids: ids,
        auto_reboot: autoReboot,
      });
      const depId = String((res.deployment?.id as string | undefined) || "queued");
      setNotice({
        tone: "ok",
        text: `Action1 update push queued (deployment: ${depId}) for ${
          ids.length ? `${ids.length} endpoint(s)` : "ALL managed endpoints"
        }.`,
      });
    } catch (e: unknown) {
      setNotice({
        tone: "err",
        text: e instanceof Error ? e.message : "Failed to trigger Action1 update push.",
      });
    } finally {
      setBusy(null);
    }
  };

  const regions = status?.supported_regions ?? ["NorthAmerica", "NA-2", "Europe", "UK", "Australia"];

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle>Action1 Patch Management &amp; Update Push</CardTitle>
            <p className="mt-1 text-xs text-muted-foreground">
              Connect your Action1 OAuth 2.0 API credentials right here (or via <code>ACTION1_*</code> env vars when
              self-hosting) to inspect missing OS/app patches, Critical CVEs, and push updates via UI or AI MCP tools.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {status?.source && status.source !== "none" && (
              <Badge variant="outline">
                Source: {status.source === "env" ? "Server Env" : "Dashboard"}
              </Badge>
            )}
            {status && <Badge variant="outline">{status.region}</Badge>}
            <Badge variant={status?.configured ? "default" : "secondary"}>
              {status?.configured ? "Connected" : "Not Configured"}
            </Badge>
            <Button size="sm" variant="outline" onClick={() => setShowConfig((v) => !v)}>
              {showConfig ? "Hide Credentials" : "Configure Credentials"}
            </Button>
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {showConfig && (
          <div className="space-y-3 rounded-lg border border-dashed bg-muted/20 p-4">
            <p className="text-xs font-medium">
              Workspace Action1 API Credentials (stored per tenant — overrides Hub env vars)
            </p>
            <div className="grid gap-2 sm:grid-cols-2">
              <div className="space-y-1">
                <label className="text-xs text-muted-foreground">Action1 Region</label>
                <select
                  aria-label="Action1 Region"
                  className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                  value={region}
                  onChange={(e) => setRegion(e.target.value)}
                >
                  {regions.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1">
                <label className="text-xs text-muted-foreground">Default Organization ID (optional)</label>
                <Input
                  placeholder="Auto-detects first org if blank"
                  value={orgId}
                  onChange={(e) => setOrgId(e.target.value)}
                />
              </div>
              <div className="space-y-1">
                <label className="text-xs text-muted-foreground">OAuth Client ID</label>
                <Input
                  placeholder="api-key-xxxxxxxx@action1.com"
                  value={clientId}
                  onChange={(e) => setClientId(e.target.value)}
                />
              </div>
              <div className="space-y-1">
                <label className="text-xs text-muted-foreground">
                  OAuth Client Secret {status?.has_client_secret ? "(saved — leave blank to keep)" : ""}
                </label>
                <Input
                  type="password"
                  placeholder={status?.has_client_secret ? "••••••••••••••••" : "Enter Action1 Client Secret"}
                  value={clientSecret}
                  onChange={(e) => setClientSecret(e.target.value)}
                />
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                disabled={busy !== null || !clientId.trim()}
                onClick={() => void handleSaveConfig()}
              >
                {busy === "save" ? "Saving…" : "Save Action1 Credentials"}
              </Button>
              {status?.source === "dashboard" && (
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy !== null}
                  onClick={() => void handleClearConfig()}
                >
                  Clear Workspace Credentials
                </Button>
              )}
            </div>
          </div>
        )}

        {status?.configured && (
          <>
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="rounded-md border p-3">
                <p className="text-xs text-muted-foreground">Action1 Endpoints</p>
                <p className="text-xl font-semibold">{endpointCount ?? "—"}</p>
              </div>
              <div className="rounded-md border p-3">
                <p className="text-xs text-muted-foreground">Missing Updates</p>
                <p className="text-xl font-semibold">{updateCount ?? "—"}</p>
              </div>
              <div className="rounded-md border p-3">
                <p className="text-xs text-muted-foreground">Critical CVEs</p>
                <p className="text-xl font-semibold">{vulnCount ?? "—"}</p>
              </div>
            </div>

            <div className="space-y-3 border-t pt-4">
              <p className="text-sm font-medium">Push OS &amp; App Updates via Action1</p>
              <div className="grid gap-2 sm:grid-cols-2">
                <Input
                  value={deployName}
                  onChange={(e) => setDeployName(e.target.value)}
                  placeholder="Deployment name"
                />
                <Input
                  value={endpointIds}
                  onChange={(e) => setEndpointIds(e.target.value)}
                  placeholder="Endpoint IDs (comma-separated, blank = ALL)"
                />
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <label className="inline-flex items-center gap-2 text-xs text-muted-foreground">
                  <input
                    type="checkbox"
                    checked={autoReboot}
                    onChange={(e) => setAutoReboot(e.target.checked)}
                  />
                  Allow automatic reboot after updates install
                </label>
                <Button size="sm" disabled={busy !== null} onClick={() => void handlePushUpdates()}>
                  {busy === "deploy" ? "Pushing Updates…" : "Push Updates Now"}
                </Button>
              </div>
            </div>
          </>
        )}

        {notice && (
          <div
            className={`rounded-md border px-3 py-2 text-xs ${
              notice.tone === "ok"
                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
                : "border-destructive/40 bg-destructive/10 text-destructive"
            }`}
          >
            {notice.text}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
