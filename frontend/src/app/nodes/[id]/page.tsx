"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  Area,
  AreaChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Activity,
  ArrowUpCircle,
  Battery,
  Cpu,
  MapPin,
  Pencil,
  Radio,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { StatusBadge } from "@/components/status-badge";
import { DeviceEditModal } from "@/components/device-edit-modal";
import { RemoteAccessPanel } from "@/components/remote-access-panel";
import { useLiveStream } from "@/hooks/useLiveStream";
import {
  api,
  type BackupMeta,
  type Group,
  type MetricSeries,
  type PrincipalInfo,
  type RemoteCommand,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

const FleetGeoMap = dynamic(
  () => import("@/components/fleet-geo-map").then((m) => m.FleetGeoMap),
  { ssr: false },
);

const DIAGNOSTICS = [
  ["uptime", "Uptime"],
  ["disk_usage", "Disk usage"],
  ["memory", "Memory"],
  ["network", "Network"],
  ["failed_services", "Failed services"],
  ["recent_errors", "Recent errors"],
] as const;

export default function NodeDetailPage() {
  const params = useParams<{ id: string }>();
  const id = decodeURIComponent(params.id);
  const [node, setNode] = useState<any>(null);
  const [cpu, setCpu] = useState<MetricSeries | null>(null);
  const [ram, setRam] = useState<MetricSeries | null>(null);
  const [metricsError, setMetricsError] = useState<string | null>(null);
  const [metricCatalog, setMetricCatalog] = useState<string[]>([]);
  const [selectedMetric, setSelectedMetric] = useState<string | null>(null);
  const [customSeries, setCustomSeries] = useState<MetricSeries | null>(null);
  const [liveTail, setLiveTail] = useState(false);
  const [liveTailMsg, setLiveTailMsg] = useState<string | null>(null);
  const [chartWidth, setChartWidth] = useState(0);
  const chartContainer = useRef<HTMLDivElement>(null);
  const [range, setRange] = useState(6);
  const [backups, setBackups] = useState<BackupMeta[] | null>(null);
  const [vaultMsg, setVaultMsg] = useState<string | null>(null);
  const [commands, setCommands] = useState<RemoteCommand[] | null>(null);
  const [principal, setPrincipal] = useState<PrincipalInfo | null>(null);
  const [commandMsg, setCommandMsg] = useState<{ text: string; error: boolean } | null>(null);
  const [approvingCommandId, setApprovingCommandId] = useState<string | null>(null);
  const [pendingContainerAction, setPendingContainerAction] = useState<{
    container: string;
    action: "update" | "restart" | "stop";
  } | null>(null);
  const [containerActionBusy, setContainerActionBusy] = useState<string | null>(null);
  const [emergencyEnabled, setEmergencyEnabled] = useState(false);
  const [totp, setTotp] = useState("");
  const [emergencyGrant, setEmergencyGrant] = useState<string | null>(null);
  const [groups, setGroups] = useState<Group[]>([]);
  const [editOpen, setEditOpen] = useState(false);
  const [agentUpdateBusy, setAgentUpdateBusy] = useState(false);
  const [agentUpdateMsg, setAgentUpdateMsg] = useState<{ text: string; error: boolean } | null>(null);

  const loadBackups = async () => {
    try {
      setBackups((await api.backups(id)).backups);
    } catch (e: any) {
      // 402 = not licensed, 401 = needs token — hide the section quietly
      setBackups(null);
    }
  };
  const reloadNodeAndGroups = async () => {
    try {
      const [n, g] = await Promise.all([api.node(id), api.groups()]);
      setNode(n);
      setGroups(g.groups);
    } catch {
      // Ignore transient refresh errors
    }
  };
  useEffect(() => {
    api.currentPrincipal().then(setPrincipal).catch(() => setPrincipal(null));
    api.groups().then((res) => setGroups(res.groups)).catch(() => setGroups([]));
  }, [id]);
  useEffect(() => {
    loadBackups();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);
  useEffect(() => {
    api.emergencyStatus()
      .then((status) => setEmergencyEnabled(status.enabled))
      .catch(() => setEmergencyEnabled(false));
  }, [id]);

  const loadCommands = async () => {
    try {
      setCommands((await api.commands(id)).commands);
    } catch {
      setCommands(null);
    }
  };
  useEffect(() => {
    loadCommands();
    const timer = setInterval(loadCommands, 5000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useEffect(() => {
    const load = async () => {
      try {
        const [n, c, r, cat] = await Promise.all([
          api.node(id),
          api.nodeMetrics(id, "cpu_usage_pct", range),
          api.nodeMetrics(id, "ram_usage_pct", range),
          api.nodeMetricsCatalog(id).catch(() => ({ node_id: id, metrics: [], total: 0 })),
        ]);
        setNode(n);
        setCpu(c);
        setRam(r);
        const extra = cat.metrics.filter(
          (m) => m !== "cpu_usage_pct" && m !== "ram_usage_pct",
        );
        setMetricCatalog(extra);
        setSelectedMetric((prev) => (prev && extra.includes(prev) ? prev : extra[0] ?? null));
        setMetricsError(null);
      } catch (error) {
        setMetricsError(error instanceof Error ? error.message : "Unable to load metrics");
      }
    };
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [id, range]);

  useEffect(() => {
    if (!selectedMetric) {
      setCustomSeries(null);
      return;
    }
    let cancelled = false;
    api
      .nodeMetrics(id, selectedMetric, range)
      .then((series) => {
        if (!cancelled) setCustomSeries(series);
      })
      .catch(() => {
        if (!cancelled) setCustomSeries(null);
      });
    return () => {
      cancelled = true;
    };
  }, [id, selectedMetric, range]);

  // Keep 1s live-tail boost alive while enabled; auto-reverts via agent TTL if tab closes.
  useEffect(() => {
    if (!liveTail) return;
    let active = true;
    const boost = async () => {
      try {
        await api.setNodeStreamRate(id, 1, 60);
        if (active) setLiveTailMsg("Streaming at 1s resolution");
      } catch (e: unknown) {
        if (active) {
          setLiveTail(false);
          setLiveTailMsg(
            e instanceof Error ? e.message : "Live tail requires an online agent and admin token",
          );
        }
      }
    };
    boost();
    const renew = setInterval(boost, 45000);
    return () => {
      active = false;
      clearInterval(renew);
    };
  }, [id, liveTail]);

  // Append incoming WebSocket telemetry samples straight into the live charts.
  useLiveStream((e) => {
    if (e.type !== "telemetry" || e.node_id !== id || !e.scalars || !e.ts) return;
    const ts = e.ts;
    const scalars = e.scalars;
    if (scalars.cpu_usage_pct !== undefined) {
      setCpu((prev) =>
        prev
          ? {
              ...prev,
              points: [...prev.points.slice(-179), { ts, value: scalars.cpu_usage_pct }],
            }
          : prev,
      );
    }
    if (scalars.ram_usage_pct !== undefined) {
      setRam((prev) =>
        prev
          ? {
              ...prev,
              points: [...prev.points.slice(-179), { ts, value: scalars.ram_usage_pct }],
            }
          : prev,
      );
    }
    if (selectedMetric && scalars[selectedMetric] !== undefined) {
      setCustomSeries((prev) =>
        prev
          ? {
              ...prev,
              points: [...prev.points.slice(-179), { ts, value: scalars[selectedMetric] }],
            }
          : prev,
      );
    }
  });

  useEffect(() => {
    const element = chartContainer.current;
    if (!element) return;

    const measure = () => setChartWidth(Math.floor(element.getBoundingClientRect().width));
    measure();
    window.addEventListener("resize", measure);
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(element);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [node?.node_id]);

  if (!node) return <div className="p-6 text-sm text-muted-foreground">Loading…</div>;

  const t = node.latest_telemetry ?? {};
  const runProxmoxAction = async (action: string, guest: any) => {
    setCommandMsg(null);
    try {
      const created = await api.createCommand(id, action, {
        node: guest.node,
        guest_type: guest.type,
        vmid: guest.vmid,
      });
      setCommandMsg({
        text: created.status === "AWAITING_APPROVAL"
          ? `${action.replace("proxmox_", "")} awaits a second owner's approval.`
          : `${action.replace("proxmox_", "")} queued for ${guest.name || guest.vmid}.`,
        error: false,
      });
      await loadCommands();
    } catch (e: any) {
      setCommandMsg({ text: e.message, error: true });
    }
  };
  const queueContainerAction = async (
    action: "docker_update_container" | "docker_restart_container" | "docker_stop_container",
    container: any,
  ) => {
    const busyKey = `${container.name}:${action}`;
    setCommandMsg(null);
    setContainerActionBusy(busyKey);
    try {
      const payload = { container: container.name };
      const created = await api.createCommand(id, action, payload);
      const verb = action === "docker_update_container"
        ? "Update"
        : action === "docker_restart_container"
          ? "Restart"
          : "Stop";
      setCommandMsg({
        text: created.status === "AWAITING_APPROVAL"
          ? `${verb} for ${container.name} awaits a second owner's approval.`
          : `${verb} queued for ${container.name}.`,
        error: false,
      });
      setPendingContainerAction(null);
      await loadCommands();
    } catch (error) {
      setCommandMsg({
        text: error instanceof Error ? error.message : "Container action failed",
        error: true,
      });
    } finally {
      setContainerActionBusy(null);
    }
  };
  const chartData = (cpu?.points ?? []).map((p, i) => ({
    ts: new Date(p.ts).toLocaleTimeString(),
    cpu: p.value,
    ram: ram?.points[i]?.value ?? null,
  }));
  const customChartData = (customSeries?.points ?? []).map((p) => ({
    ts: new Date(p.ts).toLocaleTimeString(),
    value: p.value,
  }));
  const hardware = node.hardware_info as Record<string, unknown> | null;
  const location = node.last_location as {
    lat: number;
    lon: number;
    accuracy_m?: number;
    zone?: string;
    source?: string;
    updated_at?: string;
  } | null;
  const battery = t.battery as { pct?: number; charging?: boolean; temperature_c?: number } | null;

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-4 sm:p-6">
      <Link href="/" className="text-sm text-muted-foreground hover:underline">
        ← Fleet
      </Link>

      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold">{node.hostname}</h1>
            <Badge variant="secondary">{node.device_class ?? "server"}</Badge>
            {node.platform && <Badge variant="secondary">{node.platform}</Badge>}
          </div>
          <p className="break-words text-sm text-muted-foreground">
            {node.client_group} · {node.os ?? "?"} {node.arch ?? "?"} · {node.kernel ?? "?"} · agent{" "}
            {node.agent_version ?? "?"}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {["linux", "windows", "darwin", "macos"].includes(
            String(node.platform ?? node.os ?? "").toLowerCase(),
          ) && (
            <Button
              size="sm"
              variant="outline"
              disabled={agentUpdateBusy}
              onClick={async () => {
                setAgentUpdateBusy(true);
                setAgentUpdateMsg(null);
                try {
                  const res = await api.agentUpdateNode(node.node_id, { restart: true });
                  setAgentUpdateMsg({
                    text: `Queued SHA-256 verified update to ${res.target_version} (${res.filename}). Agent will verify, swap binaries, and restart automatically.`,
                    error: false,
                  });
                  void loadCommands();
                } catch (e: unknown) {
                  setAgentUpdateMsg({
                    text: e instanceof Error ? e.message : "Failed to push agent update.",
                    error: true,
                  });
                } finally {
                  setAgentUpdateBusy(false);
                }
              }}
            >
              <ArrowUpCircle className="mr-1.5 h-3.5 w-3.5" />
              {agentUpdateBusy ? "Updating…" : "Update Agent"}
            </Button>
          )}
          <Button
            size="sm"
            variant="outline"
            onClick={() => setEditOpen(true)}
          >
            <Pencil className="mr-1.5 h-3.5 w-3.5" />
            Rename / Move
          </Button>
          <Link
            href="/map"
            className="inline-flex h-8 items-center gap-1.5 rounded-md border px-3 text-xs font-medium hover:bg-muted"
          >
            <MapPin className="h-3.5 w-3.5" />
            Geo Map
          </Link>
          <Button
            size="sm"
            variant={liveTail ? "default" : "outline"}
            onClick={() => {
              setLiveTailMsg(null);
              setLiveTail((v) => !v);
            }}
          >
            <Radio className={`mr-1.5 h-3.5 w-3.5 ${liveTail ? "animate-pulse" : ""}`} />
            {liveTail ? "1s Live Tail ON" : "1s Live Tail"}
          </Button>
          <StatusBadge status={node.status} />
        </div>
      </header>

      {agentUpdateMsg && (
        <div
          className={`rounded-md border px-3 py-2 text-xs ${
            agentUpdateMsg.error
              ? "border-destructive/40 bg-destructive/10 text-destructive"
              : "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
          }`}
        >
          {agentUpdateMsg.text}
        </div>
      )}

      {liveTailMsg && (
        <p className="text-xs text-muted-foreground">{liveTailMsg}</p>
      )}

      <RemoteAccessPanel
        nodeId={node.node_id}
        hostname={node.hostname}
        platform={node.platform}
        meshNodeId={
          typeof node.labels?.mesh_node_id === "string" ? node.labels.mesh_node_id : null
        }
        onUpdated={() => {
          void reloadNodeAndGroups();
          void loadCommands();
        }}
      />

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {hardware && (
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="flex items-center gap-1.5 text-sm">
                <Cpu className="h-4 w-4 text-muted-foreground" />
                Hardware
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-1 text-xs text-muted-foreground">
              {Boolean(hardware.vendor || hardware.model) && (
                <div className="font-medium text-foreground">
                  {[hardware.vendor, hardware.model].filter(Boolean).join(" ")}
                </div>
              )}
              {Boolean(hardware.cpu) && <div>CPU: {String(hardware.cpu)}</div>}
              {Boolean(hardware.cpu_cores) && <div>Cores: {String(hardware.cpu_cores)}</div>}
            </CardContent>
          </Card>
        )}

        {battery && battery.pct !== undefined && (
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="flex items-center gap-1.5 text-sm">
                <Battery className="h-4 w-4 text-muted-foreground" />
                Power &amp; Battery
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-1 text-xs text-muted-foreground">
              <div className="text-base font-semibold text-foreground">
                {battery.pct.toFixed(0)}% {battery.charging ? "(Charging)" : "(On battery)"}
              </div>
              {battery.temperature_c !== undefined && (
                <div>Battery temp: {battery.temperature_c.toFixed(1)} °C</div>
              )}
            </CardContent>
          </Card>
        )}

        <Card>
          <CardHeader className="flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="flex items-center gap-1.5 text-sm">
              <MapPin className="h-4 w-4 text-muted-foreground" />
              Device Location
            </CardTitle>
            <Button
              size="sm"
              variant="ghost"
              className="h-7 px-2 text-xs"
              onClick={() => setEditOpen(true)}
            >
              {location ? "Edit Pin" : "Pin Location"}
            </Button>
          </CardHeader>
          <CardContent className="space-y-1 text-xs text-muted-foreground">
            {location ? (
              <>
                {location.zone && <div className="font-medium text-foreground">{location.zone}</div>}
                <div>
                  {location.lat.toFixed(5)}, {location.lon.toFixed(5)}
                  {location.accuracy_m ? ` (±${Math.round(location.accuracy_m)}m)` : ""}
                </div>
                {location.source && <div>Source: {location.source}</div>}
                <div className="flex items-center gap-3 pt-1">
                  <Link href="/map" className="text-primary underline underline-offset-4">
                    Fleet Geo Map →
                  </Link>
                  <a
                    href={`https://www.openstreetmap.org/?mlat=${location.lat}&mlon=${location.lon}#map=15/${location.lat}/${location.lon}`}
                    target="_blank"
                    rel="noreferrer"
                    className="text-muted-foreground underline underline-offset-4 hover:text-foreground"
                  >
                    OpenStreetMap
                  </a>
                </div>
              </>
            ) : (
              <p>
                No GPS coordinates reported yet. Pin manually here, use browser GPS, or enable location tracking in the mobile app.
              </p>
            )}
          </CardContent>
        </Card>
      </div>

      {location && (
        <Card className="min-w-0 overflow-hidden">
          <CardHeader className="flex-row items-center justify-between space-y-0 pb-3">
            <CardTitle className="flex items-center gap-1.5 text-base">
              <MapPin className="h-4 w-4 text-primary" />
              Live Geo Position
            </CardTitle>
            <Link
              href="/map"
              className="text-xs text-primary underline underline-offset-4"
            >
              Open Full Fleet Map →
            </Link>
          </CardHeader>
          <CardContent>
            <FleetGeoMap
              nodes={[
                {
                  node_id: node.node_id,
                  hostname: node.hostname,
                  arch: node.arch ?? null,
                  platform: node.platform ?? null,
                  device_class: node.device_class,
                  client_group: node.client_group,
                  status: node.status,
                  last_seen: node.last_seen ?? null,
                  agent_version: node.agent_version ?? null,
                  cpu_usage_pct: t.host?.cpu_usage_pct ?? 0,
                  ram_usage_pct: t.host?.ram_usage_pct ?? 0,
                  load_1: t.host?.load_1 ?? 0,
                  last_location: location,
                  battery_pct: battery?.pct ?? null,
                  containers_running: 0,
                  containers_total: (t.containers ?? []).length,
                  crash_loop_count: 0,
                  container_updates_available: 0,
                  zfs_pools_count: (t.zfs_pools ?? []).length,
                  zfs_degraded_count: 0,
                },
              ]}
              heightClass="h-[260px]"
            />
          </CardContent>
        </Card>
      )}

      <Card className="min-w-0 overflow-hidden">
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle>CPU / RAM</CardTitle>
          <div className="flex gap-1">
            {[1, 6, 24, 168, 720].map((h) => (
              <button
                key={h}
                onClick={() => setRange(h)}
                className={`rounded border px-2 py-0.5 text-xs ${
                  range === h ? "bg-primary text-primary-foreground" : ""
                }`}
              >
                {h < 24 ? `${h}h` : `${h / 24}d`}
              </button>
            ))}
          </div>
        </CardHeader>
        <CardContent>
          <div ref={chartContainer} className="h-64 w-full overflow-hidden">
            {metricsError ? (
              <div className="flex h-full items-center justify-center text-sm text-destructive" role="alert">
                Graph unavailable: {metricsError}
              </div>
            ) : chartData.length === 0 ? (
              <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
                Waiting for metric samples…
              </div>
            ) : chartWidth > 0 ? (
              <AreaChart width={chartWidth} height={256} data={chartData}>
                <XAxis dataKey="ts" tick={{ fontSize: 10 }} minTickGap={40} />
                <YAxis tick={{ fontSize: 10 }} domain={[0, 100]} />
                <Tooltip />
                <Area dataKey="cpu" name="CPU" stroke="#6366f1" fill="#6366f133" isAnimationActive={false} />
                <Area dataKey="ram" name="RAM" stroke="#10b981" fill="#10b98133" isAnimationActive={false} />
              </AreaChart>
            ) : null}
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            resolution: {liveTail ? "1s live-tail" : (cpu?.resolution ?? "-")}
          </p>
        </CardContent>
      </Card>

      {metricCatalog.length > 0 && (
        <Card className="min-w-0 overflow-hidden">
          <CardHeader className="space-y-2">
            <CardTitle className="flex items-center gap-1.5 text-base">
              <Activity className="h-4 w-4 text-muted-foreground" />
              Metric Explorer ({metricCatalog.length} discovered)
            </CardTitle>
            <div className="flex flex-wrap gap-1.5">
              {metricCatalog.map((m) => (
                <button
                  key={m}
                  onClick={() => setSelectedMetric(m)}
                  className={`rounded-md border px-2 py-0.5 font-mono text-[11px] ${
                    selectedMetric === m
                      ? "bg-primary text-primary-foreground"
                      : "text-muted-foreground hover:bg-muted"
                  }`}
                >
                  {m}
                </button>
              ))}
            </div>
          </CardHeader>
          <CardContent>
            <div className="h-48 w-full overflow-hidden">
              {customChartData.length === 0 ? (
                <div className="flex h-full items-center justify-center text-xs text-muted-foreground">
                  No samples in this time window for {selectedMetric}.
                </div>
              ) : chartWidth > 0 ? (
                <AreaChart width={chartWidth} height={192} data={customChartData}>
                  <XAxis dataKey="ts" tick={{ fontSize: 10 }} minTickGap={40} />
                  <YAxis tick={{ fontSize: 10 }} />
                  <Tooltip />
                  <Area
                    dataKey="value"
                    name={selectedMetric ?? "value"}
                    stroke="#0ea5e9"
                    fill="#0ea5e933"
                    isAnimationActive={false}
                  />
                </AreaChart>
              ) : null}
            </div>
          </CardContent>
        </Card>
      )}

      <div className="grid min-w-0 gap-4 md:grid-cols-2">
        <Card className="min-w-0">
          <CardHeader>
            <CardTitle>Containers ({(t.containers ?? []).length})</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {(t.containers ?? []).map((c: any) => (
              <div key={c.id ?? c.name} className="min-w-0 rounded-md border p-2 text-sm">
                <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
                  <span className="min-w-0 break-all font-medium">{c.name}</span>
                  <div className="flex flex-wrap items-center gap-1">
                    {c.update_available && <Badge variant="warning">update available</Badge>}
                    <Badge variant={c.is_crash_loop ? "destructive" : "secondary"}>
                      {c.state}
                    </Badge>
                  </div>
                </div>
                <div className="break-all text-xs text-muted-foreground">
                  {c.image} · {c.status} · restarts {c.restart_count ?? 0}
                </div>
                {c.update_check_status && c.update_check_status !== "DISABLED" && (
                  <div className="mt-1 text-xs text-muted-foreground">
                    image check: {String(c.update_check_status).toLowerCase().replaceAll("_", " ")}
                    {c.update_checked_at
                      ? ` · ${new Date(c.update_checked_at).toLocaleString()}`
                      : ""}
                  </div>
                )}
                {commands !== null && !String(c.name).includes("meerkat42-agent") && (
                  <div className="mt-3 space-y-2">
                    <div className="flex flex-wrap gap-2" role="group" aria-label={`Actions for ${c.name}`}>
                      {c.state === "running" && !String(c.image).startsWith("sha256:") && (
                        <Button
                          className="min-h-11"
                          size="sm"
                          variant="outline"
                          disabled={containerActionBusy !== null}
                          onClick={() => setPendingContainerAction({ container: c.name, action: "update" })}
                        >
                          Update
                        </Button>
                      )}
                      <Button
                        className="min-h-11"
                        size="sm"
                        variant="outline"
                        disabled={containerActionBusy !== null}
                        onClick={() => setPendingContainerAction({ container: c.name, action: "restart" })}
                      >
                        Restart
                      </Button>
                      {c.state === "running" && (
                        <Button
                          className="min-h-11"
                          size="sm"
                          variant="destructive"
                          disabled={containerActionBusy !== null}
                          onClick={() => setPendingContainerAction({ container: c.name, action: "stop" })}
                        >
                          Stop
                        </Button>
                      )}
                    </div>
                    {pendingContainerAction?.container === c.name && (
                      <div className="rounded-md border border-destructive/40 bg-destructive/5 p-3" role="alert">
                        <p className="text-xs">
                          {pendingContainerAction?.action === "stop"
                            ? `Stop ${c.name}? Its service will remain unavailable until it is started again.`
                            : pendingContainerAction?.action === "update"
                              ? `Update ${c.name}? Meerkat42 will pull its image, recreate the container, and roll back automatically if startup fails.`
                              : `Restart ${c.name}? Its service may be briefly unavailable.`}
                        </p>
                        <div className="mt-2 flex flex-wrap gap-2">
                          <Button
                            className="min-h-11"
                            size="sm"
                            variant="destructive"
                            disabled={containerActionBusy !== null}
                            onClick={() => {
                              const action = pendingContainerAction?.action;
                              if (!action) return;
                              queueContainerAction(
                                action === "stop"
                                  ? "docker_stop_container"
                                  : action === "update"
                                    ? "docker_update_container"
                                    : "docker_restart_container",
                                c,
                              );
                            }}
                          >
                            {containerActionBusy
                              ? "Queuing…"
                              : `Confirm ${pendingContainerAction?.action ?? "action"}`}
                          </Button>
                          <Button
                            className="min-h-11"
                            size="sm"
                            variant="outline"
                            disabled={containerActionBusy !== null}
                            onClick={() => setPendingContainerAction(null)}
                          >
                            Cancel
                          </Button>
                        </div>
                      </div>
                    )}
                  </div>
                )}
                {commands !== null && String(c.name).includes("meerkat42-agent") && (
                  <p className="mt-2 text-xs text-muted-foreground">
                    Agent lifecycle controls are hidden to prevent remote lockout.
                  </p>
                )}
              </div>
            ))}
            {(t.containers ?? []).length === 0 && (
              <p className="text-sm text-muted-foreground">None reported.</p>
            )}
          </CardContent>
        </Card>

        <Card className="min-w-0">
          <CardHeader>
            <CardTitle>ZFS pools ({(t.zfs ?? []).length})</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {(t.zfs ?? []).map((p: any) => (
              <div key={p.pool_name} className="rounded-md border p-2 text-sm">
                <div className="flex items-center justify-between">
                  <span className="font-medium">{p.pool_name}</span>
                  <Badge variant={p.state === "ONLINE" ? "success" : "destructive"}>
                    {p.state}
                  </Badge>
                </div>
                <div className="text-xs text-muted-foreground">
                  {p.capacity_pct ?? "?"}% used · errors r{p.read_errors ?? 0}/w
                  {p.write_errors ?? 0}/c{p.cksum_errors ?? 0}
                </div>
              </div>
            ))}
            {(t.zfs ?? []).length === 0 && (
              <p className="text-sm text-muted-foreground">None reported.</p>
            )}
          </CardContent>
        </Card>

        {backups !== null && (
          <Card className="min-w-0 md:col-span-2">
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle>Infrastructure Vault</CardTitle>
              <Button
                size="sm"
                variant="outline"
                onClick={async () => {
                  setVaultMsg(null);
                  try {
                    await api.requestBackup(id);
                    setVaultMsg("Backup requested — the agent is encrypting now.");
                    setTimeout(loadBackups, 2000);
                  } catch (e: any) {
                    setVaultMsg(e.message);
                  }
                }}
              >
                Request backup
              </Button>
            </CardHeader>
            <CardContent className="space-y-2">
              {vaultMsg && <p className="text-xs text-muted-foreground">{vaultMsg}</p>}
              {backups.length === 0 && (
                <p className="text-sm text-muted-foreground">
                  No backups yet. Encrypted compose / .env snapshots stored on the hub.
                </p>
              )}
              {backups.map((b) => (
                <div key={b.id} className="flex min-w-0 flex-col gap-2 rounded-md border p-2 text-sm sm:flex-row sm:items-center sm:justify-between">
                  <span className="min-w-0 break-words">
                    {new Date(b.requested_at).toLocaleString()} · {b.requested_by}
                  </span>
                  <span className="flex min-w-0 flex-wrap items-center gap-2 break-all text-xs text-muted-foreground">
                    {b.status === "COMPLETE"
                      ? `${b.file_count} file(s), ${b.total_bytes} B · key ${b.key_fingerprint}`
                      : b.status === "ERROR"
                        ? b.error
                        : "pending…"}
                    <Badge
                      variant={
                        b.status === "COMPLETE"
                          ? "success"
                          : b.status === "ERROR"
                            ? "destructive"
                            : "secondary"
                      }
                    >
                      {b.status}
                    </Badge>
                  </span>
                </div>
              ))}
              <p className="text-xs text-muted-foreground">
                Ciphertext only — decrypt locally with{" "}
                <code>scripts/vault_decrypt.py</code>.
              </p>
            </CardContent>
          </Card>
        )}

        {commands !== null && (
          <Card className="min-w-0 md:col-span-2">
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle>Remote actions</CardTitle>
              <Button
                size="sm"
                variant="outline"
                onClick={async () => {
                  setCommandMsg(null);
                  try {
                    await api.createCommand(id, "ping");
                    setCommandMsg({ text: "Ping queued in the audited command ledger.", error: false });
                    await loadCommands();
                  } catch (e: any) {
                    setCommandMsg({ text: e.message, error: true });
                  }
                }}
              >
                Ping agent
              </Button>
            </CardHeader>
            <CardContent className="space-y-2">
              {commandMsg && (
                <p
                  className={`rounded-md border px-3 py-2 text-sm ${
                    commandMsg.error
                      ? "border-destructive/40 bg-destructive/10 text-destructive"
                      : "border-border bg-muted text-foreground"
                  }`}
                  role={commandMsg.error ? "alert" : "status"}
                >
                  {commandMsg.text}
                </p>
              )}
              {commands.length === 0 && (
                <p className="text-sm text-muted-foreground">No remote actions recorded.</p>
              )}
              {commands.map((command) => (
                <div key={command.id} className="flex min-w-0 flex-col gap-2 rounded-md border p-2 text-sm sm:flex-row sm:items-center sm:justify-between">
                  <span className="min-w-0 break-words">
                    {command.action} · {new Date(command.created_at).toLocaleString()} · {command.requested_by}
                  </span>
                  <span className="flex min-w-0 flex-wrap items-center gap-2 break-words text-xs text-muted-foreground">
                    {command.error ?? (command.attempts ? `${command.attempts} attempt(s)` : "waiting")}
                    {command.status === "AWAITING_APPROVAL" && principal?.role === "owner" && principal.label !== command.requested_by && (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={approvingCommandId !== null}
                        onClick={async () => {
                          setApprovingCommandId(command.id);
                          setCommandMsg(null);
                          try {
                            await api.approveCommand(command.id);
                            setCommandMsg({ text: "Command approved and queued.", error: false });
                            await loadCommands();
                          } catch (e: any) {
                            setCommandMsg({ text: e.message, error: true });
                          } finally {
                            setApprovingCommandId(null);
                          }
                        }}
                      >
                        {approvingCommandId === command.id ? "Approving…" : "Approve"}
                      </Button>
                    )}
                    {command.status === "AWAITING_APPROVAL" && principal?.label === command.requested_by && (
                      <span className="font-medium text-amber-700 dark:text-amber-400">
                        Requires a different owner
                      </span>
                    )}
                    {command.status === "AWAITING_APPROVAL" && principal !== null && principal.role !== "owner" && (
                      <span className="font-medium text-amber-700 dark:text-amber-400">
                        Owner approval required
                      </span>
                    )}
                    <Badge
                      variant={
                        command.status === "SUCCEEDED"
                          ? "success"
                          : ["FAILED", "TIMED_OUT"].includes(command.status)
                            ? "destructive"
                            : "secondary"
                      }
                    >
                      {command.status.replaceAll("_", " ")}
                    </Badge>
                  </span>
                </div>
              ))}
              <p className="text-xs text-muted-foreground">
                Commands are tenant-scoped, policy checked, idempotent, and fully audited.
              </p>
            </CardContent>
          </Card>
        )}

        {emergencyEnabled && commands !== null && (
          <Card className="min-w-0 md:col-span-2">
            <CardHeader>
              <CardTitle>Break-glass diagnostics</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {!emergencyGrant ? (
                <div className="flex max-w-sm gap-2">
                  <Input
                    aria-label="Six-digit TOTP code"
                    inputMode="numeric"
                    maxLength={6}
                    placeholder="6-digit TOTP"
                    value={totp}
                    onChange={(event) => setTotp(event.target.value.replace(/\D/g, ""))}
                  />
                  <Button
                    variant="outline"
                    onClick={async () => {
                      try {
                        const session = await api.createEmergencySession(totp);
                        setEmergencyGrant(session.grant);
                        setTotp("");
                        setCommandMsg({
                          text: `Emergency access unlocked until ${new Date(session.expires_at).toLocaleTimeString()}.`,
                          error: false,
                        });
                      } catch (e: any) {
                        setCommandMsg({ text: e.message, error: true });
                      }
                    }}
                  >
                    Unlock
                  </Button>
                </div>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {DIAGNOSTICS.map(([value, label]) => (
                    <Button
                      key={value}
                      size="sm"
                      variant="outline"
                      onClick={async () => {
                        try {
                          await api.runDiagnostic(id, value, emergencyGrant);
                          setCommandMsg({ text: `${label} diagnostic queued.`, error: false });
                          await loadCommands();
                        } catch (e: any) {
                          setCommandMsg({ text: e.message, error: true });
                          if (String(e.message).includes("grant")) setEmergencyGrant(null);
                        }
                      }}
                    >
                      {label}
                    </Button>
                  ))}
                </div>
              )}
              {commands
                .filter((command) => command.action === "diagnostic_run" && command.status === "SUCCEEDED")
                .slice(0, 1)
                .map((command) => (
                  <pre key={command.id} className="max-h-80 overflow-auto whitespace-pre-wrap break-all rounded-md bg-muted p-3 text-xs">
                    {String(command.result?.output ?? "No output")}
                  </pre>
                ))}
              <p className="text-xs text-muted-foreground">
                Owner-only, TOTP-gated, short-lived access. Commands are fixed and read-only; output and access are audited.
              </p>
            </CardContent>
          </Card>
        )}

        {(t.proxmox_guests ?? []).length > 0 && (
          <Card className="min-w-0 md:col-span-2">
            <CardHeader>
              <CardTitle>Proxmox guests ({t.proxmox_guests.length})</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {t.proxmox_guests.map((guest: any) => (
                <div key={`${guest.node}-${guest.type}-${guest.vmid}`} className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-2 text-sm">
                  <span>
                    {guest.name || `Guest ${guest.vmid}`} · {guest.type.toUpperCase()} {guest.vmid} · {guest.node}
                  </span>
                  <span className="flex items-center gap-1">
                    <Badge variant={guest.status === "running" ? "success" : "secondary"}>
                      {guest.status}
                    </Badge>
                    {guest.status !== "running" ? (
                      <Button size="sm" variant="outline" onClick={() => runProxmoxAction("proxmox_start", guest)}>Start</Button>
                    ) : (
                      <>
                        <Button size="sm" variant="outline" onClick={() => runProxmoxAction("proxmox_reboot", guest)}>Reboot</Button>
                        <Button size="sm" variant="outline" onClick={() => runProxmoxAction("proxmox_shutdown", guest)}>Shutdown</Button>
                      </>
                    )}
                  </span>
                </div>
              ))}
              <p className="text-xs text-muted-foreground">
                Lifecycle actions are restricted by the agent-local guest allowlist. Proxmox credentials never leave the node.
              </p>
            </CardContent>
          </Card>
        )}

        <Card className="min-w-0 md:col-span-2">
          <CardHeader>
            <CardTitle>Disks ({(t.disks ?? []).length})</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {(t.disks ?? []).map((d: any) => (
              <div
                key={d.device_name}
                className="flex min-w-0 flex-col gap-2 rounded-md border p-2 text-sm sm:flex-row sm:items-center sm:justify-between"
              >
                <span className="min-w-0 break-all">
                  {d.device_name} · {d.model} · SN {d.serial}
                </span>
                <span className="flex items-center gap-2 text-xs text-muted-foreground">
                  {d.temperature_c}°C · {d.power_on_hours}h
                  <Badge variant={d.health === "PASSED" ? "success" : "destructive"}>
                    {d.health}
                  </Badge>
                </span>
              </div>
            ))}
            {(t.disks ?? []).length === 0 && (
              <p className="text-sm text-muted-foreground">None reported.</p>
            )}
          </CardContent>
        </Card>
      </div>

      <DeviceEditModal
        open={editOpen}
        device={
          node
            ? {
                node_id: node.node_id,
                hostname: node.hostname,
                client_group: node.client_group,
                device_class: node.device_class,
                last_location: location,
              }
            : null
        }
        groups={groups}
        onClose={() => setEditOpen(false)}
        onSaved={() => {
          void reloadNodeAndGroups();
        }}
      />
    </main>
  );
}
