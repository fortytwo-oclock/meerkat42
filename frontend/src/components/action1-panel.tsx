"use client";

import { useCallback, useEffect, useState } from "react";
import { Check, Copy, ExternalLink, Rocket, Terminal } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { api, type Group } from "@/lib/api";

type Action1Status = Awaited<ReturnType<typeof api.action1Status>>;
type DeployPlatform = "Windows" | "Linux" | "macOS";

export function Action1Panel() {
  const [status, setStatus] = useState<Action1Status | null>(null);
  const [endpointCount, setEndpointCount] = useState<number | null>(null);
  const [updateCount, setUpdateCount] = useState<number | null>(null);
  const [vulnCount, setVulnCount] = useState<number | null>(null);
  const [groups, setGroups] = useState<Group[]>([]);
  const [canBundleMesh, setCanBundleMesh] = useState(false);

  // Per-tenant credentials form (overrides Hub env vars when saved)
  const [showConfig, setShowConfig] = useState(false);
  const [region, setRegion] = useState("NorthAmerica");
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [orgId, setOrgId] = useState("");

  // Patch deployment push form
  const [endpointIds, setEndpointIds] = useState("");
  const [deployName, setDeployName] = useState("OpenMeerkat On-Demand Update Push");
  const [autoReboot, setAutoReboot] = useState(false);

  // OpenMeerkat client deployment via Action1
  const [agentPlatform, setAgentPlatform] = useState<DeployPlatform>("Windows");
  const [agentGroupSlug, setAgentGroupSlug] = useState("default");
  const [agentDeviceClass, setAgentDeviceClass] = useState<"workstation" | "server">("workstation");
  const [agentEndpointIds, setAgentEndpointIds] = useState("");
  const [agentDeployName, setAgentDeployName] = useState("Deploy OpenMeerkat Edge Agent");
  const [includeMeshAgent, setIncludeMeshAgent] = useState(false);
  const [generatedScript, setGeneratedScript] = useState<{
    platform: string;
    language: string;
    group_slug: string;
    includes_meshagent: boolean;
    script: string;
  } | null>(null);
  const [copiedScript, setCopiedScript] = useState(false);

  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const [sRes, gRes, raRes] = await Promise.allSettled([
        api.action1Status(),
        api.groups(),
        api.remoteAccessStatus(),
      ]);
      if (gRes.status === "fulfilled") {
        setGroups(gRes.value.groups);
        if (gRes.value.groups.length > 0) {
          setAgentGroupSlug((prev) =>
            gRes.value.groups.some((g) => g.slug === prev) ? prev : gRes.value.groups[0].slug,
          );
        }
      }
      if (raRes.status === "fulfilled") {
        setCanBundleMesh(Boolean(raRes.value.entitled && raRes.value.configured));
      }
      if (sRes.status !== "fulfilled") {
        return;
      }
      const s = sRes.value;
      setStatus(s);
      setRegion(s.region || "NorthAmerica");
      setClientId(s.client_id || "");
      setOrgId(s.default_org_id || "");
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
        text: "Action1 integration enabled and API credentials saved for your workspace.",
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
      setShowConfig(false);
      setNotice({
        tone: "ok",
        text: "Action1 integration turned off for this workspace.",
      });
      await load();
    } catch (e: unknown) {
      setNotice({
        tone: "err",
        text: e instanceof Error ? e.message : "Failed to disable Action1 integration.",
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

  const handleGenerateAgentScript = async () => {
    setBusy("script");
    setNotice(null);
    try {
      const res = await api.action1GenerateMeerkatScript({
        group_slug: agentGroupSlug || "default",
        platform: agentPlatform,
        device_class: agentDeviceClass,
        token_expires_days: 30,
        include_meshagent: canBundleMesh && includeMeshAgent,
      });
      setGeneratedScript({
        platform: res.platform,
        language: res.language,
        group_slug: res.group_slug,
        includes_meshagent: res.includes_meshagent,
        script: res.script,
      });
      setNotice({
        tone: "ok",
        text: `Minted a fresh 30-day enrollment token and generated a ${res.platform} (${res.language}) Action1 deployment script for group "${res.group_slug}".`,
      });
    } catch (e: unknown) {
      setNotice({
        tone: "err",
        text: e instanceof Error ? e.message : "Failed to generate OpenMeerkat deployment script.",
      });
    } finally {
      setBusy(null);
    }
  };

  const handlePushMeerkatAgent = async () => {
    setBusy("push-agent");
    setNotice(null);
    try {
      const ids = agentEndpointIds
        .split(",")
        .map((x) => x.trim())
        .filter(Boolean);
      const res = await api.action1DeployMeerkatAgent({
        name: agentDeployName.trim() || "Deploy OpenMeerkat Edge Agent",
        group_slug: agentGroupSlug || "default",
        platform: agentPlatform,
        device_class: agentDeviceClass,
        endpoint_ids: ids,
        token_expires_days: 30,
        include_meshagent: canBundleMesh && includeMeshAgent,
      });
      setGeneratedScript({
        platform: res.platform,
        language: res.language,
        group_slug: res.group_slug,
        includes_meshagent: res.includes_meshagent,
        script: res.script,
      });
      const depId = String((res.deployment?.id as string | undefined) || "queued");
      setNotice({
        tone: "ok",
        text: `OpenMeerkat Edge Agent${
          res.includes_meshagent ? " + MeshAgent" : ""
        } push queued via Action1 (deployment: ${depId}) for ${
          ids.length ? `${ids.length} endpoint(s)` : "ALL managed endpoints"
        }.`,
      });
    } catch (e: unknown) {
      setNotice({
        tone: "err",
        text: e instanceof Error ? e.message : "Failed to push OpenMeerkat Edge Agent via Action1.",
      });
    } finally {
      setBusy(null);
    }
  };

  const handleCopyScript = async () => {
    if (!generatedScript) return;
    try {
      await navigator.clipboard.writeText(generatedScript.script);
      setCopiedScript(true);
      setTimeout(() => setCopiedScript(false), 2000);
    } catch {
      /* ignore clipboard error */
    }
  };

  const regions = status?.supported_regions ?? ["NorthAmerica", "NA-2", "Europe", "UK", "Australia"];
  const freeEndpoints = status?.free_endpoints_included ?? 200;
  const signupUrl = status?.signup_url || "https://www.action1.com/free-edition/";

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <CardTitle>Action1 Patch Management &amp; Agent Rollout</CardTitle>
              <Badge variant="outline">Optional Integration</Badge>
            </div>
            <p className="mt-1 text-xs text-muted-foreground">
              Turn Action1 on only if you want automated OS &amp; third-party patching alongside OpenMeerkat — or use it
              to mass-deploy the OpenMeerkat Edge Agent across your managed endpoints.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {status?.source && status.source !== "none" && (
              <Badge variant="outline">
                Source: {status.source === "env" ? "Server Env" : "Dashboard"}
              </Badge>
            )}
            {status?.configured && <Badge variant="outline">{status.region}</Badge>}
            <Badge variant={status?.configured ? "default" : "secondary"}>
              {status?.configured ? "Enabled" : "Off"}
            </Badge>
            <Button size="sm" variant="outline" onClick={() => setShowConfig((v) => !v)}>
              {showConfig
                ? "Hide Setup"
                : status?.configured
                  ? "Configure"
                  : "Turn On Action1"}
            </Button>
            {status?.source === "dashboard" && (
              <Button
                size="sm"
                variant="outline"
                disabled={busy !== null}
                onClick={() => void handleClearConfig()}
              >
                {busy === "clear" ? "Disabling…" : "Turn Off"}
              </Button>
            )}
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-sky-500/30 bg-sky-500/5 px-3.5 py-2.5 text-xs">
          <div className="space-y-0.5">
            <p className="font-medium text-foreground">
              First {freeEndpoints} endpoints are free for everyone on Action1
            </p>
            <p className="text-muted-foreground">
              Action1&apos;s own free edition includes full patch management for up to {freeEndpoints} endpoints at no
              cost — no OpenMeerkat add-on fee required. Connect your own Action1 API key anytime, or leave it off if
              you don&apos;t need Action1.
            </p>
          </div>
          <a
            href={signupUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-input bg-background px-2.5 py-1.5 text-xs font-medium hover:bg-muted"
          >
            Action1 Free Edition ({freeEndpoints} Free)
            <ExternalLink className="h-3 w-3" />
          </a>
        </div>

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
                {busy === "save" ? "Saving…" : "Save & Enable Action1"}
              </Button>
              {status?.source === "dashboard" && (
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy !== null}
                  onClick={() => void handleClearConfig()}
                >
                  Disconnect Workspace Credentials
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

        <div className="space-y-3 border-t pt-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="inline-flex items-center gap-1.5 text-sm font-medium">
                <Rocket className="h-4 w-4" />
                Deploy OpenMeerkat Client via Action1
              </p>
              <p className="text-xs text-muted-foreground">
                Automatically mints a workspace-scoped enrollment token and installs{" "}
                <code>meerkat-agent</code> as a background service across your Action1 endpoints (or
                generates a ready-to-paste Action1 Script Library package).
              </p>
            </div>
          </div>

          <div className="grid gap-2 sm:grid-cols-3">
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground">Target OS</label>
              <select
                aria-label="Target OS"
                className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                value={agentPlatform}
                onChange={(e) => setAgentPlatform(e.target.value as DeployPlatform)}
              >
                <option value="Windows">Windows (PowerShell Service)</option>
                <option value="Linux">Linux (Bash / systemd)</option>
                <option value="macOS">macOS (Bash / LaunchDaemon)</option>
              </select>
            </div>
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground">OpenMeerkat Group</label>
              <select
                aria-label="OpenMeerkat Group"
                className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                value={agentGroupSlug}
                onChange={(e) => setAgentGroupSlug(e.target.value)}
              >
                {groups.length === 0 ? (
                  <option value="default">default</option>
                ) : (
                  groups.map((g) => (
                    <option key={g.slug} value={g.slug}>
                      {g.name} ({g.slug})
                    </option>
                  ))
                )}
              </select>
            </div>
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground">Device Class</label>
              <select
                aria-label="Device Class"
                className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                value={agentDeviceClass}
                onChange={(e) => setAgentDeviceClass(e.target.value as "workstation" | "server")}
              >
                <option value="workstation">Workstation / Laptop</option>
                <option value="server">Server</option>
              </select>
            </div>
          </div>

          {status?.configured && (
            <div className="grid gap-2 sm:grid-cols-2">
              <Input
                value={agentDeployName}
                onChange={(e) => setAgentDeployName(e.target.value)}
                placeholder="Action1 deployment name"
              />
              <Input
                value={agentEndpointIds}
                onChange={(e) => setAgentEndpointIds(e.target.value)}
                placeholder="Action1 Endpoint IDs (comma-separated, blank = ALL)"
              />
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3">
            {canBundleMesh ? (
              <label className="inline-flex items-center gap-2 text-xs text-muted-foreground">
                <input
                  type="checkbox"
                  checked={includeMeshAgent}
                  onChange={(e) => setIncludeMeshAgent(e.target.checked)}
                />
                Also install tenant-isolated MeshCentral Remote Access agent
              </label>
            ) : (
              <span className="text-xs text-muted-foreground">
                Enroll endpoints straight into your OpenMeerkat tenant with zero manual setup.
              </span>
            )}

            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={busy !== null}
                onClick={() => void handleGenerateAgentScript()}
              >
                <Terminal className="mr-1.5 h-3.5 w-3.5" />
                {busy === "script" ? "Generating…" : "Generate Action1 Script"}
              </Button>
              {status?.configured && (
                <Button
                  size="sm"
                  disabled={busy !== null}
                  onClick={() => void handlePushMeerkatAgent()}
                >
                  <Rocket className="mr-1.5 h-3.5 w-3.5" />
                  {busy === "push-agent" ? "Pushing Agent…" : "Push OpenMeerkat Agent Now"}
                </Button>
              )}
            </div>
          </div>

          {generatedScript && (
            <div className="space-y-2 rounded-lg border bg-muted/30 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <Badge variant="outline">{generatedScript.platform}</Badge>
                  <Badge variant="outline">{generatedScript.language}</Badge>
                  <Badge variant="outline">Group: {generatedScript.group_slug}</Badge>
                  {generatedScript.includes_meshagent && (
                    <Badge variant="default">+ MeshAgent</Badge>
                  )}
                </div>
                <Button size="sm" variant="outline" onClick={() => void handleCopyScript()}>
                  {copiedScript ? (
                    <Check className="mr-1 h-3.5 w-3.5" />
                  ) : (
                    <Copy className="mr-1 h-3.5 w-3.5" />
                  )}
                  {copiedScript ? "Copied" : "Copy Script"}
                </Button>
              </div>
              <p className="text-[11px] text-muted-foreground">
                Paste into <strong>Action1 → Script Library → New Script</strong> (choose{" "}
                <strong>{generatedScript.language}</strong>) and run on any endpoint or group.
              </p>
              <pre className="max-h-64 overflow-auto rounded-md border bg-background p-2.5 text-[11px] leading-relaxed">
                {generatedScript.script}
              </pre>
            </div>
          )}
        </div>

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
