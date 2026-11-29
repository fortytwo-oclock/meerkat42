"use client";

import { useEffect, useRef, useState } from "react";
import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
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

const OPENFREEMAP_STYLES = {
  light: "https://tiles.openfreemap.org/styles/liberty",
  dark: "https://tiles.openfreemap.org/styles/fiord",
} as const;

const MAP_THEME_STORAGE_KEY = "omk_map_style";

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

/** Build a 64-vertex GeoJSON polygon approximating a circle of `radiusMeters` around (lon, lat). */
function makeCircleRing(lon: number, lat: number, radiusMeters: number, steps = 64): number[][] {
  const coords: number[][] = [];
  const latRad = (lat * Math.PI) / 180;
  const metersPerDegLat = 111_320;
  const metersPerDegLon = Math.max(1e-6, 111_320 * Math.cos(latRad));
  const dLat = radiusMeters / metersPerDegLat;
  const dLon = radiusMeters / metersPerDegLon;
  for (let i = 0; i <= steps; i++) {
    const theta = (i / steps) * 2 * Math.PI;
    coords.push([lon + dLon * Math.cos(theta), lat + dLat * Math.sin(theta)]);
  }
  return coords;
}

const SOURCE_CIRCLES = "omk-circles";
const SOURCE_PREVIEW = "omk-place-preview";
const SOURCE_TRAIL_LINE = "omk-trail-line";
const SOURCE_TRAIL_POINTS = "omk-trail-points";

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
  const mapRef = useRef<maplibregl.Map | null>(null);
  const markersRef = useRef<maplibregl.Marker[]>([]);
  const fittedRef = useRef(false);
  const styleReadyRef = useRef(false);
  const onClickRef = useRef(onMapClick);
  onClickRef.current = onMapClick;

  const [theme, setTheme] = useState<"dark" | "light">(() => {
    if (typeof window !== "undefined") {
      const saved = window.localStorage.getItem(MAP_THEME_STORAGE_KEY);
      if (saved === "dark" || saved === "light") return saved;
    }
    return "light";
  });
  const prevThemeRef = useRef<"dark" | "light">(theme);
  const [mapReadyTick, setMapReadyTick] = useState(0);
  const [styleTick, setStyleTick] = useState(0);

  // Compute initial center if a located node is already available on mount (e.g. /nodes/[id])
  const initialLocRef = useRef<{ lon: number; lat: number } | null>(null);
  if (!initialLocRef.current) {
    const firstLocated = nodes.find(
      (n) =>
        n.last_location &&
        typeof n.last_location.lat === "number" &&
        typeof n.last_location.lon === "number",
    );
    if (firstLocated?.last_location) {
      initialLocRef.current = {
        lon: firstLocated.last_location.lon,
        lat: firstLocated.last_location.lat,
      };
    }
  }

  // Initialize MapLibre GL map once with OpenFreeMap vector tiles
  useEffect(() => {
    const container = containerRef.current;
    if (!container || mapRef.current) return;

    // MapLibre GL v6 loads its Web Worker relative to import.meta.url, which breaks
    // under Next.js webpack chunking unless we point it at the static worker in /public.
    maplibregl.setWorkerUrl("/maplibre-gl-worker.js");

    const initLoc = initialLocRef.current;
    const map = new maplibregl.Map({
      container,
      style: OPENFREEMAP_STYLES[prevThemeRef.current],
      center: initLoc ? [initLoc.lon, initLoc.lat] : [-98.35, 39.5],
      zoom: initLoc ? 14 : 3.6,
      attributionControl: { compact: true },
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-left");

    const markStyleReady = () => {
      styleReadyRef.current = true;
      setStyleTick((t) => t + 1);
    };
    map.on("style.load", markStyleReady);
    map.on("load", () => {
      map.resize();
      markStyleReady();
    });

    map.on("click", (ev) => {
      if (onClickRef.current) {
        onClickRef.current(ev.lngLat.lat, ev.lngLat.lng);
      }
    });

    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver(() => {
        map.resize();
      });
      ro.observe(container);
    }

    mapRef.current = map;
    setMapReadyTick((t) => t + 1);

    return () => {
      ro?.disconnect();
      markersRef.current.forEach((m) => m.remove());
      markersRef.current = [];
      map.remove();
      mapRef.current = null;
      styleReadyRef.current = false;
      fittedRef.current = false;
    };
  }, []);

  // Switch OpenFreeMap vector style when user toggles Street / Dark
  useEffect(() => {
    if (typeof window !== "undefined") {
      window.localStorage.setItem(MAP_THEME_STORAGE_KEY, theme);
    }
    const map = mapRef.current;
    if (!map || prevThemeRef.current === theme) return;
    prevThemeRef.current = theme;
    styleReadyRef.current = false;
    map.setStyle(OPENFREEMAP_STYLES[theme]);
  }, [theme]);

  // 1. Render DOM markers & fit bounds immediately (does NOT depend on vector style load!)
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    markersRef.current.forEach((m) => m.remove());
    markersRef.current = [];

    const boundsCoords: [number, number][] = [];

    // Place center labels
    for (const z of geofences) {
      const color = z.severity === "CRITICAL" ? "#ef4444" : "#10b981";
      const labelEl = document.createElement("div");
      labelEl.style.pointerEvents = "none";
      labelEl.innerHTML = `<div style="white-space:nowrap;padding:2px 8px;border-radius:9999px;background:rgba(15,23,42,0.9);border:1px solid ${color};color:#f8fafc;font-size:10px;font-weight:600;box-shadow:0 2px 6px rgba(0,0,0,0.45)">📍 ${escapeHtml(
        z.name,
      )}</div>`;
      const placeMarker = new maplibregl.Marker({ element: labelEl, anchor: "center" })
        .setLngLat([z.lon, z.lat])
        .addTo(map);
      markersRef.current.push(placeMarker);
      boundsCoords.push([z.lon, z.lat]);
    }

    // People & Device markers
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

      const el = document.createElement("div");
      el.style.cursor = "pointer";
      el.innerHTML = isPersonOrMobile
        ? `<div style="position:relative;display:flex;align-items:center;justify-content:center;width:40px;height:40px;border-radius:9999px;background:${bg};border:3px solid ${color};box-shadow:0 0 16px ${color}99;color:#ffffff;font-weight:800;font-size:14px;font-family:system-ui,sans-serif;letter-spacing:0.03em">${escapeHtml(
            initials,
          )}${battPill}</div>`
        : `<div style="display:flex;align-items:center;justify-content:center;width:34px;height:34px;border-radius:9999px;background:#0f172a;border:2.5px solid ${color};box-shadow:0 0 14px ${color}80;font-size:15px;">${deviceBadgeGlyph(
            n.device_class,
          )}</div>`;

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
          <div style="font-size:12px;color:#334155;margin-bottom:6px">
            Circle: <strong>${escapeHtml(n.client_group)}</strong> · ${escapeHtml(n.platform || n.device_class || "device")} ·
            <strong style="color:${color}">${escapeHtml(n.status)}</strong>
          </div>
          <div style="font-size:12px;font-weight:600;margin-bottom:4px;color:#0f172a">
            ${escapeHtml(statsLine)}
          </div>
          <div style="font-size:11px;color:#475569;margin-bottom:8px">
            ${loc.lat.toFixed(5)}, ${loc.lon.toFixed(5)}${loc.accuracy_m ? ` (±${Math.round(loc.accuracy_m)}m)` : ""}<br/>
            Updated: ${escapeHtml(updatedLine)}
          </div>
          <a href="/nodes/${encodeURIComponent(n.node_id)}" style="display:inline-block;padding:4px 10px;border-radius:6px;background:#0f172a;color:#fff;font-size:12px;text-decoration:none;font-weight:600">
            Open Details →
          </a>
        </div>
      `;

      const popup = new maplibregl.Popup({ offset: 22 }).setHTML(popupHtml);
      const marker = new maplibregl.Marker({ element: el, anchor: "center" })
        .setLngLat([loc.lon, loc.lat])
        .setPopup(popup)
        .addTo(map);
      markersRef.current.push(marker);

      boundsCoords.push([loc.lon, loc.lat]);
    }

    const trailCoords: [number, number][] =
      activeTrail?.points.map((p) => [p.lon, p.lat] as [number, number]) ?? [];

    if (trailCoords.length >= 2) {
      const bounds = new maplibregl.LngLatBounds(trailCoords[0], trailCoords[0]);
      for (const c of trailCoords) bounds.extend(c);
      map.fitBounds(bounds, { padding: 60, maxZoom: 15, duration: 500 });
      fittedRef.current = true;
    } else if (!fittedRef.current && boundsCoords.length > 0) {
      fittedRef.current = true;
      if (boundsCoords.length === 1) {
        map.jumpTo({ center: boundsCoords[0], zoom: 14 });
      } else {
        const bounds = new maplibregl.LngLatBounds(boundsCoords[0], boundsCoords[0]);
        for (const c of boundsCoords) bounds.extend(c);
        map.fitBounds(bounds, { padding: 50, maxZoom: 14, duration: 400 });
      }
    }
  }, [nodes, geofences, activeTrail, mapReadyTick]);

  // 2. Render GeoJSON vector overlays (geofence circles, accuracy rings, preview, trails) once style loads
  useEffect(() => {
    const map = mapRef.current;
    if (!map || (!styleReadyRef.current && !map.isStyleLoaded())) return;

    try {
      const circleFeatures: GeoJSON.Feature<GeoJSON.Polygon>[] = [];
      for (const z of geofences) {
        const color = z.severity === "CRITICAL" ? "#ef4444" : "#10b981";
        circleFeatures.push({
          type: "Feature",
          properties: { color, fillOpacity: 0.16, strokeWidth: 2 },
          geometry: {
            type: "Polygon",
            coordinates: [makeCircleRing(z.lon, z.lat, z.radius_m)],
          },
        });
      }

      for (const n of nodes) {
        const loc = n.last_location;
        if (!loc || typeof loc.lat !== "number" || typeof loc.lon !== "number") continue;
        if (loc.accuracy_m && loc.accuracy_m > 0 && loc.accuracy_m <= 25000) {
          circleFeatures.push({
            type: "Feature",
            properties: { color: statusColor(n.status), fillOpacity: 0.08, strokeWidth: 1 },
            geometry: {
              type: "Polygon",
              coordinates: [makeCircleRing(loc.lon, loc.lat, loc.accuracy_m)],
            },
          });
        }
      }

      const circleCollection: GeoJSON.FeatureCollection = {
        type: "FeatureCollection",
        features: circleFeatures,
      };
      const existingCircles = map.getSource(SOURCE_CIRCLES) as maplibregl.GeoJSONSource | undefined;
      if (existingCircles) {
        existingCircles.setData(circleCollection);
      } else {
        map.addSource(SOURCE_CIRCLES, { type: "geojson", data: circleCollection });
        map.addLayer({
          id: "omk-circles-fill",
          type: "fill",
          source: SOURCE_CIRCLES,
          paint: {
            "fill-color": ["get", "color"],
            "fill-opacity": ["get", "fillOpacity"],
          },
        });
        map.addLayer({
          id: "omk-circles-line",
          type: "line",
          source: SOURCE_CIRCLES,
          paint: {
            "line-color": ["get", "color"],
            "line-width": ["get", "strokeWidth"],
            "line-opacity": 0.85,
          },
        });
      }

      const previewCollection: GeoJSON.FeatureCollection = {
        type: "FeatureCollection",
        features: placePreview
          ? [
              {
                type: "Feature",
                properties: {},
                geometry: {
                  type: "Polygon",
                  coordinates: [
                    makeCircleRing(placePreview.lon, placePreview.lat, placePreview.radius_m),
                  ],
                },
              },
            ]
          : [],
      };
      const existingPreview = map.getSource(SOURCE_PREVIEW) as maplibregl.GeoJSONSource | undefined;
      if (existingPreview) {
        existingPreview.setData(previewCollection);
      } else {
        map.addSource(SOURCE_PREVIEW, { type: "geojson", data: previewCollection });
        map.addLayer({
          id: "omk-preview-fill",
          type: "fill",
          source: SOURCE_PREVIEW,
          paint: { "fill-color": "#38bdf8", "fill-opacity": 0.18 },
        });
        map.addLayer({
          id: "omk-preview-line",
          type: "line",
          source: SOURCE_PREVIEW,
          paint: {
            "line-color": "#38bdf8",
            "line-width": 2,
            "line-dasharray": [4, 4],
          },
        });
      }

      const trailCoords: [number, number][] =
        activeTrail?.points.map((p) => [p.lon, p.lat] as [number, number]) ?? [];
      const trailLineCollection: GeoJSON.FeatureCollection = {
        type: "FeatureCollection",
        features:
          trailCoords.length >= 2
            ? [
                {
                  type: "Feature",
                  properties: {},
                  geometry: { type: "LineString", coordinates: trailCoords },
                },
              ]
            : [],
      };
      const existingLine = map.getSource(SOURCE_TRAIL_LINE) as maplibregl.GeoJSONSource | undefined;
      if (existingLine) {
        existingLine.setData(trailLineCollection);
      } else {
        map.addSource(SOURCE_TRAIL_LINE, { type: "geojson", data: trailLineCollection });
        map.addLayer({
          id: "omk-trail-line-layer",
          type: "line",
          source: SOURCE_TRAIL_LINE,
          layout: { "line-join": "round", "line-cap": "round" },
          paint: { "line-color": "#38bdf8", "line-width": 4, "line-opacity": 0.88 },
        });
      }

      const trailPointFeatures: GeoJSON.Feature<GeoJSON.Point>[] =
        activeTrail?.points.map((p, idx) => {
          const isFirst = idx === 0;
          const isLast = idx === activeTrail.points.length - 1;
          return {
            type: "Feature",
            properties: {
              color: isFirst ? "#f59e0b" : isLast ? "#10b981" : "#38bdf8",
              radius: isFirst || isLast ? 6 : 4,
            },
            geometry: { type: "Point", coordinates: [p.lon, p.lat] },
          };
        }) ?? [];
      const trailPointsCollection: GeoJSON.FeatureCollection = {
        type: "FeatureCollection",
        features: trailPointFeatures,
      };
      const existingPoints = map.getSource(SOURCE_TRAIL_POINTS) as
        | maplibregl.GeoJSONSource
        | undefined;
      if (existingPoints) {
        existingPoints.setData(trailPointsCollection);
      } else {
        map.addSource(SOURCE_TRAIL_POINTS, { type: "geojson", data: trailPointsCollection });
        map.addLayer({
          id: "omk-trail-points-layer",
          type: "circle",
          source: SOURCE_TRAIL_POINTS,
          paint: {
            "circle-radius": ["get", "radius"],
            "circle-color": ["get", "color"],
            "circle-stroke-width": 2,
            "circle-stroke-color": "#0f172a",
          },
        });
      }
    } catch {
      // Style may still be transitioning during Dark/Street toggle; style.load will re-run cleanly.
    }
  }, [nodes, geofences, activeTrail, placePreview, styleTick]);

  // Smooth flyTo when user clicks a person, device, or Place in the sidebar
  useEffect(() => {
    if (!focusTarget || !mapRef.current) return;
    mapRef.current.flyTo({
      center: [focusTarget.lon, focusTarget.lat],
      zoom: focusTarget.zoom ?? 14,
      duration: 700,
    });
  }, [focusTarget]);

  const activeBanner =
    interactionBanner ||
    (pinningDeviceName ? `Click anywhere on the map to pin ${pinningDeviceName}` : null);

  return (
    <div className="relative overflow-hidden rounded-xl border bg-card">
      <div className="absolute right-3 top-3 z-10 flex items-center gap-1.5 rounded-md border bg-background/90 p-1 text-xs backdrop-blur">
        <button
          type="button"
          onClick={() => setTheme("light")}
          className={`rounded px-2 py-1 font-medium ${
            theme === "light"
              ? "bg-primary text-primary-foreground"
              : "text-muted-foreground hover:text-foreground"
          }`}
        >
          Street
        </button>
        <button
          type="button"
          onClick={() => setTheme("dark")}
          className={`rounded px-2 py-1 font-medium ${
            theme === "dark"
              ? "bg-primary text-primary-foreground"
              : "text-muted-foreground hover:text-foreground"
          }`}
        >
          Dark
        </button>
      </div>

      {activeBanner && (
        <div className="absolute left-1/2 top-3 z-10 -translate-x-1/2 rounded-full border border-emerald-500/60 bg-background/95 px-4 py-1.5 text-xs font-medium text-emerald-300 shadow-lg backdrop-blur">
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
