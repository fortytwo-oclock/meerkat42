"use client";

import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import type { LocationBreadcrumb, NodeSummary } from "@/lib/api";

export interface GeofenceOverlay {
  id: string;
  name: string;
  lat: number;
  lon: number;
  radius_m: number;
  alert_on_enter?: boolean;
  alert_on_exit?: boolean;
  severity: string;
}

export interface LocationTrailOverlay {
  nodeId: string;
  hostname: string;
  points: LocationBreadcrumb[];
}

export interface PlacePreviewOverlay {
  name: string;
  lat: number;
  lon: number;
  radius_m: number;
}

const TILE_THEMES = {
  dark: {
    url: "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
    attribution: "&copy; OpenStreetMap contributors &copy; CARTO",
  },
  light: {
    url: "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
    attribution: "&copy; OpenStreetMap contributors",
  },
} as const;

const AVATAR_COLORS = [
  "#6366f1",
  "#10b981",
  "#0ea5e9",
  "#f59e0b",
  "#ec4899",
  "#8b5cf6",
  "#14b8a6",
];

function avatarColorFor(id: string): string {
  let hash = 0;
  for (let i = 0; i < id.length; i++) {
    hash = (hash * 31 + id.charCodeAt(i)) | 0;
  }
  return AVATAR_COLORS[Math.abs(hash) % AVATAR_COLORS.length];
}

function initialsFor(n: NodeSummary): string {
  if (n.tracker_id && n.tracker_id.trim()) {
    return n.tracker_id.trim().slice(0, 2).toUpperCase();
  }
  const parts = n.hostname.trim().split(/\s+/).filter(Boolean);
  if (parts.length >= 2) {
    return (parts[0][0] + parts[1][0]).toUpperCase();
  }
  const clean = n.hostname.replace(/[^A-Za-z0-9]/g, "").toUpperCase();
  return clean.slice(0, 2) || "ME";
}

function statusColor(status: string): string {
  switch (status) {
    case "ONLINE":
      return "#10b981";
    case "STALE":
      return "#f59e0b";
    default:
      return "#ef4444";
  }
}

function deviceBadgeGlyph(deviceClass?: string): string {
  switch (deviceClass) {
    case "mobile":
      return "📱";
    case "workstation":
      return "💻";
    case "iot":
      return "📡";
    default:
      return "🖥️";
  }
}

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatMph(speedMps?: number | null): string | null {
  if (typeof speedMps !== "number" || speedMps < 0.8) return null;
  return `${Math.round(speedMps * 2.23694)} mph`;
}

export function FleetGeoMap({
  nodes,
  geofences = [],
  focusTarget,
  pinningDeviceName,
  interactionBanner,
  activeTrail,
  placePreview,
  onMapClick,
  heightClass = "h-[540px]",
}: {
  nodes: NodeSummary[];
  geofences?: GeofenceOverlay[];
  focusTarget?: { lat: number; lon: number; zoom?: number; seq: number } | null;
  pinningDeviceName?: string | null;
  interactionBanner?: string | null;
  activeTrail?: LocationTrailOverlay | null;
  placePreview?: PlacePreviewOverlay | null;
  onMapClick?: (lat: number, lon: number) => void;
  heightClass?: string;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<L.Map | null>(null);
  const tileRef = useRef<L.TileLayer | null>(null);
  const layerGroupRef = useRef<L.LayerGroup | null>(null);
  const fittedRef = useRef(false);
  const onClickRef = useRef(onMapClick);
  onClickRef.current = onMapClick;

  const [theme, setTheme] = useState<"dark" | "light">("dark");

  // Initialize Leaflet map once
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const map = L.map(containerRef.current, {
      center: [39.5, -98.35],
      zoom: 4,
      zoomControl: true,
    });
    const tiles = L.tileLayer(TILE_THEMES.dark.url, {
      attribution: TILE_THEMES.dark.attribution,
      maxZoom: 19,
    }).addTo(map);
    const group = L.layerGroup().addTo(map);

    map.on("click", (ev: L.LeafletMouseEvent) => {
      if (onClickRef.current) {
        onClickRef.current(ev.latlng.lat, ev.latlng.lng);
      }
    });

    mapRef.current = map;
    tileRef.current = tiles;
    layerGroupRef.current = group;

    return () => {
      map.remove();
      mapRef.current = null;
      tileRef.current = null;
      layerGroupRef.current = null;
      fittedRef.current = false;
    };
  }, []);

  // Switch tile theme
  useEffect(() => {
    if (!mapRef.current || !tileRef.current) return;
    tileRef.current.remove();
    tileRef.current = L.tileLayer(TILE_THEMES[theme].url, {
      attribution: TILE_THEMES[theme].attribution,
      maxZoom: 19,
    }).addTo(mapRef.current);
  }, [theme]);

  // Update markers, Places (geofences), live Place preview & breadcrumb trail
  useEffect(() => {
    const map = mapRef.current;
    const group = layerGroupRef.current;
    if (!map || !group) return;

    group.clearLayers();
    const boundsPoints: [number, number][] = [];

    // 1. Draw Places (geofences)
    for (const z of geofences) {
      const color = z.severity === "CRITICAL" ? "#ef4444" : "#10b981";
      L.circle([z.lat, z.lon], {
        radius: z.radius_m,
        color,
        weight: 2,
        opacity: 0.8,
        fillColor: color,
        fillOpacity: 0.14,
      })
        .bindTooltip(
          `Place: ${escapeHtml(z.name)} (${Math.round(z.radius_m)}m)`,
          { direction: "top" },
        )
        .addTo(group);

      // Center place label pin
      const placeIcon = L.divIcon({
        className: "openmeerkat-place-label",
        html: `<div style="white-space:nowrap;padding:2px 7px;border-radius:9999px;background:rgba(15,23,42,0.88);border:1px solid ${color};color:#e2e8f0;font-size:10px;font-weight:600;box-shadow:0 2px 6px rgba(0,0,0,0.4)">📍 ${escapeHtml(z.name)}</div>`,
        iconSize: [0, 0],
        iconAnchor: [0, 0],
      });
      L.marker([z.lat, z.lon], { icon: placeIcon, interactive: false }).addTo(group);

      boundsPoints.push([z.lat, z.lon]);
    }

    // 2. Draw live Place Preview circle while creating a new Place
    if (placePreview) {
      L.circle([placePreview.lat, placePreview.lon], {
        radius: placePreview.radius_m,
        color: "#38bdf8",
        weight: 2,
        dashArray: "6 6",
        fillColor: "#38bdf8",
        fillOpacity: 0.18,
      })
        .bindTooltip(`New Place: ${escapeHtml(placePreview.name || "Place")} (${Math.round(placePreview.radius_m)}m)`)
        .addTo(group);
    }

    // 3. Draw active Breadcrumb Movement Trail
    if (activeTrail && activeTrail.points.length > 0) {
      const latlngs: [number, number][] = activeTrail.points.map((p) => [p.lat, p.lon]);
      if (latlngs.length >= 2) {
        L.polyline(latlngs, {
          color: "#38bdf8",
          weight: 4,
          opacity: 0.85,
          lineJoin: "round",
        }).addTo(group);
      }
      activeTrail.points.forEach((p, idx) => {
        const isFirst = idx === 0;
        const isLast = idx === activeTrail.points.length - 1;
        const mph = formatMph(p.speed_mps);
        const tsLabel = new Date(p.ts).toLocaleString();
        const details = [
          isFirst ? "Start" : isLast ? "Latest" : `Point #${idx + 1}`,
          tsLabel,
          p.zone ? `At ${p.zone}` : null,
          mph,
          p.battery_pct !== undefined ? `Batt ${Math.round(p.battery_pct)}%` : null,
        ]
          .filter(Boolean)
          .join(" · ");

        L.circleMarker([p.lat, p.lon], {
          radius: isFirst || isLast ? 6 : 4,
          color: "#0f172a",
          weight: 2,
          fillColor: isFirst ? "#f59e0b" : isLast ? "#10b981" : "#38bdf8",
          fillOpacity: 1,
        })
          .bindTooltip(escapeHtml(details), { direction: "top" })
          .addTo(group);
      });
    }

    // 4. Draw People & Device markers
    for (const n of nodes) {
      const loc = n.last_location;
      if (!loc || typeof loc.lat !== "number" || typeof loc.lon !== "number") continue;

      const color = statusColor(n.status);
      const isPersonOrMobile = n.device_class === "mobile" || Boolean(n.tracker_id);
      const bg = avatarColorFor(n.node_id);
      const initials = initialsFor(n);
      const battPill =
        n.battery_pct !== undefined && n.battery_pct !== null
          ? `<div style="position:absolute;bottom:-9px;left:50%;transform:translateX(-50%);padding:0 5px;border-radius:9999px;background:#0f172a;border:1px solid ${
              n.battery_pct <= 20 ? "#ef4444" : "#334155"
            };color:#f8fafc;font-size:9px;font-weight:700;line-height:14px;white-space:nowrap">${
              n.battery_charging ? "⚡" : ""
            }${Math.round(n.battery_pct)}%</div>`
          : "";

      const icon = isPersonOrMobile
        ? L.divIcon({
            className: "openmeerkat-person-pin",
            html: `<div style="position:relative;display:flex;align-items:center;justify-content:center;width:40px;height:40px;border-radius:9999px;background:${bg};border:3px solid ${color};box-shadow:0 0 16px ${color}99;color:#ffffff;font-weight:800;font-size:14px;font-family:system-ui,sans-serif;letter-spacing:0.03em">${escapeHtml(
              initials,
            )}${battPill}</div>`,
            iconSize: [40, 40],
            iconAnchor: [20, 20],
            popupAnchor: [0, -22],
          })
        : L.divIcon({
            className: "openmeerkat-map-pin",
            html: `<div style="display:flex;align-items:center;justify-content:center;width:34px;height:34px;border-radius:9999px;background:#0f172a;border:2.5px solid ${color};box-shadow:0 0 14px ${color}80;font-size:15px;">${deviceBadgeGlyph(
              n.device_class,
            )}</div>`,
            iconSize: [34, 34],
            iconAnchor: [17, 17],
            popupAnchor: [0, -18],
          });

      if (loc.accuracy_m && loc.accuracy_m > 0 && loc.accuracy_m <= 25000) {
        L.circle([loc.lat, loc.lon], {
          radius: loc.accuracy_m,
          color,
          weight: 1,
          opacity: 0.3,
          fillColor: color,
          fillOpacity: 0.06,
        }).addTo(group);
      }

      const mph = formatMph(loc.speed_mps);
      const battLine =
        n.battery_pct !== undefined && n.battery_pct !== null
          ? `Batt ${n.battery_pct.toFixed(0)}%${n.battery_charging ? " ⚡" : ""}`
          : null;
      const updatedLine = loc.updated_at
        ? new Date(loc.updated_at).toLocaleString()
        : n.last_seen
          ? new Date(n.last_seen).toLocaleString()
          : "unknown";
      const statsLine = isPersonOrMobile
        ? [loc.zone ? `📍 At ${loc.zone}` : null, mph ? `🚗 ${mph}` : null, battLine]
            .filter(Boolean)
            .join(" · ") || "Mobile tracker"
        : `CPU ${n.cpu_usage_pct.toFixed(0)}% · RAM ${n.ram_usage_pct.toFixed(0)}%${battLine ? ` · ${battLine}` : ""}`;

      const popupHtml = `
        <div style="min-width:210px;font-family:system-ui,sans-serif;color:#0f172a">
          <div style="font-weight:700;font-size:14px;margin-bottom:2px">${escapeHtml(n.hostname)}</div>
          <div style="font-size:12px;color:#475569;margin-bottom:6px">
            Circle: <strong>${escapeHtml(n.client_group)}</strong> · ${escapeHtml(n.platform || n.device_class || "device")} ·
            <strong style="color:${color}">${escapeHtml(n.status)}</strong>
          </div>
          <div style="font-size:12px;font-weight:600;margin-bottom:4px;color:#0f172a">
            ${escapeHtml(statsLine)}
          </div>
          <div style="font-size:11px;color:#64748b;margin-bottom:8px">
            ${loc.lat.toFixed(5)}, ${loc.lon.toFixed(5)}${loc.accuracy_m ? ` (±${Math.round(loc.accuracy_m)}m)` : ""}<br/>
            Updated: ${escapeHtml(updatedLine)}
          </div>
          <a href="/nodes/${encodeURIComponent(n.node_id)}" style="display:inline-block;padding:4px 10px;border-radius:6px;background:#0f172a;color:#fff;font-size:12px;text-decoration:none;font-weight:600">
            Open Details →
          </a>
        </div>
      `;

      L.marker([loc.lat, loc.lon], { icon })
        .bindPopup(popupHtml)
        .addTo(group);

      boundsPoints.push([loc.lat, loc.lon]);
    }

    // Fit map to active breadcrumb trail when newly selected
    if (activeTrail && activeTrail.points.length >= 2) {
      map.fitBounds(
        L.latLngBounds(activeTrail.points.map((p) => [p.lat, p.lon] as [number, number])),
        { padding: [60, 60], maxZoom: 15 },
      );
      fittedRef.current = true;
    } else if (!fittedRef.current && boundsPoints.length > 0) {
      fittedRef.current = true;
      if (boundsPoints.length === 1) {
        map.setView(boundsPoints[0], 13);
      } else {
        map.fitBounds(L.latLngBounds(boundsPoints), { padding: [50, 50], maxZoom: 14 });
      }
    }
  }, [nodes, geofences, activeTrail, placePreview]);

  // Smooth flyTo when user clicks a person, device, or Place in the sidebar
  useEffect(() => {
    if (!focusTarget || !mapRef.current) return;
    mapRef.current.flyTo([focusTarget.lat, focusTarget.lon], focusTarget.zoom ?? 14, {
      duration: 0.7,
    });
  }, [focusTarget]);

  const activeBanner =
    interactionBanner ||
    (pinningDeviceName ? `Click anywhere on the map to pin ${pinningDeviceName}` : null);

  return (
    <div className="relative overflow-hidden rounded-xl border bg-card">
      <div className="absolute right-3 top-3 z-[400] flex items-center gap-1.5 rounded-md border bg-background/90 p-1 text-xs backdrop-blur">
        <button
          type="button"
          onClick={() => setTheme("dark")}
          className={`rounded px-2 py-1 font-medium ${
            theme === "dark" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
          }`}
        >
          Dark
        </button>
        <button
          type="button"
          onClick={() => setTheme("light")}
          className={`rounded px-2 py-1 font-medium ${
            theme === "light" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
          }`}
        >
          Street
        </button>
      </div>

      {activeBanner && (
        <div className="absolute left-1/2 top-3 z-[400] -translate-x-1/2 rounded-full border border-emerald-500/60 bg-background/95 px-4 py-1.5 text-xs font-medium text-emerald-300 shadow-lg backdrop-blur">
          {activeBanner}
        </div>
      )}

      <div
        ref={containerRef}
        className={`w-full ${heightClass} ${activeBanner ? "cursor-crosshair" : ""}`}
      />
    </div>
  );
}
