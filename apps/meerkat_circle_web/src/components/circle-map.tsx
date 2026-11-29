"use client";

import { useEffect, useRef, useState } from "react";
import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { Moon, Sun } from "lucide-react";
import type {
  BreadcrumbPoint,
  CircleMemberItem,
  CirclePlace,
} from "@/lib/circle-api";

const OPENFREEMAP_STYLES = {
  liberty: "https://tiles.openfreemap.org/styles/liberty",
  fiord: "https://tiles.openfreemap.org/styles/fiord",
} as const;

type MapStyleKey = keyof typeof OPENFREEMAP_STYLES;

const STYLE_STORAGE_KEY = "meerkat_circle_map_style";

export interface ActiveTrailOverlay {
  memberId: string;
  displayName: string;
  color: string;
  points: BreadcrumbPoint[];
}

export interface PlaceDraftPreview {
  name: string;
  lat: number;
  lon: number;
  radius_m: number;
}

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatMph(speedMps?: number | null): string | null {
  if (typeof speedMps !== "number" || speedMps < 0.9) return null;
  return `${Math.round(speedMps * 2.23694)} mph`;
}

function relativeTime(iso?: string | null): string {
  if (!iso) return "never";
  const diffSec = Math.max(
    0,
    Math.round((Date.now() - new Date(iso).getTime()) / 1000),
  );
  if (diffSec < 45) return "just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return `${Math.floor(diffSec / 86400)}d ago`;
}

function makeCircleRing(
  lon: number,
  lat: number,
  radiusMeters: number,
  steps = 64,
): number[][] {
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

const SOURCE_PLACES = "mc-places";
const SOURCE_PLACE_LABELS = "mc-place-labels";
const SOURCE_DRAFT = "mc-place-draft";
const SOURCE_TRAIL_LINE = "mc-trail-line";
const SOURCE_TRAIL_DOTS = "mc-trail-dots";

export function CircleMap({
  members,
  places,
  focusTarget,
  activeTrail,
  placeDraft,
  pickingPlace,
  onMapClick,
  onSelectMember,
}: {
  members: CircleMemberItem[];
  places: CirclePlace[];
  focusTarget: { lat: number; lon: number; zoom?: number; seq: number } | null;
  activeTrail: ActiveTrailOverlay | null;
  placeDraft: PlaceDraftPreview | null;
  pickingPlace: boolean;
  onMapClick?: (lat: number, lon: number) => void;
  onSelectMember?: (memberId: string) => void;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const markersRef = useRef<maplibregl.Marker[]>([]);
  const fittedRef = useRef(false);
  const styleReadyRef = useRef(false);
  const onClickRef = useRef(onMapClick);
  const onSelectRef = useRef(onSelectMember);
  onClickRef.current = onMapClick;
  onSelectRef.current = onSelectMember;

  const [mapStyle, setMapStyle] = useState<MapStyleKey>(() => {
    if (typeof window !== "undefined") {
      const saved = window.localStorage.getItem(STYLE_STORAGE_KEY);
      if (saved === "liberty" || saved === "fiord") return saved;
    }
    return "fiord";
  });
  const prevStyleRef = useRef<MapStyleKey>(mapStyle);
  const [mapTick, setMapTick] = useState(0);
  const [styleTick, setStyleTick] = useState(0);

  // Initialize MapLibre GL once using OpenFreeMap vector tiles
  useEffect(() => {
    const container = containerRef.current;
    if (!container || mapRef.current) return;

    maplibregl.setWorkerUrl("/maplibre-gl-worker.js");

    const map = new maplibregl.Map({
      container,
      style: OPENFREEMAP_STYLES[prevStyleRef.current],
      center: [-98.35, 39.5],
      zoom: 3.6,
      attributionControl: { compact: true },
    });
    map.addControl(
      new maplibregl.NavigationControl({ showCompass: false }),
      "bottom-right",
    );

    const onStyleReady = () => {
      styleReadyRef.current = true;
      setStyleTick((t) => t + 1);
    };
    map.on("style.load", onStyleReady);
    map.on("load", () => {
      map.resize();
      onStyleReady();
    });

    map.on("click", (ev) => {
      if (onClickRef.current) {
        onClickRef.current(ev.lngLat.lat, ev.lngLat.lng);
      }
    });

    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver(() => map.resize());
      ro.observe(container);
    }

    mapRef.current = map;
    setMapTick((t) => t + 1);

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

  // Switch between OpenFreeMap Liberty (Daylight) and Fiord (Dark)
  useEffect(() => {
    if (typeof window !== "undefined") {
      window.localStorage.setItem(STYLE_STORAGE_KEY, mapStyle);
    }
    const map = mapRef.current;
    if (!map || prevStyleRef.current === mapStyle) return;
    prevStyleRef.current = mapStyle;
    styleReadyRef.current = false;
    map.setStyle(OPENFREEMAP_STYLES[mapStyle]);
  }, [mapStyle]);

  // Update cursor during Place pin-picking
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.getCanvas().style.cursor = pickingPlace ? "crosshair" : "";
  }, [pickingPlace, mapTick]);

  // Render member avatar DOM markers
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    markersRef.current.forEach((m) => m.remove());
    markersRef.current = [];

    const bounds = new maplibregl.LngLatBounds();
    let count = 0;

    for (const m of members) {
      if (!m.location || typeof m.location.lat !== "number" || typeof m.location.lon !== "number") {
        continue;
      }
      const { lat, lon } = m.location;
      bounds.extend([lon, lat]);
      count += 1;

      const dotColor =
        m.status === "ONLINE"
          ? "#10b981"
          : m.status === "STALE"
            ? "#f59e0b"
            : "#94a3b8";
      const mph = formatMph(m.location.speed_mps);
      const pillText = m.location.zone
        ? `📍 ${m.location.zone}`
        : mph
          ? `🚗 ${mph}`
          : m.display_name.split(" ")[0];

      const el = document.createElement("button");
      el.type = "button";
      el.className = "group relative flex flex-col items-center focus:outline-none";
      el.style.cursor = "pointer";
      el.innerHTML = `
        <div style="
          position:relative;
          width:44px;height:44px;
          border-radius:9999px;
          background:${escapeHtml(m.avatar_color)};
          border:3px solid #ffffff;
          box-shadow:0 8px 20px rgba(0,0,0,0.45);
          display:flex;align-items:center;justify-content:center;
          color:#ffffff;font-weight:700;font-size:14px;letter-spacing:0.02em;
          transition:transform 160ms ease;
        ">
          ${escapeHtml(m.initials)}
          <span style="
            position:absolute;bottom:-2px;right:-2px;
            width:13px;height:13px;border-radius:9999px;
            background:${dotColor};border:2px solid #070b14;
          "></span>
          ${
            typeof m.battery_pct === "number"
              ? `<span style="
                  position:absolute;top:-7px;right:-10px;
                  padding:1px 5px;border-radius:9999px;
                  background:#0f172a;color:${m.battery_pct <= 20 ? "#f87171" : "#e2e8f0"};
                  border:1px solid #334155;font-size:9px;font-weight:700;
                ">${Math.round(m.battery_pct)}%${m.battery_charging ? "⚡" : ""}</span>`
              : ""
          }
        </div>
        <div style="
          margin-top:4px;
          padding:2px 8px;
          border-radius:9999px;
          background:rgba(13,19,33,0.92);
          border:1px solid rgba(71,85,105,0.75);
          color:#f8fafc;
          font-size:11px;font-weight:600;
          white-space:nowrap;
          box-shadow:0 4px 12px rgba(0,0,0,0.35);
        ">
          ${escapeHtml(pillText)}
        </div>
      `;

      const friendlyStatus =
        m.status === "ONLINE"
          ? "Live"
          : m.status === "STALE"
            ? "Recent"
            : "Waiting";

      const popupHtml = `
        <div style="min-width:190px;font-family:Inter,system-ui,sans-serif;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px;">
            <strong style="font-size:13px;color:#f8fafc;">${escapeHtml(m.display_name)}</strong>
            <span style="font-size:11px;font-weight:700;color:${dotColor};">${escapeHtml(friendlyStatus)}</span>
          </div>
          ${
            m.location.zone
              ? `<div style="font-size:12px;color:#34d399;margin-bottom:3px;">At ${escapeHtml(m.location.zone)}</div>`
              : ""
          }
          <div style="font-size:11px;color:#94a3b8;">
            Updated ${escapeHtml(relativeTime(m.location.updated_at || m.last_seen))}
            ${mph ? ` · ${escapeHtml(mph)}` : ""}
            ${typeof m.battery_pct === "number" ? ` · Battery ${Math.round(m.battery_pct)}%` : ""}
          </div>
        </div>
      `;

      const popup = new maplibregl.Popup({ offset: 28, closeButton: false }).setHTML(popupHtml);
      const marker = new maplibregl.Marker({ element: el, anchor: "bottom" })
        .setLngLat([lon, lat])
        .setPopup(popup)
        .addTo(map);

      el.addEventListener("click", (e) => {
        e.stopPropagation();
        if (onSelectRef.current) onSelectRef.current(m.id);
      });

      markersRef.current.push(marker);
    }

    // Fit map cleanly on first load when members or places exist
    if (!fittedRef.current) {
      for (const p of places) {
        bounds.extend([p.lon, p.lat]);
        count += 1;
      }
      if (count === 1) {
        const c = bounds.getCenter();
        map.jumpTo({ center: [c.lng, c.lat], zoom: 14 });
        fittedRef.current = true;
      } else if (count > 1) {
        map.fitBounds(bounds, { padding: 80, maxZoom: 15, duration: 500 });
        fittedRef.current = true;
      }
    }
  }, [members, places, mapTick]);

  // Render Places geofences, Place draft preview, and Breadcrumb trails
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReadyRef.current || !map.isStyleLoaded()) return;

    // 1. Places geofence circles + labels
    const placeFeatures = places.map((p) => ({
      type: "Feature" as const,
      properties: { id: p.id, name: p.name },
      geometry: {
        type: "Polygon" as const,
        coordinates: [makeCircleRing(p.lon, p.lat, p.radius_m)],
      },
    }));
    const placeLabelFeatures = places.map((p) => ({
      type: "Feature" as const,
      properties: { name: p.name },
      geometry: { type: "Point" as const, coordinates: [p.lon, p.lat] },
    }));

    const placeFc = { type: "FeatureCollection" as const, features: placeFeatures };
    const placeLabelFc = { type: "FeatureCollection" as const, features: placeLabelFeatures };

    const existingPlaces = map.getSource(SOURCE_PLACES) as maplibregl.GeoJSONSource | undefined;
    if (existingPlaces) {
      existingPlaces.setData(placeFc);
    } else {
      map.addSource(SOURCE_PLACES, { type: "geojson", data: placeFc });
      map.addLayer({
        id: "mc-places-fill",
        type: "fill",
        source: SOURCE_PLACES,
        paint: { "fill-color": "#10b981", "fill-opacity": 0.14 },
      });
      map.addLayer({
        id: "mc-places-stroke",
        type: "line",
        source: SOURCE_PLACES,
        paint: {
          "line-color": "#10b981",
          "line-width": 2,
          "line-dasharray": [3, 2],
        },
      });
    }

    const existingLabels = map.getSource(SOURCE_PLACE_LABELS) as maplibregl.GeoJSONSource | undefined;
    if (existingLabels) {
      existingLabels.setData(placeLabelFc);
    } else {
      map.addSource(SOURCE_PLACE_LABELS, { type: "geojson", data: placeLabelFc });
      map.addLayer({
        id: "mc-places-label",
        type: "symbol",
        source: SOURCE_PLACE_LABELS,
        layout: {
          "text-field": ["get", "name"],
          "text-size": 12,
          "text-offset": [0, 0],
          "text-anchor": "center",
        },
        paint: {
          "text-color": mapStyle === "fiord" ? "#a7f3d0" : "#065f46",
          "text-halo-color": mapStyle === "fiord" ? "#070b14" : "#ffffff",
          "text-halo-width": 1.5,
        },
      });
    }

    // 2. Draft Place preview circle
    const draftFc = {
      type: "FeatureCollection" as const,
      features: placeDraft
        ? [
            {
              type: "Feature" as const,
              properties: { name: placeDraft.name || "New Place" },
              geometry: {
                type: "Polygon" as const,
                coordinates: [
                  makeCircleRing(placeDraft.lon, placeDraft.lat, placeDraft.radius_m),
                ],
              },
            },
          ]
        : [],
    };
    const existingDraft = map.getSource(SOURCE_DRAFT) as maplibregl.GeoJSONSource | undefined;
    if (existingDraft) {
      existingDraft.setData(draftFc);
    } else {
      map.addSource(SOURCE_DRAFT, { type: "geojson", data: draftFc });
      map.addLayer({
        id: "mc-draft-fill",
        type: "fill",
        source: SOURCE_DRAFT,
        paint: { "fill-color": "#38bdf8", "fill-opacity": 0.22 },
      });
      map.addLayer({
        id: "mc-draft-stroke",
        type: "line",
        source: SOURCE_DRAFT,
        paint: { "line-color": "#38bdf8", "line-width": 2.5 },
      });
    }

    // 3. Breadcrumb trail polyline + dots
    const trailPts = activeTrail?.points || [];
    const trailLineFc = {
      type: "FeatureCollection" as const,
      features:
        trailPts.length >= 2
          ? [
              {
                type: "Feature" as const,
                properties: {},
                geometry: {
                  type: "LineString" as const,
                  coordinates: trailPts.map((pt) => [pt.lon, pt.lat]),
                },
              },
            ]
          : [],
    };
    const trailDotsFc = {
      type: "FeatureCollection" as const,
      features: trailPts.map((pt, idx) => ({
        type: "Feature" as const,
        properties: { ts: pt.ts, idx },
        geometry: { type: "Point" as const, coordinates: [pt.lon, pt.lat] },
      })),
    };

    const trailColor = activeTrail?.color || "#38bdf8";
    const existingLine = map.getSource(SOURCE_TRAIL_LINE) as maplibregl.GeoJSONSource | undefined;
    if (existingLine) {
      existingLine.setData(trailLineFc);
      if (map.getLayer("mc-trail-line-layer")) {
        map.setPaintProperty("mc-trail-line-layer", "line-color", trailColor);
      }
    } else {
      map.addSource(SOURCE_TRAIL_LINE, { type: "geojson", data: trailLineFc });
      map.addLayer({
        id: "mc-trail-line-layer",
        type: "line",
        source: SOURCE_TRAIL_LINE,
        layout: { "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": trailColor,
          "line-width": 4,
          "line-opacity": 0.85,
        },
      });
    }

    const existingDots = map.getSource(SOURCE_TRAIL_DOTS) as maplibregl.GeoJSONSource | undefined;
    if (existingDots) {
      existingDots.setData(trailDotsFc);
      if (map.getLayer("mc-trail-dots-layer")) {
        map.setPaintProperty("mc-trail-dots-layer", "circle-color", trailColor);
      }
    } else {
      map.addSource(SOURCE_TRAIL_DOTS, { type: "geojson", data: trailDotsFc });
      map.addLayer({
        id: "mc-trail-dots-layer",
        type: "circle",
        source: SOURCE_TRAIL_DOTS,
        paint: {
          "circle-radius": 4.5,
          "circle-color": trailColor,
          "circle-stroke-color": "#ffffff",
          "circle-stroke-width": 1.5,
        },
      });
    }
  }, [places, placeDraft, activeTrail, styleTick, mapStyle]);

  // Smooth flyTo on focusTarget changes
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !focusTarget) return;
    map.flyTo({
      center: [focusTarget.lon, focusTarget.lat],
      zoom: focusTarget.zoom ?? 15,
      duration: 750,
    });
  }, [focusTarget]);

  return (
    <div className="relative h-full w-full overflow-hidden bg-[#090e1a]">
      <div ref={containerRef} className="h-full w-full" />

      {/* Floating OpenFreeMap style toggle (Day Map / Night Map) */}
      <div className="pointer-events-auto absolute right-4 top-4 z-10 flex items-center gap-1 rounded-full border border-slate-700/80 bg-[#0d1321]/90 p-1 shadow-xl backdrop-blur">
        <button
          type="button"
          onClick={() => setMapStyle("liberty")}
          className={`flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-semibold transition ${
            mapStyle === "liberty"
              ? "bg-emerald-500 text-slate-950 shadow"
              : "text-slate-300 hover:text-white"
          }`}
          title="Daylight Street Map"
        >
          <Sun className="h-3.5 w-3.5" />
          Day Map
        </button>
        <button
          type="button"
          onClick={() => setMapStyle("fiord")}
          className={`flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-semibold transition ${
            mapStyle === "fiord"
              ? "bg-emerald-500 text-slate-950 shadow"
              : "text-slate-300 hover:text-white"
          }`}
          title="Dark Night Map"
        >
          <Moon className="h-3.5 w-3.5" />
          Night Map
        </button>
      </div>

      {/* Picking Place banner */}
      {pickingPlace && (
        <div className="pointer-events-none absolute left-1/2 top-4 z-10 -translate-x-1/2 rounded-full border border-sky-400/50 bg-sky-950/90 px-4 py-2 text-xs font-semibold text-sky-100 shadow-xl backdrop-blur">
          Tap anywhere on the map to choose this Place
        </div>
      )}
    </div>
  );
}
