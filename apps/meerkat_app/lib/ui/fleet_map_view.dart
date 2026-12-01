import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';
import 'package:webview_flutter/webview_flutter.dart';

import '../core/models.dart';

const String kOpenFreeMapLibertyStyle =
    'https://tiles.openfreemap.org/styles/liberty';
const String kOpenFreeMapFiordStyle =
    'https://tiles.openfreemap.org/styles/fiord';

/// Interactive OpenFreeMap + MapLibre GL vector map for OpenMeerkat fleet device
/// locations on iOS, Android, and macOS (zero API keys required), with a clean
/// interactive vector canvas fallback on Windows, Linux, and widget tests.
class FleetMapView extends StatefulWidget {
  const FleetMapView({
    super.key,
    required this.nodes,
    required this.geofences,
    required this.mapStyle,
    required this.onToggleStyle,
    this.selectedNodeId,
    this.focusLat,
    this.focusLon,
    this.focusSeq = 0,
    this.fitAllSeq = 0,
    this.onSelectNode,
  });

  final List<NodeSummary> nodes;
  final List<GeofenceZoneSummary> geofences;
  final String mapStyle; // 'fiord' | 'liberty'
  final VoidCallback onToggleStyle;
  final String? selectedNodeId;
  final double? focusLat;
  final double? focusLon;
  final int focusSeq;
  final int fitAllSeq;
  final void Function(NodeSummary node)? onSelectNode;

  @override
  State<FleetMapView> createState() => _FleetMapViewState();
}

class _FleetMapViewState extends State<FleetMapView> {
  WebViewController? _controller;
  bool _ready = false;
  int _lastFocusSeq = 0;
  int _lastFitAllSeq = 0;

  bool get _useWebView {
    if (!Platform.isIOS && !Platform.isAndroid && !Platform.isMacOS) {
      return false;
    }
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
          'MeerkatFleetMapChannel',
          onMessageReceived: (JavaScriptMessage msg) {
            final nodeId = msg.message.trim();
            if (nodeId.isEmpty) return;
            for (final n in widget.nodes) {
              if (n.nodeId == nodeId) {
                widget.onSelectNode?.call(n);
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
        ..loadHtmlString(_buildFleetMapHtml(widget.mapStyle));
      _controller = ctrl;
    }
  }

  @override
  void didUpdateWidget(covariant FleetMapView oldWidget) {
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
      if (widget.fitAllSeq != _lastFitAllSeq) {
        _lastFitAllSeq = widget.fitAllSeq;
        _controller!.runJavaScript('window.fitAllPins && window.fitAllPins();');
      }
    }
  }

  void _pushStateToMap() {
    final ctrl = _controller;
    if (ctrl == null || !_ready) return;
    final payload = {
      'selected_id': widget.selectedNodeId ?? '',
      'nodes': [
        for (final n in widget.nodes)
          if (n.lastLocation != null)
            {
              'id': n.nodeId,
              'hostname': n.hostname,
              'device_class': n.deviceClass,
              'platform': n.platform ?? '',
              'status': n.status,
              'battery': n.batteryPct,
              'lat': n.lastLocation!.lat,
              'lon': n.lastLocation!.lon,
              'zone': n.lastLocation!.zone ?? '',
              'accuracy_m': n.lastLocation!.accuracyM,
            },
      ],
      'zones': [
        for (final z in widget.geofences)
          {
            'id': z.id,
            'name': z.name,
            'lat': z.lat,
            'lon': z.lon,
            'radius_m': z.radiusM,
          },
      ],
    };
    ctrl.runJavaScript(
      'window.updateFleetData && window.updateFleetData(${jsonEncode(payload)});',
    );
  }

  @override
  Widget build(BuildContext context) {
    final ctrl = _controller;
    if (ctrl == null) {
      return _FleetFallbackCanvas(
        nodes: widget.nodes,
        geofences: widget.geofences,
        mapStyle: widget.mapStyle,
        selectedNodeId: widget.selectedNodeId,
        onToggleStyle: widget.onToggleStyle,
        onSelectNode: widget.onSelectNode,
      );
    }

    final isDark = widget.mapStyle != 'liberty';
    return ClipRRect(
      borderRadius: BorderRadius.circular(16),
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

class _FleetFallbackCanvas extends StatelessWidget {
  const _FleetFallbackCanvas({
    required this.nodes,
    required this.geofences,
    required this.mapStyle,
    required this.onToggleStyle,
    this.selectedNodeId,
    this.onSelectNode,
  });

  final List<NodeSummary> nodes;
  final List<GeofenceZoneSummary> geofences;
  final String mapStyle;
  final String? selectedNodeId;
  final VoidCallback onToggleStyle;
  final void Function(NodeSummary node)? onSelectNode;

  @override
  Widget build(BuildContext context) {
    final isDark = mapStyle != 'liberty';
    final bg = isDark ? const Color(0xFF0A1222) : const Color(0xFFF0F4F8);
    final border = isDark ? const Color(0xFF1E293B) : const Color(0xFFCBD5E1);
    final located = nodes.where((n) => n.lastLocation != null).toList();

    return Container(
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: border),
      ),
      clipBehavior: Clip.antiAlias,
      child: Stack(
        children: [
          Positioned.fill(
            child: LayoutBuilder(
              builder: (context, constraints) {
                return CustomPaint(
                  painter: _FleetGridPainter(
                    nodes: located,
                    geofences: geofences,
                    isDark: isDark,
                  ),
                  child: _FallbackPinOverlay(
                    size: constraints.biggest,
                    nodes: located,
                    geofences: geofences,
                    selectedNodeId: selectedNodeId,
                    isDark: isDark,
                    onSelectNode: onSelectNode,
                  ),
                );
              },
            ),
          ),
          Positioned(
            top: 12,
            right: 12,
            child: Material(
              color: isDark
                  ? const Color(0xE60D1321)
                  : const Color(0xE6FFFFFF),
              borderRadius: BorderRadius.circular(999),
              child: InkWell(
                borderRadius: BorderRadius.circular(999),
                onTap: onToggleStyle,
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
                          fontWeight: FontWeight.w600,
                          color: isDark ? Colors.white : const Color(0xFF0F172A),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
          if (located.isEmpty && geofences.isEmpty)
            Center(
              child: Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                decoration: BoxDecoration(
                  color: isDark ? const Color(0xD90D1321) : Colors.white70,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Text(
                  'No device locations reported yet.\nEnable opt-in location on This Device to see pins here.',
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    fontSize: 13,
                    color: isDark ? Colors.white70 : const Color(0xFF334155),
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

class _MapBounds {
  _MapBounds(this.minLat, this.maxLat, this.minLon, this.maxLon);

  final double minLat;
  final double maxLat;
  final double minLon;
  final double maxLon;

  factory _MapBounds.from(
    List<NodeSummary> nodes,
    List<GeofenceZoneSummary> zones,
  ) {
    final lats = <double>[];
    final lons = <double>[];
    for (final n in nodes) {
      if (n.lastLocation != null) {
        lats.add(n.lastLocation!.lat);
        lons.add(n.lastLocation!.lon);
      }
    }
    for (final z in zones) {
      lats.add(z.lat);
      lons.add(z.lon);
    }
    if (lats.isEmpty) {
      return _MapBounds(37.70, 37.85, -122.52, -122.35);
    }
    var minLat = lats.reduce(math.min);
    var maxLat = lats.reduce(math.max);
    var minLon = lons.reduce(math.min);
    var maxLon = lons.reduce(math.max);
    final padLat = math.max((maxLat - minLat) * 0.28, 0.012);
    final padLon = math.max((maxLon - minLon) * 0.28, 0.012);
    return _MapBounds(
      minLat - padLat,
      maxLat + padLat,
      minLon - padLon,
      maxLon + padLon,
    );
  }

  Offset project(double lat, double lon, Size size) {
    final x = ((lon - minLon) / math.max(1e-6, maxLon - minLon)) * size.width;
    final y = (1 - (lat - minLat) / math.max(1e-6, maxLat - minLat)) * size.height;
    return Offset(
      x.clamp(28.0, math.max(28.0, size.width - 28.0)),
      y.clamp(28.0, math.max(28.0, size.height - 28.0)),
    );
  }
}

class _FleetGridPainter extends CustomPainter {
  _FleetGridPainter({
    required this.nodes,
    required this.geofences,
    required this.isDark,
  });

  final List<NodeSummary> nodes;
  final List<GeofenceZoneSummary> geofences;
  final bool isDark;

  @override
  void paint(Canvas canvas, Size size) {
    final gridPaint = Paint()
      ..color = (isDark ? const Color(0xFF1E293B) : const Color(0xFFCBD5E1))
          .withValues(alpha: 0.5)
      ..strokeWidth = 1;

    for (var i = 1; i < 6; i++) {
      final x = (size.width / 6) * i;
      final y = (size.height / 6) * i;
      canvas.drawLine(Offset(x, 0), Offset(x, size.height), gridPaint);
      canvas.drawLine(Offset(0, y), Offset(size.width, y), gridPaint);
    }

    final bounds = _MapBounds.from(nodes, geofences);
    final fillPaint = Paint()
      ..color = const Color(0xFF10B981).withValues(alpha: 0.14)
      ..style = PaintingStyle.fill;
    final strokePaint = Paint()
      ..color = const Color(0xFF10B981).withValues(alpha: 0.7)
      ..strokeWidth = 1.6
      ..style = PaintingStyle.stroke;

    for (final z in geofences) {
      final c = bounds.project(z.lat, z.lon, size);
      canvas.drawCircle(c, 30, fillPaint);
      canvas.drawCircle(c, 30, strokePaint);
    }
  }

  @override
  bool shouldRepaint(covariant _FleetGridPainter oldDelegate) =>
      oldDelegate.nodes != nodes ||
      oldDelegate.geofences != geofences ||
      oldDelegate.isDark != isDark;
}

class _FallbackPinOverlay extends StatelessWidget {
  const _FallbackPinOverlay({
    required this.size,
    required this.nodes,
    required this.geofences,
    required this.isDark,
    this.selectedNodeId,
    this.onSelectNode,
  });

  final Size size;
  final List<NodeSummary> nodes;
  final List<GeofenceZoneSummary> geofences;
  final String? selectedNodeId;
  final bool isDark;
  final void Function(NodeSummary node)? onSelectNode;

  @override
  Widget build(BuildContext context) {
    final bounds = _MapBounds.from(nodes, geofences);
    return Stack(
      children: [
        for (final n in nodes)
          if (n.lastLocation != null)
            Builder(
              builder: (_) {
                final pos = bounds.project(
                  n.lastLocation!.lat,
                  n.lastLocation!.lon,
                  size,
                );
                final isSelected = n.nodeId == selectedNodeId;
                final dotColor = n.status == 'ONLINE'
                    ? const Color(0xFF10B981)
                    : n.status == 'STALE'
                        ? const Color(0xFFF59E0B)
                        : const Color(0xFF94A3B8);
                return Positioned(
                  left: pos.dx - 44,
                  top: pos.dy - 26,
                  child: GestureDetector(
                    onTap: () => onSelectNode?.call(n),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Container(
                          width: isSelected ? 38 : 32,
                          height: isSelected ? 38 : 32,
                          decoration: BoxDecoration(
                            color: dotColor,
                            shape: BoxShape.circle,
                            border: Border.all(
                              color: Colors.white,
                              width: isSelected ? 3 : 2,
                            ),
                            boxShadow: const [
                              BoxShadow(
                                color: Color(0x66000000),
                                blurRadius: 8,
                                offset: Offset(0, 3),
                              ),
                            ],
                          ),
                          child: Icon(
                            n.deviceClass == 'mobile'
                                ? Icons.smartphone
                                : n.deviceClass == 'workstation'
                                    ? Icons.laptop_mac
                                    : Icons.dns,
                            color: Colors.white,
                            size: isSelected ? 20 : 17,
                          ),
                        ),
                        const SizedBox(height: 3),
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 7,
                            vertical: 2,
                          ),
                          decoration: BoxDecoration(
                            color: isDark
                                ? const Color(0xE60D1321)
                                : const Color(0xE6FFFFFF),
                            borderRadius: BorderRadius.circular(999),
                            border: Border.all(
                              color: isSelected
                                  ? const Color(0xFF10B981)
                                  : Colors.white24,
                            ),
                          ),
                          child: Text(
                            n.hostname,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontSize: 10.5,
                              fontWeight: FontWeight.w600,
                              color: isDark
                                  ? Colors.white
                                  : const Color(0xFF0F172A),
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                );
              },
            ),
      ],
    );
  }
}

String _buildFleetMapHtml(String initialStyle) {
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
      position:relative; width:38px; height:38px; border-radius:9999px;
      border:3px solid #fff; box-shadow:0 6px 16px rgba(0,0,0,0.45);
      display:flex; align-items:center; justify-content:center;
      color:#fff; font:700 16px -apple-system,BlinkMacSystemFont,sans-serif;
      transition: transform 0.15s ease;
    }
    .pin-wrap.selected .pin-circle { transform: scale(1.15); border-color:#34d399; }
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
      max-width:160px; overflow:hidden; text-overflow:ellipsis;
    }
    .pin-wrap.selected .pin-pill { border-color:#34d399; color:#a7f3d0; }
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

    function renderZones(data) {
      if (!data || !map.isStyleLoaded()) return;
      const zoneFc = {
        type: "FeatureCollection",
        features: (data.zones || []).map(z => ({
          type: "Feature",
          properties: { name: z.name },
          geometry: { type: "Polygon", coordinates: [makeCircleRing(z.lon, z.lat, z.radius_m || 200)] }
        }))
      };
      if (map.getSource("om-zones")) {
        map.getSource("om-zones").setData(zoneFc);
      } else {
        map.addSource("om-zones", { type: "geojson", data: zoneFc });
        map.addLayer({ id: "om-zones-fill", type: "fill", source: "om-zones", paint: { "fill-color": "#10b981", "fill-opacity": 0.14 } });
        map.addLayer({ id: "om-zones-line", type: "line", source: "om-zones", paint: { "line-color": "#10b981", "line-width": 2 } });
      }
    }

    function esc(s) {
      return String(s || "").replace(/[&<>"]/g, c => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;" }[c]));
    }

    function iconFor(dc) {
      if (dc === "mobile") return "📱";
      if (dc === "workstation") return "💻";
      return "🖥️";
    }

    function fitDataBounds(data) {
      const bounds = new maplibregl.LngLatBounds();
      let count = 0;
      (data.nodes || []).forEach(n => { bounds.extend([n.lon, n.lat]); count++; });
      (data.zones || []).forEach(z => { bounds.extend([z.lon, z.lat]); count++; });
      if (count === 1) {
        const c = bounds.getCenter();
        map.flyTo({ center: [c.lng, c.lat], zoom: 14.5, duration: 500 });
      } else if (count > 1) {
        map.fitBounds(bounds, { padding: 64, maxZoom: 15, duration: 500 });
      }
    }

    window.updateFleetData = function(data) {
      lastData = data;
      markers.forEach(m => m.remove());
      markers = [];
      const selectedId = data.selected_id || "";

      (data.nodes || []).forEach(n => {
        const dot = n.status === "ONLINE" ? "#10b981" : (n.status === "STALE" ? "#f59e0b" : "#94a3b8");
        const bg = n.device_class === "mobile" ? "#0ea5e9" : (n.device_class === "workstation" ? "#6366f1" : "#10b981");
        const pill = n.zone ? (n.hostname + " · " + n.zone) : n.hostname;
        const el = document.createElement("div");
        el.className = "pin-wrap" + (n.id === selectedId ? " selected" : "");
        el.innerHTML =
          '<div class="pin-circle" style="background:' + bg + '">' +
            iconFor(n.device_class) +
            '<span class="pin-dot" style="background:' + dot + '"></span>' +
            (typeof n.battery === "number" ? '<span class="pin-batt">' + Math.round(n.battery) + '%</span>' : '') +
          '</div>' +
          '<div class="pin-pill">' + esc(pill) + '</div>';
        el.addEventListener("click", () => {
          if (window.MeerkatFleetMapChannel) window.MeerkatFleetMapChannel.postMessage(n.id);
        });
        markers.push(new maplibregl.Marker({ element: el, anchor: "bottom" }).setLngLat([n.lon, n.lat]).addTo(map));
      });

      renderZones(data);

      if (!fitted && ((data.nodes || []).length > 0 || (data.zones || []).length > 0)) {
        fitDataBounds(data);
        fitted = true;
      }
    };

    window.setMapStyle = function(key) {
      if (STYLES[key]) map.setStyle(STYLES[key]);
    };

    window.flyToTarget = function(lat, lon) {
      map.flyTo({ center: [lon, lat], zoom: 15, duration: 600 });
    };

    window.fitAllPins = function() {
      if (lastData) fitDataBounds(lastData);
    };

    map.on("style.load", () => { if (lastData) renderZones(lastData); });
    map.on("load", () => { if (lastData) renderZones(lastData); });
  </script>
</body>
</html>
''';
}
