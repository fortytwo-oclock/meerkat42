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
  const [endpointIds, setEndpointIds] = useState("");
  const [deployName, setDeployName] = useState("OpenMeerkat On-Demand Update Push");
  const [autoReboot, setAutoReboot] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const s = await api.action1Status();
      setStatus(s);
      if (s.configured) {
        const [ep, up, vu] = await Promise.allSettled([
          api.action1Endpoints(),
          api.action1Updates(),
          api.action1Vulnerabilities("Critical"),
        ]);
        if (ep.status === "fulfilled") setEndpointCount(ep.value.total);
        if (up.status === "fulfilled") setUpdateCount(up.value.total);
        if (vu.status === "fulfilled") setVulnCount(vu.value.total);
      }
    } catch {
      // Unauthenticated or unavailable
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handlePushUpdates = async () => {
    setBusy(true);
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
      setBusy(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>Action1 Patch Management &amp; Update Push</CardTitle>
          <div className="flex items-center gap-2">
            {status && <Badge variant="outline">{status.region}</Badge>}
            <Badge variant={status?.configured ? "default" : "secondary"}>
              {status?.configured ? "Connected" : "Not Configured"}
            </Badge>
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <p className="text-sm text-muted-foreground">
          Connect your Action1 OAuth 2.0 API credentials to inspect missing OS/third-party updates,
          track Critical CVEs, and push updates on demand from the dashboard or via AI MCP tools (
          <code>action1_list_updates</code>, <code>action1_deploy_updates</code>).
        </p>

        {!status?.configured ? (
          <div className="rounded-md border bg-muted/40 p-3 font-mono text-xs text-muted-foreground">
            Set <code>ACTION1_REGION</code> (NorthAmerica / NA-2 / Europe / UK / Australia),{" "}
            <code>ACTION1_CLIENT_ID</code>, <code>ACTION1_CLIENT_SECRET</code>, and optional{" "}
            <code>ACTION1_ORG_ID</code> in your Hub environment to enable Action1 patching.
          </div>
        ) : (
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
                <Button size="sm" disabled={busy} onClick={handlePushUpdates}>
                  {busy ? "Pushing Updates…" : "Push Updates Now"}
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
