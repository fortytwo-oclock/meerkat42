"use client";

import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import type { NodeSummary } from "@/lib/api";

export interface GeofenceOverlay {
  id: string;
  name: string;
  lat: number;
  lon: number;
  radius_m: number;
  severity: string;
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

export function FleetGeoMap({
  nodes,
  geofences = [],
  focusTarget,
  pinningDeviceName,
  onMapClick,
  heightClass = "h-[540px]",
}: {
  nodes: NodeSummary[];
  geofences?: GeofenceOverlay[];
  focusTarget?: { lat: number; lon: number; zoom?: number; seq: number } | null;
  pinningDeviceName?: string | null;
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

  // Update markers & geofences whenever data changes
  useEffect(() => {
    const map = mapRef.current;
    const group = layerGroupRef.current;
    if (!map || !group) return;

    group.clearLayers();
    const boundsPoints: [number, number][] = [];

    // Draw geofences first so device markers sit above them
    for (const z of geofences) {
      const color = z.severity === "CRITICAL" ? "#ef4444" : "#10b981";
      L.circle([z.lat, z.lon], {
        radius: z.radius_m,
        color,
        weight: 2,
        opacity: 0.75,
        fillColor: color,
        fillOpacity: 0.14,
      })
        .bindTooltip(`Geofence: ${escapeHtml(z.name)} (${z.radius_m}m)`, {
          direction: "top",
        })
        .addTo(group);
      boundsPoints.push([z.lat, z.lon]);
    }

    // Draw device markers
    for (const n of nodes) {
      const loc = n.last_location;
      if (!loc || typeof loc.lat !== "number" || typeof loc.lon !== "number") continue;

      const color = statusColor(n.status);
      const glyph = deviceBadgeGlyph(n.device_class);
      const icon = L.divIcon({
        className: "openmeerkat-map-pin",
        html: `<div style="display:flex;align-items:center;justify-content:center;width:34px;height:34px;border-radius:9999px;background:#0f172a;border:2.5px solid ${color};box-shadow:0 0 14px ${color}80;font-size:15px;">${glyph}</div>`,
        iconSize: [34, 34],
        iconAnchor: [17, 17],
        popupAnchor: [0, -18],
      });

      if (loc.accuracy_m && loc.accuracy_m > 0 && loc.accuracy_m <= 25000) {
        L.circle([loc.lat, loc.lon], {
          radius: loc.accuracy_m,
          color,
          weight: 1,
          opacity: 0.35,
          fillColor: color,
          fillOpacity: 0.08,
        }).addTo(group);
      }

      const battLine =
        n.battery_pct !== undefined && n.battery_pct !== null
          ? ` · Batt ${n.battery_pct.toFixed(0)}%`
          : "";
      const updatedLine = loc.updated_at
        ? new Date(loc.updated_at).toLocaleString()
        : n.last_seen
          ? new Date(n.last_seen).toLocaleString()
          : "unknown";

      const popupHtml = `
        <div style="min-width:200px;font-family:system-ui,sans-serif;color:#0f172a">
          <div style="font-weight:700;font-size:14px;margin-bottom:2px">${escapeHtml(n.hostname)}</div>
          <div style="font-size:12px;color:#475569;margin-bottom:6px">
            ${escapeHtml(n.client_group)} · ${escapeHtml(n.platform || n.device_class || "device")} ·
            <strong style="color:${color}">${escapeHtml(n.status)}</strong>
          </div>
          <div style="font-size:12px;margin-bottom:4px">
            CPU ${n.cpu_usage_pct.toFixed(0)}% · RAM ${n.ram_usage_pct.toFixed(0)}%${battLine}
          </div>
          <div style="font-size:11px;color:#64748b;margin-bottom:8px">
            ${loc.zone ? `${escapeHtml(loc.zone)} · ` : ""}${loc.lat.toFixed(5)}, ${loc.lon.toFixed(5)}<br/>
            Updated: ${escapeHtml(updatedLine)}
          </div>
          <a href="/nodes/${encodeURIComponent(n.node_id)}" style="display:inline-block;padding:4px 10px;border-radius:6px;background:#0f172a;color:#fff;font-size:12px;text-decoration:none;font-weight:600">
            Open Device →
          </a>
        </div>
      `;

      L.marker([loc.lat, loc.lon], { icon })
        .bindPopup(popupHtml)
        .addTo(group);

      boundsPoints.push([loc.lat, loc.lon]);
    }

    // Auto-fit once on initial load when points exist
    if (!fittedRef.current && boundsPoints.length > 0) {
      fittedRef.current = true;
      if (boundsPoints.length === 1) {
        map.setView(boundsPoints[0], 13);
      } else {
        map.fitBounds(L.latLngBounds(boundsPoints), { padding: [50, 50], maxZoom: 14 });
      }
    }
  }, [nodes, geofences]);

  // Smooth flyTo when user clicks a device or geofence in the sidebar
  useEffect(() => {
    if (!focusTarget || !mapRef.current) return;
    mapRef.current.flyTo([focusTarget.lat, focusTarget.lon], focusTarget.zoom ?? 14, {
      duration: 0.7,
    });
  }, [focusTarget]);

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

      {pinningDeviceName && (
        <div className="absolute left-1/2 top-3 z-[400] -translate-x-1/2 rounded-full border border-emerald-500/60 bg-background/95 px-4 py-1.5 text-xs font-medium text-emerald-400 shadow-lg backdrop-blur">
          Click anywhere on the map to pin <strong>{pinningDeviceName}</strong>
        </div>
      )}

      <div
        ref={containerRef}
        className={`w-full ${heightClass} ${pinningDeviceName ? "cursor-crosshair" : ""}`}
      />
    </div>
  );
}
