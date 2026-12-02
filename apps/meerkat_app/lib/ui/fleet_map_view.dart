import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:flutter/gestures.dart';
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
      return _FleetTileMapCanvas(
        nodes: widget.nodes,
        geofences: widget.geofences,
        mapStyle: widget.mapStyle,
        selectedNodeId: widget.selectedNodeId,
        focusLat: widget.focusLat,
        focusLon: widget.focusLon,
        focusSeq: widget.focusSeq,
        fitAllSeq: widget.fitAllSeq,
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

/// Interactive pure-Flutter Web Mercator street-tile map for Windows, Linux,
/// and widget tests. Uses free OpenStreetMap/CARTO raster tiles (no API key)
/// with pan, scroll-wheel & button zoom, Day/Night themes, accurate geofence
/// circles, and clickable device pins.
class _FleetTileMapCanvas extends StatefulWidget {
  const _FleetTileMapCanvas({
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
  final String mapStyle;
  final String? selectedNodeId;
  final double? focusLat;
  final double? focusLon;
  final int focusSeq;
  final int fitAllSeq;
  final VoidCallback onToggleStyle;
  final void Function(NodeSummary node)? onSelectNode;

  @override
  State<_FleetTileMapCanvas> createState() => _FleetTileMapCanvasState();
}

class _FleetTileMapCanvasState extends State<_FleetTileMapCanvas> {
  double _centerLat = 39.5;
  double _centerLon = -98.35;
  int _zoom = 4;
  bool _hasAutoFitted = false;
  int _lastFocusSeq = 0;
  int _lastFitAllSeq = 0;
  Size _viewportSize = const Size(800, 500);

  @override
  void initState() {
    super.initState();
    _fitAllIfAvailable(initial: true);
  }

  @override
  void didUpdateWidget(covariant _FleetTileMapCanvas oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!_hasAutoFitted) {
      _fitAllIfAvailable(initial: true);
    }
    if (widget.focusSeq != _lastFocusSeq &&
        widget.focusLat != null &&
        widget.focusLon != null) {
      _lastFocusSeq = widget.focusSeq;
      _centerLat = widget.focusLat!.clamp(-85.0, 85.0);
      _centerLon = widget.focusLon!.clamp(-180.0, 180.0);
      if (_zoom < 14) _zoom = 14;
    }
    if (widget.fitAllSeq != _lastFitAllSeq) {
      _lastFitAllSeq = widget.fitAllSeq;
      _fitAllIfAvailable(initial: false);
    }
  }

  static double _lonToWorldX(double lon, int z) {
    final worldPx = 256.0 * (1 << z);
    return ((lon + 180.0) / 360.0) * worldPx;
  }

  static double _latToWorldY(double lat, int z) {
    final clamped = lat.clamp(-85.05112878, 85.05112878);
    final rad = clamped * math.pi / 180.0;
    final worldPx = 256.0 * (1 << z);
    final mercN = math.log(math.tan(rad) + 1.0 / math.cos(rad));
    return (1.0 - mercN / math.pi) * 0.5 * worldPx;
  }

  static double _worldXToLon(double wx, int z) {
    final worldPx = 256.0 * (1 << z);
    var lon = (wx / worldPx) * 360.0 - 180.0;
    while (lon > 180.0) {
      lon -= 360.0;
    }
    while (lon < -180.0) {
      lon += 360.0;
    }
    return lon;
  }

  static double _worldYToLat(double wy, int z) {
    final worldPx = 256.0 * (1 << z);
    final clampedY = wy.clamp(0.0, worldPx);
    final n = math.pi - 2.0 * math.pi * (clampedY / worldPx);
    final sinh = 0.5 * (math.exp(n) - math.exp(-n));
    return (180.0 / math.pi * math.atan(sinh)).clamp(-85.05112878, 85.05112878);
  }

  Offset _project(double lat, double lon, Size size) {
    final cx = _lonToWorldX(_centerLon, _zoom);
    final cy = _latToWorldY(_centerLat, _zoom);
    return Offset(
      (_lonToWorldX(lon, _zoom) - cx) + size.width / 2,
      (_latToWorldY(lat, _zoom) - cy) + size.height / 2,
    );
  }

  void _fitAllIfAvailable({required bool initial}) {
    final lats = <double>[];
    final lons = <double>[];
    for (final n in widget.nodes) {
      if (n.lastLocation != null) {
        lats.add(n.lastLocation!.lat);
        lons.add(n.lastLocation!.lon);
      }
    }
    for (final z in widget.geofences) {
      lats.add(z.lat);
      lons.add(z.lon);
    }
    if (lats.isEmpty) return;

    _hasAutoFitted = true;
    if (lats.length == 1) {
      _centerLat = lats.first.clamp(-85.0, 85.0);
      _centerLon = lons.first.clamp(-180.0, 180.0);
      _zoom = 14;
      return;
    }

    final minLat = lats.reduce(math.min);
    final maxLat = lats.reduce(math.max);
    final minLon = lons.reduce(math.min);
    final maxLon = lons.reduce(math.max);
    _centerLat = ((minLat + maxLat) / 2).clamp(-85.0, 85.0);
    _centerLon = ((minLon + maxLon) / 2).clamp(-180.0, 180.0);

    final targetW = math.max(200.0, _viewportSize.width - 120.0);
    final targetH = math.max(160.0, _viewportSize.height - 120.0);
    var bestZoom = 2;
    for (var z = 15; z >= 2; z--) {
      final dx = (_lonToWorldX(maxLon, z) - _lonToWorldX(minLon, z)).abs();
      final dy = (_latToWorldY(minLat, z) - _latToWorldY(maxLat, z)).abs();
      if (dx <= targetW && dy <= targetH) {
        bestZoom = z;
        break;
      }
    }
    _zoom = bestZoom;
  }

  void _panBy(Offset delta) {
    final cx = _lonToWorldX(_centerLon, _zoom) - delta.dx;
    final cy = _latToWorldY(_centerLat, _zoom) - delta.dy;
    setState(() {
      _centerLon = _worldXToLon(cx, _zoom);
      _centerLat = _worldYToLat(cy, _zoom);
    });
  }

  void _stepZoom(int delta) {
    final next = (_zoom + delta).clamp(2, 18);
    if (next != _zoom) {
      setState(() => _zoom = next);
    }
  }

  String _tileUrl(int z, int x, int y, bool isDark) {
    const subs = ['a', 'b', 'c', 'd'];
    final s = subs[(x + y) % subs.length];
    final theme = isDark ? 'dark_all' : 'rastertiles/voyager';
    return 'https://$s.basemaps.cartocdn.com/$theme/$z/$x/$y.png';
  }

  @override
  Widget build(BuildContext context) {
    final isDark = widget.mapStyle != 'liberty';
    final bg = isDark ? const Color(0xFF0A1222) : const Color(0xFFE9EEF4);
    final border = isDark ? const Color(0xFF1E293B) : const Color(0xFFCBD5E1);
    final located = widget.nodes.where((n) => n.lastLocation != null).toList();

    return Container(
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: border),
      ),
      clipBehavior: Clip.antiAlias,
      child: LayoutBuilder(
        builder: (context, constraints) {
          final size = constraints.biggest;
          _viewportSize = size;
          final nTiles = 1 << _zoom;
          final cx = _lonToWorldX(_centerLon, _zoom);
          final cy = _latToWorldY(_centerLat, _zoom);
          final topLeftX = cx - size.width / 2;
          final topLeftY = cy - size.height / 2;
          final minTx = (topLeftX / 256.0).floor();
          final maxTx = ((topLeftX + size.width) / 256.0).floor();
          final minTy = (topLeftY / 256.0).floor().clamp(0, nTiles - 1);
          final maxTy =
              ((topLeftY + size.height) / 256.0).floor().clamp(0, nTiles - 1);

          final tileWidgets = <Widget>[];
          for (var tx = minTx; tx <= maxTx; tx++) {
            final wrappedTx = ((tx % nTiles) + nTiles) % nTiles;
            final left = tx * 256.0 - topLeftX;
            for (var ty = minTy; ty <= maxTy; ty++) {
              final top = ty * 256.0 - topLeftY;
              final url = _tileUrl(_zoom, wrappedTx, ty, isDark);
              tileWidgets.add(
                Positioned(
                  left: left,
                  top: top,
                  width: 256,
                  height: 256,
                  child: Image.network(
                    url,
                    width: 256,
                    height: 256,
                    fit: BoxFit.cover,
                    gaplessPlayback: true,
                    headers: const {
                      'User-Agent': 'OpenMeerkat/1.0 (+https://openmeerkat.com)',
                    },
                    errorBuilder: (_, _, _) => const SizedBox.shrink(),
                  ),
                ),
              );
            }
          }

          return Listener(
            onPointerSignal: (event) {
              if (event is PointerScrollEvent) {
                if (event.scrollDelta.dy < 0) {
                  _stepZoom(1);
                } else if (event.scrollDelta.dy > 0) {
                  _stepZoom(-1);
                }
              }
            },
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onPanUpdate: (details) => _panBy(details.delta),
              onDoubleTap: () => _stepZoom(1),
              child: Stack(
                children: [
                  Positioned.fill(
                    child: CustomPaint(
                      painter: _TileBackdropGridPainter(isDark: isDark),
                    ),
                  ),
                  ...tileWidgets,
                  if (widget.geofences.isNotEmpty)
                    Positioned.fill(
                      child: IgnorePointer(
                        child: CustomPaint(
                          painter: _GeofenceOverlayPainter(
                            geofences: widget.geofences,
                            zoom: _zoom,
                            project: (lat, lon) => _project(lat, lon, size),
                          ),
                        ),
                      ),
                    ),
                  for (final n in located)
                    Builder(
                      builder: (_) {
                        final loc = n.lastLocation!;
                        final pos = _project(loc.lat, loc.lon, size);
                        if (pos.dx < -80 ||
                            pos.dx > size.width + 80 ||
                            pos.dy < -80 ||
                            pos.dy > size.height + 80) {
                          return const SizedBox.shrink();
                        }
                        final isSelected = n.nodeId == widget.selectedNodeId;
                        final dotColor = n.status == 'ONLINE'
                            ? const Color(0xFF10B981)
                            : n.status == 'STALE'
                                ? const Color(0xFFF59E0B)
                                : const Color(0xFF94A3B8);
                        final pinBg = n.deviceClass == 'mobile'
                            ? const Color(0xFF0EA5E9)
                            : n.deviceClass == 'workstation'
                                ? const Color(0xFF6366F1)
                                : const Color(0xFF10B981);
                        final pillText = (loc.zone != null &&
                                loc.zone!.isNotEmpty)
                            ? '${n.hostname} · ${loc.zone}'
                            : n.hostname;
                        return Positioned(
                          left: pos.dx - 64,
                          top: pos.dy - 36,
                          width: 128,
                          child: GestureDetector(
                            onTap: () => widget.onSelectNode?.call(n),
                            child: Column(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Stack(
                                  clipBehavior: Clip.none,
                                  children: [
                                    Container(
                                      width: isSelected ? 40 : 34,
                                      height: isSelected ? 40 : 34,
                                      decoration: BoxDecoration(
                                        color: pinBg,
                                        shape: BoxShape.circle,
                                        border: Border.all(
                                          color: isSelected
                                              ? const Color(0xFF34D399)
                                              : Colors.white,
                                          width: isSelected ? 3 : 2,
                                        ),
                                        boxShadow: const [
                                          BoxShadow(
                                            color: Color(0x73000000),
                                            blurRadius: 10,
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
                                    Positioned(
                                      right: -1,
                                      bottom: -1,
                                      child: Container(
                                        width: 11,
                                        height: 11,
                                        decoration: BoxDecoration(
                                          color: dotColor,
                                          shape: BoxShape.circle,
                                          border: Border.all(
                                            color: const Color(0xFF070B14),
                                            width: 2,
                                          ),
                                        ),
                                      ),
                                    ),
                                    if (n.batteryPct != null)
                                      Positioned(
                                        top: -7,
                                        right: -12,
                                        child: Container(
                                          padding: const EdgeInsets.symmetric(
                                            horizontal: 4,
                                            vertical: 1,
                                          ),
                                          decoration: BoxDecoration(
                                            color: const Color(0xFF0F172A),
                                            borderRadius:
                                                BorderRadius.circular(999),
                                            border: Border.all(
                                              color: const Color(0xFF334155),
                                            ),
                                          ),
                                          child: Text(
                                            '${n.batteryPct!.round()}%',
                                            style: const TextStyle(
                                              fontSize: 9,
                                              fontWeight: FontWeight.w700,
                                              color: Color(0xFFE2E8F0),
                                            ),
                                          ),
                                        ),
                                      ),
                                  ],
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
                                          ? const Color(0xFF34D399)
                                          : (isDark
                                              ? Colors.white24
                                              : const Color(0xFFCBD5E1)),
                                    ),
                                  ),
                                  child: Text(
                                    pillText,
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
                  // Top-right Day/Night toggle
                  Positioned(
                    top: 12,
                    right: 12,
                    child: Material(
                      color: isDark
                          ? const Color(0xE60D1321)
                          : const Color(0xE6FFFFFF),
                      borderRadius: BorderRadius.circular(999),
                      elevation: 3,
                      child: InkWell(
                        borderRadius: BorderRadius.circular(999),
                        onTap: widget.onToggleStyle,
                        child: Padding(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 12,
                            vertical: 7,
                          ),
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
                                  color: isDark
                                      ? Colors.white
                                      : const Color(0xFF0F172A),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ),
                  ),
                  // Top-left Zoom controls (+ / -)
                  Positioned(
                    top: 12,
                    left: 12,
                    child: Material(
                      color: isDark
                          ? const Color(0xE60D1321)
                          : const Color(0xE6FFFFFF),
                      borderRadius: BorderRadius.circular(10),
                      elevation: 3,
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          InkWell(
                            borderRadius: const BorderRadius.vertical(
                              top: Radius.circular(10),
                            ),
                            onTap: () => _stepZoom(1),
                            child: Padding(
                              padding: const EdgeInsets.all(7),
                              child: Icon(
                                Icons.add,
                                size: 18,
                                color: isDark
                                    ? Colors.white
                                    : const Color(0xFF0F172A),
                              ),
                            ),
                          ),
                          Container(
                            width: 24,
                            height: 1,
                            color: isDark
                                ? Colors.white12
                                : const Color(0xFFE2E8F0),
                          ),
                          InkWell(
                            borderRadius: const BorderRadius.vertical(
                              bottom: Radius.circular(10),
                            ),
                            onTap: () => _stepZoom(-1),
                            child: Padding(
                              padding: const EdgeInsets.all(7),
                              child: Icon(
                                Icons.remove,
                                size: 18,
                                color: isDark
                                    ? Colors.white
                                    : const Color(0xFF0F172A),
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                  // Bottom-right tile attribution
                  Positioned(
                    right: 8,
                    bottom: 6,
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 6,
                        vertical: 2,
                      ),
                      decoration: BoxDecoration(
                        color: isDark
                            ? const Color(0xB30D1321)
                            : const Color(0xCCFFFFFF),
                        borderRadius: BorderRadius.circular(6),
                      ),
                      child: Text(
                        '© OpenStreetMap · CARTO',
                        style: TextStyle(
                          fontSize: 9.5,
                          color: isDark
                              ? Colors.white60
                              : const Color(0xFF475569),
                        ),
                      ),
                    ),
                  ),
                  if (located.isEmpty && widget.geofences.isEmpty)
                    Center(
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 16,
                          vertical: 10,
                        ),
                        decoration: BoxDecoration(
                          color: isDark
                              ? const Color(0xD90D1321)
                              : const Color(0xE6FFFFFF),
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: Text(
                          'No device locations reported yet.\nEnable opt-in location on This Device to see pins here.',
                          textAlign: TextAlign.center,
                          style: TextStyle(
                            fontSize: 13,
                            color: isDark
                                ? Colors.white70
                                : const Color(0xFF334155),
                          ),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }
}

class _TileBackdropGridPainter extends CustomPainter {
  _TileBackdropGridPainter({required this.isDark});

  final bool isDark;

  @override
  void paint(Canvas canvas, Size size) {
    final gridPaint = Paint()
      ..color = (isDark ? const Color(0xFF1E293B) : const Color(0xFFCBD5E1))
          .withValues(alpha: 0.45)
      ..strokeWidth = 1;
    for (var i = 1; i < 6; i++) {
      final x = (size.width / 6) * i;
      final y = (size.height / 6) * i;
      canvas.drawLine(Offset(x, 0), Offset(x, size.height), gridPaint);
      canvas.drawLine(Offset(0, y), Offset(size.width, y), gridPaint);
    }
  }

  @override
  bool shouldRepaint(covariant _TileBackdropGridPainter oldDelegate) =>
      oldDelegate.isDark != isDark;
}

class _GeofenceOverlayPainter extends CustomPainter {
  _GeofenceOverlayPainter({
    required this.geofences,
    required this.zoom,
    required this.project,
  });

  final List<GeofenceZoneSummary> geofences;
  final int zoom;
  final Offset Function(double lat, double lon) project;

  @override
  void paint(Canvas canvas, Size size) {
    final fillPaint = Paint()
      ..color = const Color(0xFF10B981).withValues(alpha: 0.16)
      ..style = PaintingStyle.fill;
    final strokePaint = Paint()
      ..color = const Color(0xFF10B981).withValues(alpha: 0.78)
      ..strokeWidth = 1.8
      ..style = PaintingStyle.stroke;

    for (final z in geofences) {
      final c = project(z.lat, z.lon);
      final metersPerPx =
          156543.03392 * math.cos(z.lat * math.pi / 180.0) / (1 << zoom);
      final rPx = (z.radiusM / math.max(0.01, metersPerPx)).clamp(10.0, 280.0);
      canvas.drawCircle(c, rPx, fillPaint);
      canvas.drawCircle(c, rPx, strokePaint);
    }
  }

  @override
  bool shouldRepaint(covariant _GeofenceOverlayPainter oldDelegate) => true;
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
