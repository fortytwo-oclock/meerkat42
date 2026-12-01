import 'dart:convert';
import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:webview_flutter/webview_flutter.dart';

import '../core/circle_models.dart';
import 'circle_map_canvas.dart';

/// Interactive OpenFreeMap + MapLibre GL (`liberty` daylight / `fiord` dark)
/// map widget for iOS & Android using native WKWebView/Android WebView.
/// Falls back cleanly to [CircleMapCanvas] on desktop platforms and widget tests.
class OpenFreeMapView extends StatefulWidget {
  const OpenFreeMapView({
    super.key,
    required this.members,
    required this.places,
    required this.trailPoints,
    required this.mapStyle,
    required this.onToggleStyle,
    this.focusLat,
    this.focusLon,
    this.focusSeq = 0,
    this.onSelectMember,
  });

  final List<CircleMember> members;
  final List<CirclePlace> places;
  final List<BreadcrumbPoint> trailPoints;
  final String mapStyle; // 'liberty' | 'fiord'
  final VoidCallback onToggleStyle;
  final double? focusLat;
  final double? focusLon;
  final int focusSeq;
  final void Function(CircleMember member)? onSelectMember;

  @override
  State<OpenFreeMapView> createState() => _OpenFreeMapViewState();
}

class _OpenFreeMapViewState extends State<OpenFreeMapView> {
  WebViewController? _controller;
  bool _ready = false;
  int _lastFocusSeq = 0;

  bool get _useWebView {
    if (!Platform.isIOS && !Platform.isAndroid && !Platform.isMacOS) {
      return false;
    }
    // Flutter widget tests run on Linux/macOS host; keep guard safe if platform overridden
    return WebViewPlatform.instance != null;
  }

  @override
  void initState() {
    super.initState();
    if (_useWebView) {
      final ctrl = WebViewController()
        ..setJavaScriptMode(JavaScriptMode.unrestricted);
      if (!Platform.isMacOS) {
        ctrl.setBackgroundColor(const Color(0xFF0A1222));
      }
      ctrl
        ..addJavaScriptChannel(
          'MeerkatMapChannel',
          onMessageReceived: (JavaScriptMessage msg) {
            final id = msg.message.trim();
            if (id.isEmpty) return;
            for (final m in widget.members) {
              if (m.id == id) {
                widget.onSelectMember?.call(m);
                break;
              }
            }
          },
        )
        ..setNavigationDelegate(
          NavigationDelegate(
            onPageFinished: (_) {
              _ready = true;
              _pushStateToMap();
            },
          ),
        )
        ..loadHtmlString(_buildMapLibreHtml(widget.mapStyle));
      _controller = ctrl;
    }
  }

  @override
  void didUpdateWidget(covariant OpenFreeMapView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (_controller != null && _ready) {
      if (oldWidget.mapStyle != widget.mapStyle) {
        _controller!.runJavaScript(
          'window.setMapStyle && window.setMapStyle(${jsonEncode(widget.mapStyle)});',
        );
      }
      _pushStateToMap();
      if (widget.focusSeq != _lastFocusSeq &&
          widget.focusLat != null &&
          widget.focusLon != null) {
        _lastFocusSeq = widget.focusSeq;
        _controller!.runJavaScript(
          'window.flyToTarget && window.flyToTarget(${widget.focusLat}, ${widget.focusLon});',
        );
      }
    }
  }

  void _pushStateToMap() {
    final ctrl = _controller;
    if (ctrl == null || !_ready) return;
    final payload = {
      'members': [
        for (final m in widget.members)
          if (m.location != null)
            {
              'id': m.id,
              'name': m.displayName,
              'initials': m.initials,
              'color': m.avatarColor,
              'status': m.status,
              'battery': m.batteryPct,
              'charging': m.batteryCharging == true,
              'lat': m.location!.lat,
              'lon': m.location!.lon,
              'zone': m.location!.zone,
              'mph': m.location!.speedMph,
            },
      ],
      'places': [
        for (final p in widget.places)
          {
            'id': p.id,
            'name': p.name,
            'lat': p.lat,
            'lon': p.lon,
            'radius_m': p.radiusM,
          },
      ],
      'trail': [
        for (final pt in widget.trailPoints)
          {'lat': pt.lat, 'lon': pt.lon, 'ts': pt.ts},
      ],
    };
    ctrl.runJavaScript(
      'window.updateCircleData && window.updateCircleData(${jsonEncode(payload)});',
    );
  }

  @override
  Widget build(BuildContext context) {
    final ctrl = _controller;
    if (ctrl == null) {
      return CircleMapCanvas(
        members: widget.members,
        places: widget.places,
        trailPoints: widget.trailPoints,
        mapStyle: widget.mapStyle,
        onToggleStyle: widget.onToggleStyle,
        onSelectMember: widget.onSelectMember,
      );
    }

    final isDark = widget.mapStyle != 'liberty';
    return ClipRRect(
      borderRadius: BorderRadius.circular(18),
      child: Stack(
        children: [
          Positioned.fill(child: WebViewWidget(controller: ctrl)),
          Positioned(
            top: 12,
            right: 12,
            child: Material(
              color: isDark
                  ? const Color(0xE60D1321)
                  : const Color(0xE6FFFFFF),
              borderRadius: BorderRadius.circular(999),
              elevation: 4,
              child: InkWell(
                borderRadius: BorderRadius.circular(999),
                onTap: widget.onToggleStyle,
                child: Padding(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        isDark ? Icons.dark_mode : Icons.light_mode,
                        size: 15,
                        color: const Color(0xFF10B981),
                      ),
                      const SizedBox(width: 6),
                      Text(
                        isDark ? 'Night Map' : 'Day Map',
                        style: TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                          color: isDark ? Colors.white : const Color(0xFF0F172A),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

String _buildMapLibreHtml(String initialStyle) {
  final styleUrl = initialStyle == 'liberty'
      ? kOpenFreeMapLibertyStyle
      : kOpenFreeMapFiordStyle;
  return '''
<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no" />
  <link href="https://unpkg.com/maplibre-gl@5.6.0/dist/maplibre-gl.css" rel="stylesheet" />
  <script src="https://unpkg.com/maplibre-gl@5.6.0/dist/maplibre-gl.js"></script>
  <style>
    html, body, #map { margin: 0; padding: 0; width: 100%; height: 100%; background: #0a1222; overflow: hidden; }
    .pin-wrap { display:flex; flex-direction:column; align-items:center; cursor:pointer; }
    .pin-circle {
      position:relative; width:42px; height:42px; border-radius:9999px;
      border:3px solid #fff; box-shadow:0 6px 16px rgba(0,0,0,0.45);
      display:flex; align-items:center; justify-content:center;
      color:#fff; font:700 13px -apple-system,BlinkMacSystemFont,sans-serif;
    }
    .pin-dot {
      position:absolute; bottom:-2px; right:-2px; width:12px; height:12px;
      border-radius:9999px; border:2px solid #070b14;
    }
    .pin-batt {
      position:absolute; top:-7px; right:-10px; padding:1px 5px; border-radius:9999px;
      background:#0f172a; border:1px solid #334155; font:700 9px -apple-system,sans-serif; color:#e2e8f0;
    }
    .pin-pill {
      margin-top:3px; padding:2px 8px; border-radius:9999px;
      background:rgba(13,19,33,0.92); border:1px solid rgba(71,85,105,0.75);
      color:#f8fafc; font:600 11px -apple-system,sans-serif; white-space:nowrap;
    }
  </style>
</head>
<body>
  <div id="map"></div>
  <script>
    const STYLES = {
      liberty: "$kOpenFreeMapLibertyStyle",
      fiord: "$kOpenFreeMapFiordStyle"
    };
    const map = new maplibregl.Map({
      container: "map",
      style: "$styleUrl",
      center: [-98.35, 39.5],
      zoom: 3.5,
      attributionControl: { compact: true }
    });

    let markers = [];
    let fitted = false;
    let lastData = null;

    function makeCircleRing(lon, lat, radiusM) {
      const coords = [];
      const dLat = radiusM / 111320;
      const dLon = radiusM / Math.max(1e-6, 111320 * Math.cos(lat * Math.PI / 180));
      for (let i = 0; i <= 48; i++) {
        const t = (i / 48) * Math.PI * 2;
        coords.push([lon + dLon * Math.cos(t), lat + dLat * Math.sin(t)]);
      }
      return coords;
    }

    function renderOverlays(data) {
      if (!data || !map.isStyleLoaded()) return;
      const placeFc = {
        type: "FeatureCollection",
        features: (data.places || []).map(p => ({
          type: "Feature",
          properties: { name: p.name },
          geometry: { type: "Polygon", coordinates: [makeCircleRing(p.lon, p.lat, p.radius_m || 200)] }
        }))
      };
      if (map.getSource("mc-places")) {
        map.getSource("mc-places").setData(placeFc);
      } else {
        map.addSource("mc-places", { type: "geojson", data: placeFc });
        map.addLayer({ id: "mc-places-fill", type: "fill", source: "mc-places", paint: { "fill-color": "#10b981", "fill-opacity": 0.16 } });
        map.addLayer({ id: "mc-places-line", type: "line", source: "mc-places", paint: { "line-color": "#10b981", "line-width": 2 } });
      }

      const trail = data.trail || [];
      const trailFc = {
        type: "FeatureCollection",
        features: trail.length >= 2 ? [{
          type: "Feature",
          properties: {},
          geometry: { type: "LineString", coordinates: trail.map(pt => [pt.lon, pt.lat]) }
        }] : []
      };
      if (map.getSource("mc-trail")) {
        map.getSource("mc-trail").setData(trailFc);
      } else {
        map.addSource("mc-trail", { type: "geojson", data: trailFc });
        map.addLayer({ id: "mc-trail-line", type: "line", source: "mc-trail", paint: { "line-color": "#38bdf8", "line-width": 4, "line-opacity": 0.85 } });
      }
    }

    function esc(s) {
      return String(s || "").replace(/[&<>"]/g, c => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;" }[c]));
    }

    window.updateCircleData = function(data) {
      lastData = data;
      markers.forEach(m => m.remove());
      markers = [];
      const bounds = new maplibregl.LngLatBounds();
      let count = 0;

      (data.members || []).forEach(m => {
        bounds.extend([m.lon, m.lat]);
        count++;
        const dot = m.status === "ONLINE" ? "#10b981" : (m.status === "STALE" ? "#f59e0b" : "#94a3b8");
        const pill = m.zone ? ("📍 " + m.zone) : (m.mph ? ("🚗 " + m.mph + " mph") : m.name.split(" ")[0]);
        const el = document.createElement("div");
        el.className = "pin-wrap";
        el.innerHTML =
          '<div class="pin-circle" style="background:' + esc(m.color) + '">' +
            esc(m.initials) +
            '<span class="pin-dot" style="background:' + dot + '"></span>' +
            (typeof m.battery === "number" ? '<span class="pin-batt">' + Math.round(m.battery) + '%' + (m.charging ? '⚡' : '') + '</span>' : '') +
          '</div>' +
          '<div class="pin-pill">' + esc(pill) + '</div>';
        el.addEventListener("click", () => {
          if (window.MeerkatMapChannel) window.MeerkatMapChannel.postMessage(m.id);
        });
        markers.push(new maplibregl.Marker({ element: el, anchor: "bottom" }).setLngLat([m.lon, m.lat]).addTo(map));
      });

      (data.places || []).forEach(p => { bounds.extend([p.lon, p.lat]); count++; });
      renderOverlays(data);

      if (!fitted && count > 0) {
        if (count === 1) {
          const c = bounds.getCenter();
          map.jumpTo({ center: [c.lng, c.lat], zoom: 14.5 });
        } else {
          map.fitBounds(bounds, { padding: 64, maxZoom: 15, duration: 450 });
        }
        fitted = true;
      }
    };

    window.setMapStyle = function(key) {
      if (STYLES[key]) map.setStyle(STYLES[key]);
    };

    window.flyToTarget = function(lat, lon) {
      map.flyTo({ center: [lon, lat], zoom: 15.5, duration: 650 });
    };

    map.on("style.load", () => { if (lastData) renderOverlays(lastData); });
    map.on("load", () => { if (lastData) renderOverlays(lastData); });
  </script>
</body>
</html>
''';
}
