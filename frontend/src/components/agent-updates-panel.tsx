"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowUpCircle, CheckCircle2, ExternalLink, RefreshCw, ShieldCheck } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { api } from "@/lib/api";

type LatestData = Awaited<ReturnType<typeof api.agentUpdatesLatest>>;

export function AgentUpdatesPanel() {
  const [data, setData] = useState<LatestData | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  const load = useCallback(async (forceRefresh = false) => {
    if (forceRefresh) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }
    try {
      const res = await api.agentUpdatesLatest(forceRefresh);
      setData(res);
    } catch (e: unknown) {
      setNotice({
        tone: "err",
        text: e instanceof Error ? e.message : "Unable to check latest OpenMeerkat agent release.",
      });
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void load(false);
  }, [load]);

  async function handlePushAll(onlyOutdated: boolean) {
    setBusyId(onlyOutdated ? "all-outdated" : "all-online");
    setNotice(null);
    try {
      const res = await api.agentUpdatesPush({
        only_outdated: onlyOutdated,
        include_offline: false,
        restart: true,
      });
      setNotice({
        tone: "ok",
        text:
          res.queued_count > 0
            ? `Queued SHA-256 verified update to ${res.target_version} on ${res.queued_count} online device(s) (${res.skipped_count} skipped). Agents verify the checksum, replace their binary atomically, and restart automatically.`
            : `No eligible online devices needed updating to ${res.target_version} (${res.skipped_count} skipped).`,
      });
      await load(false);
    } catch (e: unknown) {
      setNotice({
        tone: "err",
        text: e instanceof Error ? e.message : "Failed to push fleet agent updates.",
      });
    } finally {
      setBusyId(null);
    }
  }

  async function handlePushNode(nodeId: string, hostname: string) {
    setBusyId(nodeId);
    setNotice(null);
    try {
      const res = await api.agentUpdateNode(nodeId, { restart: true });
      setNotice({
        tone: "ok",
        text: `Update to ${res.target_version} (${res.filename}) queued for ${hostname}. Command ID: ${res.command_id}.`,
      });
    } catch (e: unknown) {
      setNotice({
        tone: "err",
        text: e instanceof Error ? e.message : `Failed to queue update for ${hostname}.`,
      });
    } finally {
      setBusyId(null);
    }
  }

  const eligibleNodes = (data?.nodes ?? []).filter((n) => n.eligible);

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <CardTitle className="flex items-center gap-2">
                <ArrowUpCircle className="h-4 w-4 text-primary" />
                Fleet Agent Over-the-Air (OTA) Updates
              </CardTitle>
              {data?.latest_version && <Badge variant="outline">{data.latest_version}</Badge>}
              {data?.has_checksums && (
                <Badge variant="secondary" className="gap-1 text-[11px]">
                  <ShieldCheck className="h-3 w-3 text-emerald-500" />
                  SHA-256 Verified
                </Badge>
              )}
            </div>
            <p className="mt-1 text-xs text-muted-foreground">
              Push signed, SHA-256 verified <code>meerkat-agent</code> updates directly to your connected Linux,
              Windows, and macOS devices over their live WebSocket tunnel with automatic restart.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {data?.release_url && (
              <a
                href={data.release_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-8 items-center gap-1 rounded-md border border-input bg-background px-2.5 text-xs font-medium hover:bg-muted"
              >
                Release Notes
                <ExternalLink className="h-3 w-3" />
              </a>
            )}
            <Button
              size="sm"
              variant="outline"
              disabled={refreshing || loading}
              onClick={() => void load(true)}
            >
              <RefreshCw className={`mr-1.5 h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
              Check Releases
            </Button>
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {loading && !data ? (
          <p className="text-xs text-muted-foreground">Checking latest release manifest…</p>
        ) : data ? (
          <>
            <div className="grid gap-3 sm:grid-cols-4">
              <div className="rounded-md border p-3">
                <p className="text-xs text-muted-foreground">Latest Release</p>
                <p className="text-lg font-semibold">{data.latest_version}</p>
              </div>
              <div className="rounded-md border p-3">
                <p className="text-xs text-muted-foreground">Online Updatable</p>
                <p className="text-lg font-semibold">{data.fleet.online_updatable}</p>
              </div>
              <div className="rounded-md border p-3">
                <p className="text-xs text-muted-foreground">Outdated Agents</p>
                <p className="text-lg font-semibold">{data.fleet.outdated_count}</p>
              </div>
              <div className="rounded-md border p-3">
                <p className="text-xs text-muted-foreground">Up to Date</p>
                <p className="text-lg font-semibold text-emerald-600 dark:text-emerald-400">
                  {data.fleet.up_to_date_count}
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t pt-3">
              <p className="text-xs text-muted-foreground">
                Verified binaries available for{" "}
                <strong>{data.available_targets.length}</strong> OS/arch target(s). Mobile apps update through App Store
                &amp; Google Play.
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  disabled={busyId !== null || !data.has_checksums || data.fleet.outdated_count === 0}
                  onClick={() => void handlePushAll(true)}
                >
                  <ArrowUpCircle className="mr-1.5 h-3.5 w-3.5" />
                  {busyId === "all-outdated"
                    ? "Pushing Updates…"
                    : `Update All Outdated (${data.fleet.outdated_count})`}
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busyId !== null || !data.has_checksums || data.fleet.online_updatable === 0}
                  onClick={() => void handlePushAll(false)}
                >
                  {busyId === "all-online" ? "Pushing…" : "Force Re-Push All Online"}
                </Button>
              </div>
            </div>

            {eligibleNodes.length > 0 && (
              <div className="overflow-x-auto rounded-md border">
                <table className="w-full text-left text-xs">
                  <thead className="border-b bg-muted/40 text-muted-foreground">
                    <tr>
                      <th className="px-3 py-2 font-medium">Device</th>
                      <th className="px-3 py-2 font-medium">OS / Arch</th>
                      <th className="px-3 py-2 font-medium">Status</th>
                      <th className="px-3 py-2 font-medium">Installed</th>
                      <th className="px-3 py-2 font-medium text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {eligibleNodes.map((n) => (
                      <tr key={n.node_id}>
                        <td className="px-3 py-2 font-medium">
                          <Link href={`/nodes/${encodeURIComponent(n.node_id)}`} className="hover:underline">
                            {n.hostname}
                          </Link>
                        </td>
                        <td className="px-3 py-2 text-muted-foreground">
                          {n.platform ?? "?"}/{n.arch ?? "?"}
                        </td>
                        <td className="px-3 py-2">
                          <Badge variant={n.online ? "default" : "secondary"}>
                            {n.online ? "Online" : n.status}
                          </Badge>
                        </td>
                        <td className="px-3 py-2 font-mono">
                          <span className="inline-flex items-center gap-1">
                            {n.current_version ?? "unknown"}
                            {!n.outdated && (
                              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                            )}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-right">
                          <Button
                            size="sm"
                            variant={n.outdated ? "default" : "outline"}
                            disabled={busyId !== null || !n.artifact_available}
                            onClick={() => void handlePushNode(n.node_id, n.hostname)}
                          >
                            {busyId === n.node_id
                              ? "Pushing…"
                              : n.outdated
                                ? `Update → ${data.latest_version}`
                                : "Re-Push"}
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        ) : null}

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
