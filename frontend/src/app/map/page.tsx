"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  Battery,
  BatteryCharging,
  Crosshair,
  Home,
  MapPin,
  Navigation,
  Pencil,
  Plus,
  RefreshCw,
  Route,
  Shield,
  Trash2,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { StatusBadge } from "@/components/status-badge";
import { DeviceEditModal, type EditableDevice } from "@/components/device-edit-modal";
import { AddPersonTrackerModal } from "@/components/add-person-tracker-modal";
import type {
  GeofenceOverlay,
  LocationTrailOverlay,
  PlacePreviewOverlay,
} from "@/components/fleet-geo-map";
import { useLiveStream } from "@/hooks/useLiveStream";
import { api, type Group, type NodeSummary } from "@/lib/api";

const FleetGeoMap = dynamic(
  () => import("@/components/fleet-geo-map").then((m) => m.FleetGeoMap),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-[580px] items-center justify-center rounded-xl border bg-muted/20 text-sm text-muted-foreground">
        Loading interactive People &amp; Fleet Map…
      </div>
    ),
  },
);

const AVATAR_BG = [
  "bg-indigo-600",
  "bg-emerald-600",
  "bg-sky-600",
  "bg-amber-600",
  "bg-pink-600",
  "bg-violet-600",
  "bg-teal-600",
];

function avatarClassFor(id: string): string {
  let hash = 0;
  for (let i = 0; i < id.length; i++) {
    hash = (hash * 31 + id.charCodeAt(i)) | 0;
  }
  return AVATAR_BG[Math.abs(hash) % AVATAR_BG.length];
}

function getInitials(n: NodeSummary): string {
  if (n.tracker_id && n.tracker_id.trim()) {
    return n.tracker_id.trim().slice(0, 2).toUpperCase();
  }
  const parts = n.hostname.trim().split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return n.hostname.replace(/[^A-Za-z0-9]/g, "").slice(0, 2).toUpperCase() || "ME";
}

function relativeTime(iso?: string | null): string {
  if (!iso) return "never";
  const diffSec = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (diffSec < 45) return "just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return `${Math.floor(diffSec / 86400)}d ago`;
}

function formatMph(speedMps?: number | null): string | null {
  if (typeof speedMps !== "number" || speedMps < 0.8) return null;
  return `${Math.round(speedMps * 2.23694)} mph`;
}

export default function GeoMapPage() {
  const [nodes, setNodes] = useState<NodeSummary[]>([]);
  const [groups, setGroups] = useState<Group[]>([]);
  const [geofences, setGeofences] = useState<GeofenceOverlay[]>([]);
  const [selectedCircle, setSelectedCircle] = useState<string>("all");
  const [sidebarTab, setSidebarTab] = useState<"people" | "places">("people");

  const [focusTarget, setFocusTarget] = useState<{
    lat: number;
    lon: number;
    zoom?: number;
    seq: number;
  } | null>(null);
  const [pinningNode, setPinningNode] = useState<NodeSummary | null>(null);
  const [editingDevice, setEditingDevice] = useState<EditableDevice | null>(null);
  const [addPersonOpen, setAddPersonOpen] = useState(false);

  // Breadcrumb Trail state
  const [activeTrail, setActiveTrail] = useState<LocationTrailOverlay | null>(null);
  const [trailHours, setTrailHours] = useState<number>(24);
  const [trailLoading, setTrailLoading] = useState(false);

  // Places (Geofence) creation state
  const [pickingPlace, setPickingPlace] = useState(false);
  const [placeName, setPlaceName] = useState("");
  const [placeLat, setPlaceLat] = useState("");
  const [placeLon, setPlaceLon] = useState("");
  const [placeRadius, setPlaceRadius] = useState(200);
  const [alertEnter, setAlertEnter] = useState(true);
  const [alertExit, setAlertExit] = useState(true);
  const [placeSeverity, setPlaceSeverity] = useState("INFO");
  const [placeBusy, setPlaceBusy] = useState(false);
  const [placesError, setPlacesError] = useState<string | null>(null);

  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tileUsage, setTileUsage] = useState<{
    month_utc: string;
    upstream_requests: number;
    cache_hits: number;
    cache_hit_ratio_pct: number;
    monthly_limit: number;
    percent_used: number;
    status: "ok" | "warning" | "capped";
  } | null>(null);

  const load = useCallback(async () => {
    try {
      const [nRes, gRes] = await Promise.all([api.nodes(), api.groups()]);
      setNodes(nRes.nodes);
      setGroups(gRes.groups);
    } catch {
      // AuthGate handles unauthenticated state
    }
    api
      .mapTileUsage()
      .then((u) => setTileUsage(u))
      .catch(() => {});
    try {
      const gf = await api.geofences();
      setGeofences(gf.geofences);
      setPlacesError(null);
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
    if (e.type === "node.connected" || e.type === "node.telemetry" || e.type === "telemetry") {
      void load();
    }
  });

  const visibleNodes =
    selectedCircle === "all"
      ? nodes
      : nodes.filter((n) => n.client_group === selectedCircle);

  const located = visibleNodes.filter(
    (n) => n.last_location && typeof n.last_location.lat === "number",
  );
  const unlocated = visibleNodes.filter(
    (n) => !n.last_location || typeof n.last_location.lat !== "number",
  );

  const loadTrail = useCallback(async (nodeId: string, hostname: string, hours: number) => {
    setTrailLoading(true);
    setNotice(null);
    try {
      const res = await api.locationHistory(nodeId, hours);
      setActiveTrail({
        nodeId,
        hostname,
        points: res.points,
      });
      if (res.points.length === 0) {
        setNotice(`No GPS trail points recorded for ${hostname} in the last ${hours}h yet.`);
      } else {
        setNotice(`Showing ${res.points.length} GPS breadcrumb points for ${hostname} (last ${hours}h).`);
      }
    } catch (err: unknown) {
      setNotice(err instanceof Error ? err.message : "Could not load movement history.");
    } finally {
      setTrailLoading(false);
    }
  }, []);

  const handleMapClick = async (lat: number, lon: number) => {
    if (pickingPlace) {
      setPlaceLat(lat.toFixed(6));
      setPlaceLon(lon.toFixed(6));
      setPickingPlace(false);
      setSidebarTab("places");
      setNotice(`Place center set to ${lat.toFixed(5)}, ${lon.toFixed(5)}. Name it and click Save Place.`);
      return;
    }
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
      setNotice("Browser GPS is unavailable — click 'Pin' to place manually on the map.");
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

  const fillPlaceWithMyGps = () => {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setPlacesError("Browser GPS unavailable — click 'Pick on Map' instead.");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setPlaceLat(pos.coords.latitude.toFixed(6));
        setPlaceLon(pos.coords.longitude.toFixed(6));
        setFocusTarget({
          lat: pos.coords.latitude,
          lon: pos.coords.longitude,
          zoom: 15,
          seq: Date.now(),
        });
        setPlacesError(null);
      },
      (err) => setPlacesError(`GPS error: ${err.message}`),
      { enableHighAccuracy: true, timeout: 10000 },
    );
  };

  const handleCreatePlace = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = placeName.trim();
    const latNum = Number(placeLat);
    const lonNum = Number(placeLon);
    if (!trimmed) {
      setPlacesError("Give this Place a name (e.g., Home, Work, School).");
      return;
    }
    if (!Number.isFinite(latNum) || !Number.isFinite(lonNum) || placeLat === "" || placeLon === "") {
      setPlacesError("Click 'Pick on Map' or 'Use My GPS' to set the Place center.");
      return;
    }
    setPlaceBusy(true);
    setPlacesError(null);
    try {
      await api.createGeofence({
        name: trimmed,
        lat: latNum,
        lon: lonNum,
        radius_m: placeRadius,
        alert_on_enter: alertEnter,
        alert_on_exit: alertExit,
        severity: placeSeverity,
      });
      setPlaceName("");
      setPlaceLat("");
      setPlaceLon("");
      setPickingPlace(false);
      setNotice(`Place "${trimmed}" saved (${placeRadius}m radius).`);
      setFocusTarget({ lat: latNum, lon: lonNum, zoom: 15, seq: Date.now() });
      await load();
    } catch (err: unknown) {
      setPlacesError(err instanceof Error ? err.message : "Could not save Place.");
    } finally {
      setPlaceBusy(false);
    }
  };

  const handleDeletePlace = async (id: string, name: string) => {
    try {
      await api.deleteGeofence(id);
      setNotice(`Removed Place "${name}".`);
      await load();
    } catch (err: unknown) {
      setPlacesError(err instanceof Error ? err.message : "Could not delete Place.");
    }
  };

  const placePreview: PlacePreviewOverlay | null =
    sidebarTab === "places" &&
    placeLat !== "" &&
    placeLon !== "" &&
    Number.isFinite(Number(placeLat)) &&
    Number.isFinite(Number(placeLon))
      ? {
          name: placeName || "New Place",
          lat: Number(placeLat),
          lon: Number(placeLon),
          radius_m: placeRadius,
        }
      : null;

  const interactionBanner = pickingPlace
    ? "Click anywhere on the map to set the center for your new Place"
    : pinningNode
      ? `Click anywhere on the map to pin ${pinningNode.hostname}`
      : null;

  return (
    <main className="mx-auto max-w-7xl space-y-4 p-4 sm:p-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-3 text-sm text-muted-foreground">
            <Link href="/" className="hover:text-foreground hover:underline">
              ← Fleet Dashboard
            </Link>
            <span>·</span>
            <Link href="/settings?tab=alerts" className="hover:text-foreground hover:underline">
              Alert Channels
            </Link>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
              <MapPin className="h-5 w-5 text-emerald-400" />
              People, Circles &amp; Fleet Map
            </h1>
            <Badge variant="outline">
              {located.length} / {visibleNodes.length} located
            </Badge>
            <Badge variant="secondary">{geofences.length} places</Badge>
            {tileUsage && (
              <Badge
                variant={
                  tileUsage.status === "capped"
                    ? "destructive"
                    : tileUsage.status === "warning"
                      ? "warning"
                      : "outline"
                }
                title={`CARTO Basemaps (${tileUsage.month_utc} UTC): ${tileUsage.upstream_requests.toLocaleString()} upstream / ${tileUsage.monthly_limit.toLocaleString()} free monthly limit (${tileUsage.cache_hits.toLocaleString()} served free from Hub cache)`}
              >
                Tiles ({tileUsage.month_utc}): {tileUsage.upstream_requests.toLocaleString()} /{" "}
                {(tileUsage.monthly_limit / 1000).toFixed(0)}k ({tileUsage.percent_used.toFixed(2)}%)
                {tileUsage.cache_hits > 0 ? ` · ${tileUsage.cache_hit_ratio_pct.toFixed(0)}% cached` : ""}
              </Badge>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" onClick={() => setAddPersonOpen(true)}>
            <UserPlus className="mr-1.5 h-3.5 w-3.5" />
            Add iPhone / Person
          </Button>
          <Button
            size="sm"
            variant={pickingPlace ? "default" : "outline"}
            onClick={() => {
              setPinningNode(null);
              setSidebarTab("places");
              setPickingPlace((v) => !v);
            }}
          >
            <Plus className="mr-1.5 h-3.5 w-3.5" />
            {pickingPlace ? "Cancel Place Pick" : "Add Place"}
          </Button>
          {pinningNode && (
            <Button size="sm" variant="outline" onClick={() => setPinningNode(null)}>
              Cancel Pin
            </Button>
          )}
          <Button size="sm" variant="outline" onClick={() => void load()}>
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
            Refresh
          </Button>
        </div>
      </header>

      {/* Circle / Group Filter Bar */}
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="mr-1 flex items-center gap-1 text-xs font-medium text-muted-foreground">
          <Users className="h-3.5 w-3.5" />
          Circles:
        </span>
        <button
          type="button"
          onClick={() => setSelectedCircle("all")}
          className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
            selectedCircle === "all"
              ? "border-primary bg-primary text-primary-foreground"
              : "text-muted-foreground hover:bg-muted hover:text-foreground"
          }`}
        >
          All ({nodes.length})
        </button>
        {groups.map((g) => (
          <button
            key={g.slug}
            type="button"
            onClick={() => setSelectedCircle(g.slug)}
            className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
              selectedCircle === g.slug
                ? "border-primary bg-primary text-primary-foreground"
                : "text-muted-foreground hover:bg-muted hover:text-foreground"
            }`}
          >
            {g.name} ({g.node_count})
          </button>
        ))}
      </div>

      {notice && (
        <div className="flex items-center justify-between gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-300">
          <span>{notice}</span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            className="text-emerald-200/70 hover:text-emerald-200"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Active Breadcrumb Trail Bar */}
      {activeTrail && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-sky-500/40 bg-sky-500/10 px-4 py-2 text-xs">
          <div className="flex items-center gap-2 font-medium text-sky-300">
            <Route className="h-4 w-4" />
            <span>
              Movement Trail: <strong>{activeTrail.hostname}</strong> ({activeTrail.points.length} points)
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            {[1, 6, 24, 168].map((h) => (
              <button
                key={h}
                type="button"
                disabled={trailLoading}
                onClick={() => {
                  setTrailHours(h);
                  void loadTrail(activeTrail.nodeId, activeTrail.hostname, h);
                }}
                className={`rounded border px-2 py-0.5 text-[11px] font-medium ${
                  trailHours === h
                    ? "border-sky-400 bg-sky-500 text-slate-950"
                    : "border-sky-500/30 text-sky-200 hover:bg-sky-500/20"
                }`}
              >
                {h < 24 ? `${h}h` : `${h / 24}d`}
              </button>
            ))}
            <Button
              size="sm"
              variant="ghost"
              className="h-6 px-2 text-xs text-sky-200"
              onClick={() => setActiveTrail(null)}
            >
              <X className="mr-1 h-3 w-3" />
              Hide Trail
            </Button>
          </div>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-[1fr_365px]">
        <FleetGeoMap
          nodes={visibleNodes}
          geofences={geofences}
          focusTarget={focusTarget}
          interactionBanner={interactionBanner}
          activeTrail={activeTrail}
          placePreview={placePreview}
          onMapClick={pickingPlace || pinningNode ? (lat, lon) => void handleMapClick(lat, lon) : undefined}
          heightClass="h-[600px]"
        />

        {/* Right Sidebar: People & Devices | Places */}
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-1 rounded-lg border bg-muted/30 p-1 text-xs">
            <button
              type="button"
              onClick={() => setSidebarTab("people")}
              className={`flex items-center justify-center gap-1.5 rounded-md py-1.5 font-medium transition ${
                sidebarTab === "people"
                  ? "bg-background text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              <Users className="h-3.5 w-3.5" />
              People &amp; Devices ({visibleNodes.length})
            </button>
            <button
              type="button"
              onClick={() => setSidebarTab("places")}
              className={`flex items-center justify-center gap-1.5 rounded-md py-1.5 font-medium transition ${
                sidebarTab === "places"
                  ? "bg-background text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              <Home className="h-3.5 w-3.5" />
              Places ({geofences.length})
            </button>
          </div>

          {sidebarTab === "people" ? (
            <>
              <Card>
                <CardHeader className="flex-row items-center justify-between space-y-0 pb-2">
                  <CardTitle className="text-sm">Live on Map ({located.length})</CardTitle>
                  <button
                    type="button"
                    onClick={() => setAddPersonOpen(true)}
                    className="text-xs font-medium text-emerald-400 hover:underline"
                  >
                    + Add iPhone
                  </button>
                </CardHeader>
                <CardContent className="max-h-[340px] space-y-2.5 overflow-y-auto text-xs">
                  {loading ? (
                    <p className="text-muted-foreground">Loading people &amp; devices…</p>
                  ) : located.length === 0 ? (
                    <div className="space-y-2 py-2 text-muted-foreground">
                      <p>No people or devices are sharing GPS yet in this circle.</p>
                      <Button size="sm" variant="outline" className="w-full" onClick={() => setAddPersonOpen(true)}>
                        <UserPlus className="mr-1.5 h-3.5 w-3.5" />
                        Set Up iPhone Tracker (OwnTracks)
                      </Button>
                    </div>
                  ) : (
                    located.map((n) => {
                      const loc = n.last_location!;
                      const mph = formatMph(loc.speed_mps);
                      const isTrailActive = activeTrail?.nodeId === n.node_id;
                      const battColor =
                        n.battery_pct !== undefined && n.battery_pct !== null
                          ? n.battery_pct <= 20
                            ? "text-red-400"
                            : n.battery_pct <= 45
                              ? "text-amber-400"
                              : "text-emerald-400"
                          : "text-muted-foreground";

                      return (
                        <div
                          key={n.node_id}
                          className={`rounded-lg border p-2.5 transition ${
                            isTrailActive ? "border-sky-500/60 bg-sky-500/5" : "hover:border-primary/40"
                          }`}
                        >
                          <div className="flex items-start gap-2.5">
                            {/* Avatar initials badge */}
                            <button
                              type="button"
                              onClick={() =>
                                setFocusTarget({
                                  lat: loc.lat,
                                  lon: loc.lon,
                                  zoom: 15,
                                  seq: Date.now(),
                                })
                              }
                              className={`relative flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-xs font-bold text-white shadow ${avatarClassFor(
                                n.node_id,
                              )}`}
                              title="Focus on map"
                            >
                              {getInitials(n)}
                              <span
                                className={`absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-background ${
                                  n.status === "ONLINE"
                                    ? "bg-emerald-400"
                                    : n.status === "STALE"
                                      ? "bg-amber-400"
                                      : "bg-red-500"
                                }`}
                              />
                            </button>

                            <div className="min-w-0 flex-1">
                              <div className="flex items-center justify-between gap-1">
                                <button
                                  type="button"
                                  className="truncate text-left text-sm font-semibold hover:underline"
                                  onClick={() =>
                                    setFocusTarget({
                                      lat: loc.lat,
                                      lon: loc.lon,
                                      zoom: 15,
                                      seq: Date.now(),
                                    })
                                  }
                                >
                                  {n.hostname}
                                </button>
                                {n.battery_pct !== undefined && n.battery_pct !== null && (
                                  <span className={`flex items-center gap-0.5 text-[11px] font-semibold ${battColor}`}>
                                    {n.battery_charging ? (
                                      <BatteryCharging className="h-3.5 w-3.5" />
                                    ) : (
                                      <Battery className="h-3.5 w-3.5" />
                                    )}
                                    {Math.round(n.battery_pct)}%
                                  </span>
                                )}
                              </div>

                              <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px]">
                                {loc.zone ? (
                                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 font-medium text-emerald-300">
                                    <Home className="h-2.5 w-2.5" />
                                    At {loc.zone}
                                  </span>
                                ) : mph ? (
                                  <span className="inline-flex items-center gap-1 rounded-full bg-sky-500/15 px-2 py-0.5 font-medium text-sky-300">
                                    <Navigation className="h-2.5 w-2.5" />
                                    Moving · {mph}
                                  </span>
                                ) : (
                                  <span className="text-muted-foreground">
                                    {loc.lat.toFixed(4)}, {loc.lon.toFixed(4)}
                                  </span>
                                )}
                                <span className="text-muted-foreground">
                                  · {relativeTime(loc.updated_at || n.last_seen)}
                                </span>
                              </div>

                              <div className="mt-2 flex flex-wrap items-center gap-1">
                                <Button
                                  size="sm"
                                  variant={isTrailActive ? "default" : "outline"}
                                  className="h-6 px-2 text-[11px]"
                                  disabled={trailLoading}
                                  onClick={() => {
                                    if (isTrailActive) {
                                      setActiveTrail(null);
                                    } else {
                                      void loadTrail(n.node_id, n.hostname, trailHours);
                                    }
                                  }}
                                >
                                  <Route className="mr-1 h-3 w-3" />
                                  {isTrailActive ? "Hide Trail" : "Trail"}
                                </Button>
                                <Button
                                  size="sm"
                                  variant="outline"
                                  className="h-6 px-2 text-[11px]"
                                  onClick={() => {
                                    setPickingPlace(false);
                                    setPinningNode(n);
                                  }}
                                >
                                  <MapPin className="mr-1 h-3 w-3" />
                                  Pin
                                </Button>
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  className="h-6 px-1.5 text-[11px]"
                                  onClick={() =>
                                    setEditingDevice({
                                      node_id: n.node_id,
                                      hostname: n.hostname,
                                      client_group: n.client_group,
                                      device_class: n.device_class,
                                      last_location: n.last_location,
                                    })
                                  }
                                  title="Rename, move circle, or edit coordinates"
                                >
                                  <Pencil className="h-3 w-3" />
                                </Button>
                              </div>
                            </div>
                          </div>
                        </div>
                      );
                    })
                  )}
                </CardContent>
              </Card>

              {/* Waiting for first GPS fix / Unlocated */}
              <Card>
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm">
                    Waiting for GPS / Unlocated ({unlocated.length})
                  </CardTitle>
                </CardHeader>
                <CardContent className="max-h-[210px] space-y-2 overflow-y-auto text-xs">
                  {unlocated.length === 0 ? (
                    <p className="text-muted-foreground">Every device in this circle has coordinates!</p>
                  ) : (
                    unlocated.map((n) => (
                      <div
                        key={n.node_id}
                        className="space-y-1.5 rounded-md border border-dashed p-2"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex min-w-0 items-center gap-2">
                            <span
                              className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[10px] font-bold text-white ${avatarClassFor(
                                n.node_id,
                              )}`}
                            >
                              {getInitials(n)}
                            </span>
                            <div className="min-w-0">
                              <div className="truncate font-medium">{n.hostname}</div>
                              <div className="truncate text-[10px] text-muted-foreground">
                                {n.client_group} · {n.platform || n.device_class || "device"}
                              </div>
                            </div>
                          </div>
                          <StatusBadge status={n.status} />
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-6 px-2 text-[11px]"
                            onClick={() => {
                              setPickingPlace(false);
                              setPinningNode(n);
                            }}
                          >
                            <MapPin className="mr-1 h-3 w-3" />
                            Pin on Map
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-6 px-2 text-[11px]"
                            onClick={() => pinWithMyGps(n)}
                          >
                            <Crosshair className="mr-1 h-3 w-3" />
                            Use My GPS
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            className="h-6 px-2 text-[11px]"
                            onClick={() =>
                              setEditingDevice({
                                node_id: n.node_id,
                                hostname: n.hostname,
                                client_group: n.client_group,
                                device_class: n.device_class,
                                last_location: n.last_location,
                              })
                            }
                          >
                            <Pencil className="mr-1 h-3 w-3" />
                            Edit
                          </Button>
                        </div>
                      </div>
                    ))
                  )}
                </CardContent>
              </Card>
            </>
          ) : (
            /* Places (Geofences) Tab */
            <div className="space-y-4">
              <Card>
                <CardHeader className="pb-2">
                  <CardTitle className="flex items-center gap-1.5 text-sm">
                    <Shield className="h-4 w-4 text-emerald-400" />
                    Add a Place (Arrive &amp; Leave Alerts)
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <form onSubmit={handleCreatePlace} className="space-y-3 text-xs">
                    <div className="space-y-1">
                      <label className="font-medium">Place Name</label>
                      <Input
                        value={placeName}
                        onChange={(e) => setPlaceName(e.target.value)}
                        placeholder="Home, Work, School, Office…"
                        className="h-8 text-xs"
                        required
                      />
                    </div>

                    <div className="flex gap-2">
                      <Button
                        type="button"
                        size="sm"
                        variant={pickingPlace ? "default" : "outline"}
                        className="h-7 flex-1 text-xs"
                        onClick={() => {
                          setPinningNode(null);
                          setPickingPlace((v) => !v);
                        }}
                      >
                        <MapPin className="mr-1 h-3 w-3" />
                        {pickingPlace ? "Click Map Now…" : "Pick on Map"}
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-7 flex-1 text-xs"
                        onClick={fillPlaceWithMyGps}
                      >
                        <Crosshair className="mr-1 h-3 w-3" />
                        Use My GPS
                      </Button>
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <Input
                        value={placeLat}
                        onChange={(e) => setPlaceLat(e.target.value)}
                        placeholder="Latitude"
                        className="h-8 text-xs"
                      />
                      <Input
                        value={placeLon}
                        onChange={(e) => setPlaceLon(e.target.value)}
                        placeholder="Longitude"
                        className="h-8 text-xs"
                      />
                    </div>

                    <div className="space-y-1">
                      <div className="flex items-center justify-between">
                        <label className="font-medium">Radius</label>
                        <span className="font-mono text-muted-foreground">{placeRadius} m</span>
                      </div>
                      <input
                        type="range"
                        min={50}
                        max={3000}
                        step={50}
                        value={placeRadius}
                        onChange={(e) => setPlaceRadius(Number(e.target.value))}
                        className="w-full accent-emerald-500"
                      />
                    </div>

                    <div className="flex flex-wrap items-center gap-4">
                      <label className="flex items-center gap-1.5">
                        <input
                          type="checkbox"
                          checked={alertEnter}
                          onChange={(e) => setAlertEnter(e.target.checked)}
                        />
                        Alert on Arrival
                      </label>
                      <label className="flex items-center gap-1.5">
                        <input
                          type="checkbox"
                          checked={alertExit}
                          onChange={(e) => setAlertExit(e.target.checked)}
                        />
                        Alert on Departure
                      </label>
                    </div>

                    <div className="flex items-center justify-between gap-2">
                      <label className="text-muted-foreground">Alert Severity</label>
                      <select
                        value={placeSeverity}
                        onChange={(e) => setPlaceSeverity(e.target.value)}
                        className="h-7 rounded border bg-background px-2 text-xs"
                      >
                        <option value="INFO">Info (Gentle)</option>
                        <option value="WARNING">Warning</option>
                        <option value="HIGH">High</option>
                        <option value="CRITICAL">Critical</option>
                      </select>
                    </div>

                    {placesError && (
                      <p className="rounded border border-destructive/40 bg-destructive/10 px-2.5 py-1.5 text-destructive">
                        {placesError}
                      </p>
                    )}

                    <Button type="submit" size="sm" className="w-full" disabled={placeBusy}>
                      {placeBusy ? "Saving Place…" : "Save Place"}
                    </Button>
                  </form>
                </CardContent>
              </Card>

              <Card>
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm">Saved Places ({geofences.length})</CardTitle>
                </CardHeader>
                <CardContent className="max-h-[240px] space-y-2 overflow-y-auto text-xs">
                  {geofences.length === 0 ? (
                    <p className="text-muted-foreground">
                      No Places yet. Drop a pin for Home, Work, or School above to get Arrival &amp; Departure alerts.
                    </p>
                  ) : (
                    geofences.map((g) => (
                      <div
                        key={g.id}
                        className="flex items-center justify-between gap-2 rounded-md border p-2 hover:border-primary/40"
                      >
                        <button
                          type="button"
                          className="min-w-0 flex-1 text-left"
                          onClick={() =>
                            setFocusTarget({ lat: g.lat, lon: g.lon, zoom: 15, seq: Date.now() })
                          }
                        >
                          <div className="font-semibold">📍 {g.name}</div>
                          <div className="text-[11px] text-muted-foreground">
                            {Math.round(g.radius_m)}m radius ·{" "}
                            {[g.alert_on_enter ? "Arrive" : null, g.alert_on_exit ? "Leave" : null]
                              .filter(Boolean)
                              .join(" & ") || "Silent"}
                          </div>
                        </button>
                        <Button
                          size="sm"
                          variant="ghost"
                          className="h-7 w-7 p-0 text-muted-foreground hover:text-destructive"
                          onClick={() => void handleDeletePlace(g.id, g.name)}
                          title={`Delete ${g.name}`}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    ))
                  )}
                </CardContent>
              </Card>
            </div>
          )}
        </div>
      </div>

      <DeviceEditModal
        open={Boolean(editingDevice)}
        device={editingDevice}
        groups={groups}
        onClose={() => setEditingDevice(null)}
        onSaved={() => {
          void load();
        }}
      />

      <AddPersonTrackerModal
        open={addPersonOpen}
        groups={groups}
        onClose={() => setAddPersonOpen(false)}
        onCreated={() => {
          void load();
        }}
      />
    </main>
  );
}
