"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  Crosshair,
  MapPin,
  Pencil,
  RefreshCw,
  Shield,
  Smartphone,
  Server,
  Laptop,
  Cpu,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { StatusBadge } from "@/components/status-badge";
import { DeviceEditModal, type EditableDevice } from "@/components/device-edit-modal";
import type { GeofenceOverlay } from "@/components/fleet-geo-map";
import { useLiveStream } from "@/hooks/useLiveStream";
import { api, type DeviceClass, type Group, type NodeSummary } from "@/lib/api";

const FleetGeoMap = dynamic(
  () => import("@/components/fleet-geo-map").then((m) => m.FleetGeoMap),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-[560px] items-center justify-center rounded-xl border bg-muted/20 text-sm text-muted-foreground">
        Loading interactive fleet map…
      </div>
    ),
  },
);

function SmallDeviceIcon({ dc }: { dc?: DeviceClass }) {
  switch (dc) {
    case "mobile":
      return <Smartphone className="h-3.5 w-3.5 text-muted-foreground" />;
    case "workstation":
      return <Laptop className="h-3.5 w-3.5 text-muted-foreground" />;
    case "iot":
      return <Cpu className="h-3.5 w-3.5 text-muted-foreground" />;
    default:
      return <Server className="h-3.5 w-3.5 text-muted-foreground" />;
  }
}

export default function GeoMapPage() {
  const [nodes, setNodes] = useState<NodeSummary[]>([]);
  const [groups, setGroups] = useState<Group[]>([]);
  const [geofences, setGeofences] = useState<GeofenceOverlay[]>([]);
  const [focusTarget, setFocusTarget] = useState<{
    lat: number;
    lon: number;
    zoom?: number;
    seq: number;
  } | null>(null);
  const [pinningNode, setPinningNode] = useState<NodeSummary | null>(null);
  const [editingDevice, setEditingDevice] = useState<EditableDevice | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const [nRes, gRes] = await Promise.all([api.nodes(), api.groups()]);
      setNodes(nRes.nodes);
      setGroups(gRes.groups);
    } catch {
      // AuthGate handles unauthenticated state
    }
    try {
      const gf = await api.geofences();
      setGeofences(gf.geofences);
    } catch {
      setGeofences([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = setInterval(load, 15000);
    return () => clearInterval(timer);
  }, [load]);

  useLiveStream((e) => {
    if (e.type === "node.connected" || e.type === "telemetry") {
      void load();
    }
  });

  const located = nodes.filter(
    (n) => n.last_location && typeof n.last_location.lat === "number",
  );
  const unlocated = nodes.filter(
    (n) => !n.last_location || typeof n.last_location.lat !== "number",
  );

  const handleMapClick = async (lat: number, lon: number) => {
    if (!pinningNode) return;
    const target = pinningNode;
    setPinningNode(null);
    setNotice(null);
    try {
      await api.updateNode(target.node_id, {
        location: { lat, lon, source: "map-pin" },
      });
      setNotice(`Pinned ${target.hostname} to ${lat.toFixed(5)}, ${lon.toFixed(5)}.`);
      setFocusTarget({ lat, lon, zoom: 14, seq: Date.now() });
      await load();
    } catch (e: unknown) {
      setNotice(e instanceof Error ? e.message : "Could not pin device location.");
    }
  };

  const pinWithMyGps = (node: NodeSummary) => {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setNotice("Browser GPS is unavailable — click 'Pin on Map' to place manually.");
      return;
    }
    setNotice(`Reading GPS for ${node.hostname}…`);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        try {
          await api.updateNode(node.node_id, {
            location: {
              lat: pos.coords.latitude,
              lon: pos.coords.longitude,
              accuracy_m: pos.coords.accuracy,
              source: "browser-gps",
            },
          });
          setNotice(`Updated ${node.hostname} with your current GPS coordinates.`);
          setFocusTarget({
            lat: pos.coords.latitude,
            lon: pos.coords.longitude,
            zoom: 15,
            seq: Date.now(),
          });
          await load();
        } catch (e: unknown) {
          setNotice(e instanceof Error ? e.message : "Failed to save GPS coordinates.");
        }
      },
      (err) => {
        setNotice(`GPS error: ${err.message}`);
      },
      { enableHighAccuracy: true, timeout: 10000 },
    );
  };

  return (
    <main className="mx-auto max-w-7xl space-y-5 p-4 sm:p-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-3 text-sm text-muted-foreground">
            <Link href="/" className="hover:text-foreground hover:underline">
              ← Fleet Dashboard
            </Link>
            <span>·</span>
            <Link href="/settings?tab=enterprise" className="hover:text-foreground hover:underline">
              Manage Geofences
            </Link>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
              <MapPin className="h-5 w-5 text-emerald-400" />
              Geo Tracker &amp; Fleet Map
            </h1>
            <Badge variant="outline">
              {located.length} / {nodes.length} located
            </Badge>
            {geofences.length > 0 && (
              <Badge variant="secondary">{geofences.length} geofences</Badge>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {pinningNode && (
            <Button size="sm" variant="outline" onClick={() => setPinningNode(null)}>
              Cancel Pinning
            </Button>
          )}
          <Button size="sm" variant="outline" onClick={() => void load()}>
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
            Refresh
          </Button>
        </div>
      </header>

      {notice && (
        <p className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-300">
          {notice}
        </p>
      )}

      <div className="grid gap-5 lg:grid-cols-[1fr_340px]">
        <FleetGeoMap
          nodes={nodes}
          geofences={geofences}
          focusTarget={focusTarget}
          pinningDeviceName={pinningNode?.hostname ?? null}
          onMapClick={pinningNode ? (lat, lon) => void handleMapClick(lat, lon) : undefined}
          heightClass="h-[580px]"
        />

        <div className="space-y-4">
          {/* Located Devices */}
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm">Tracked Devices ({located.length})</CardTitle>
            </CardHeader>
            <CardContent className="max-h-[260px] space-y-2 overflow-y-auto text-xs">
              {loading ? (
                <p className="text-muted-foreground">Loading devices…</p>
              ) : located.length === 0 ? (
                <p className="text-muted-foreground">
                  No devices have reported coordinates yet. Enable{" "}
                  <strong>Opt-in device location tracking</strong> in the Android app, or click{" "}
                  <strong>Pin on Map</strong> below for any server or phone.
                </p>
              ) : (
                located.map((n) => (
                  <div
                    key={n.node_id}
                    className="flex items-center justify-between gap-2 rounded-md border p-2 hover:border-primary/40"
                  >
                    <button
                      type="button"
                      className="min-w-0 flex-1 text-left"
                      onClick={() =>
                        n.last_location &&
                        setFocusTarget({
                          lat: n.last_location.lat,
                          lon: n.last_location.lon,
                          zoom: 15,
                          seq: Date.now(),
                        })
                      }
                    >
                      <div className="flex items-center gap-1.5 font-medium">
                        <SmallDeviceIcon dc={n.device_class} />
                        <span className="truncate">{n.hostname}</span>
                      </div>
                      <p className="truncate text-[11px] text-muted-foreground">
                        {n.client_group} ·{" "}
                        {n.last_location?.zone ||
                          `${n.last_location!.lat.toFixed(4)}, ${n.last_location!.lon.toFixed(4)}`}
                      </p>
                    </button>
                    <div className="flex shrink-0 items-center gap-1">
                      <StatusBadge status={n.status} />
                      <Button
                        size="sm"
                        variant="ghost"
                        className="h-7 w-7 p-0"
                        title="Rename / Move / Edit location"
                        onClick={() => setEditingDevice(n)}
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </div>
                ))
              )}
            </CardContent>
          </Card>

          {/* Unlocated Devices */}
          {unlocated.length > 0 && (
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm">Devices Without Location ({unlocated.length})</CardTitle>
              </CardHeader>
              <CardContent className="max-h-[220px] space-y-2 overflow-y-auto text-xs">
                {unlocated.map((n) => (
                  <div key={n.node_id} className="space-y-1.5 rounded-md border p-2">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-1.5 font-medium">
                        <SmallDeviceIcon dc={n.device_class} />
                        <span className="truncate">{n.hostname}</span>
                      </div>
                      <span className="text-[11px] text-muted-foreground">{n.client_group}</span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      <Button
                        size="sm"
                        variant={pinningNode?.node_id === n.node_id ? "default" : "outline"}
                        className="h-7 px-2 text-[11px]"
                        onClick={() =>
                          setPinningNode(pinningNode?.node_id === n.node_id ? null : n)
                        }
                      >
                        <MapPin className="mr-1 h-3 w-3" />
                        {pinningNode?.node_id === n.node_id ? "Click map now…" : "Pin on Map"}
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        className="h-7 px-2 text-[11px]"
                        onClick={() => pinWithMyGps(n)}
                      >
                        <Crosshair className="mr-1 h-3 w-3" />
                        Use My GPS
                      </Button>
                    </div>
                  </div>
                ))}
              </CardContent>
            </Card>
          )}

          {/* Geofences */}
          {geofences.length > 0 && (
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-1.5 text-sm">
                  <Shield className="h-3.5 w-3.5 text-emerald-400" />
                  Geofence Zones ({geofences.length})
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-1.5 text-xs">
                {geofences.map((z) => (
                  <button
                    key={z.id}
                    type="button"
                    className="flex w-full items-center justify-between rounded-md border p-2 text-left hover:border-primary/40"
                    onClick={() =>
                      setFocusTarget({ lat: z.lat, lon: z.lon, zoom: 15, seq: Date.now() })
                    }
                  >
                    <span className="font-medium">{z.name}</span>
                    <span className="text-[11px] text-muted-foreground">{z.radius_m}m radius</span>
                  </button>
                ))}
              </CardContent>
            </Card>
          )}
        </div>
      </div>

      <DeviceEditModal
        open={editingDevice !== null}
        device={editingDevice}
        groups={groups}
        onClose={() => setEditingDevice(null)}
        onSaved={() => void load()}
      />
    </main>
  );
}
