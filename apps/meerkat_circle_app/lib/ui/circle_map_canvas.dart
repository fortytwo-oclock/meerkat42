import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../core/circle_models.dart';

Color parseHexColor(String raw, {Color fallback = const Color(0xFF10B981)}) {
  final clean = raw.replaceAll('#', '').trim();
  if (clean.length == 6) {
    final val = int.tryParse('FF$clean', radix: 16);
    if (val != null) return Color(val);
  }
  return fallback;
}

/// Interactive zero-dependency vector/radar map canvas that plots all circle members,
/// Places geofence circles, and GPS breadcrumb trails with Liberty (day) and Fiord (dark) themes.
class CircleMapCanvas extends StatelessWidget {
  const CircleMapCanvas({
    super.key,
    required this.members,
    required this.places,
    required this.trailPoints,
    required this.mapStyle,
    required this.onToggleStyle,
    this.onSelectMember,
  });

  final List<CircleMember> members;
  final List<CirclePlace> places;
  final List<BreadcrumbPoint> trailPoints;
  final String mapStyle; // 'liberty' | 'fiord'
  final VoidCallback onToggleStyle;
  final void Function(CircleMember member)? onSelectMember;

  @override
  Widget build(BuildContext context) {
    final isDark = mapStyle != 'liberty';
    final bg = isDark ? const Color(0xFF0A1222) : const Color(0xFFF0F4F8);
    final gridColor =
        isDark ? const Color(0xFF1E293B) : const Color(0xFFCBD5E1);

    final locatedMembers = members.where((m) => m.location != null).toList();

    return Container(
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: gridColor),
      ),
      clipBehavior: Clip.antiAlias,
      child: Stack(
        children: [
          Positioned.fill(
            child: LayoutBuilder(
              builder: (context, constraints) {
                return CustomPaint(
                  painter: _CircleGeoPainter(
                    members: locatedMembers,
                    places: places,
                    trailPoints: trailPoints,
                    isDark: isDark,
                  ),
                  child: _InteractiveMemberPins(
                    size: constraints.biggest,
                    members: locatedMembers,
                    places: places,
                    trailPoints: trailPoints,
                    isDark: isDark,
                    onSelectMember: onSelectMember,
                  ),
                );
              },
            ),
          ),
          // OpenFreeMap Style Badge + Toggle (Liberty / Fiord)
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
                        isDark ? 'OpenFreeMap · Fiord' : 'OpenFreeMap · Liberty',
                        style: TextStyle(
                          fontSize: 11,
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
          if (locatedMembers.isEmpty && places.isEmpty)
            Center(
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                decoration: BoxDecoration(
                  color: isDark ? const Color(0xD90D1321) : Colors.white70,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Text(
                  'Tap Check In to place yourself on the Circle map',
                  style: TextStyle(
                    fontSize: 12,
                    color: isDark ? Colors.white70 : Colors.black87,
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

class _BoundsProjector {
  _BoundsProjector({
    required this.width,
    required this.height,
    required List<({double lat, double lon})> points,
  }) {
    if (points.isEmpty) {
      minLat = 37.75;
      maxLat = 37.80;
      minLon = -122.45;
      maxLon = -122.39;
    } else {
      minLat = points.map((p) => p.lat).reduce(math.min);
      maxLat = points.map((p) => p.lat).reduce(math.max);
      minLon = points.map((p) => p.lon).reduce(math.min);
      maxLon = points.map((p) => p.lon).reduce(math.max);
      final latSpan = math.max(0.01, (maxLat - minLat) * 1.4);
      final lonSpan = math.max(0.01, (maxLon - minLon) * 1.4);
      final cLat = (minLat + maxLat) / 2;
      final cLon = (minLon + maxLon) / 2;
      minLat = cLat - latSpan / 2;
      maxLat = cLat + latSpan / 2;
      minLon = cLon - lonSpan / 2;
      maxLon = cLon + lonSpan / 2;
    }
  }

  final double width;
  final double height;
  late double minLat;
  late double maxLat;
  late double minLon;
  late double maxLon;

  Offset project(double lat, double lon) {
    const pad = 42.0;
    final w = math.max(1.0, width - pad * 2);
    final h = math.max(1.0, height - pad * 2);
    final nx = (lon - minLon) / math.max(1e-6, maxLon - minLon);
    final ny = 1.0 - (lat - minLat) / math.max(1e-6, maxLat - minLat);
    return Offset(pad + nx * w, pad + ny * h);
  }

  double metersToPixels(double radiusM) {
    final latSpanMeters = math.max(50.0, (maxLat - minLat) * 111320.0);
    final pxPerMeter = math.max(1.0, (height - 84.0) / latSpanMeters);
    return (radiusM * pxPerMeter).clamp(16.0, 90.0);
  }
}

class _CircleGeoPainter extends CustomPainter {
  _CircleGeoPainter({
    required this.members,
    required this.places,
    required this.trailPoints,
    required this.isDark,
  });

  final List<CircleMember> members;
  final List<CirclePlace> places;
  final List<BreadcrumbPoint> trailPoints;
  final bool isDark;

  @override
  void paint(Canvas canvas, Size size) {
    // Subtle street-grid lines
    final gridPaint = Paint()
      ..color = isDark
          ? const Color(0xFF1E293B).withValues(alpha: 0.45)
          : const Color(0xFFCBD5E1).withValues(alpha: 0.6)
      ..strokeWidth = 1;
    const step = 36.0;
    for (double x = 0; x < size.width; x += step) {
      canvas.drawLine(Offset(x, 0), Offset(x, size.height), gridPaint);
    }
    for (double y = 0; y < size.height; y += step) {
      canvas.drawLine(Offset(0, y), Offset(size.width, y), gridPaint);
    }

    final pts = <({double lat, double lon})>[
      for (final m in members)
        if (m.location != null) (lat: m.location!.lat, lon: m.location!.lon),
      for (final p in places) (lat: p.lat, lon: p.lon),
      for (final t in trailPoints) (lat: t.lat, lon: t.lon),
    ];
    if (pts.isEmpty) return;

    final proj = _BoundsProjector(
      width: size.width,
      height: size.height,
      points: pts,
    );

    // Draw Places geofences
    final placeFill = Paint()
      ..color = const Color(0xFF10B981).withValues(alpha: 0.16)
      ..style = PaintingStyle.fill;
    final placeStroke = Paint()
      ..color = const Color(0xFF10B981).withValues(alpha: 0.75)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2;

    for (final p in places) {
      final center = proj.project(p.lat, p.lon);
      final r = proj.metersToPixels(p.radiusM);
      canvas.drawCircle(center, r, placeFill);
      canvas.drawCircle(center, r, placeStroke);

      final tp = TextPainter(
        text: TextSpan(
          text: p.name,
          style: TextStyle(
            fontSize: 10,
            fontWeight: FontWeight.w700,
            color: isDark ? const Color(0xFFA7F3D0) : const Color(0xFF065F46),
          ),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      tp.paint(canvas, Offset(center.dx - tp.width / 2, center.dy + r + 3));
    }

    // Draw breadcrumb trail polyline & points
    if (trailPoints.length >= 2) {
      final trailPaint = Paint()
        ..color = const Color(0xFF38BDF8)
        ..strokeWidth = 3
        ..strokeCap = StrokeCap.round
        ..style = PaintingStyle.stroke;
      final path = Path();
      for (var i = 0; i < trailPoints.length; i++) {
        final o = proj.project(trailPoints[i].lat, trailPoints[i].lon);
        if (i == 0) {
          path.moveTo(o.dx, o.dy);
        } else {
          path.lineTo(o.dx, o.dy);
        }
      }
      canvas.drawPath(path, trailPaint);
      final dotPaint = Paint()..color = const Color(0xFF38BDF8);
      for (final pt in trailPoints) {
        canvas.drawCircle(proj.project(pt.lat, pt.lon), 3.5, dotPaint);
      }
    }
  }

  @override
  bool shouldRepaint(covariant _CircleGeoPainter oldDelegate) => true;
}

class _InteractiveMemberPins extends StatelessWidget {
  const _InteractiveMemberPins({
    required this.size,
    required this.members,
    required this.places,
    required this.trailPoints,
    required this.isDark,
    this.onSelectMember,
  });

  final Size size;
  final List<CircleMember> members;
  final List<CirclePlace> places;
  final List<BreadcrumbPoint> trailPoints;
  final bool isDark;
  final void Function(CircleMember member)? onSelectMember;

  @override
  Widget build(BuildContext context) {
    final pts = <({double lat, double lon})>[
      for (final m in members)
        if (m.location != null) (lat: m.location!.lat, lon: m.location!.lon),
      for (final p in places) (lat: p.lat, lon: p.lon),
      for (final t in trailPoints) (lat: t.lat, lon: t.lon),
    ];
    if (pts.isEmpty) return const SizedBox.shrink();

    final proj = _BoundsProjector(
      width: size.width,
      height: size.height,
      points: pts,
    );

    return Stack(
      children: [
        for (final m in members)
          if (m.location != null)
            Builder(builder: (context) {
              final o = proj.project(m.location!.lat, m.location!.lon);
              final label = m.location!.zone ?? m.displayName.split(' ').first;
              return Positioned(
                left: (o.dx - 34).clamp(4.0, math.max(4.0, size.width - 72)),
                top: (o.dy - 36).clamp(4.0, math.max(4.0, size.height - 64)),
                child: GestureDetector(
                  onTap: () => onSelectMember?.call(m),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Container(
                        width: 38,
                        height: 38,
                        decoration: BoxDecoration(
                          color: parseHexColor(m.avatarColor),
                          shape: BoxShape.circle,
                          border: Border.all(color: Colors.white, width: 2.5),
                          boxShadow: const [
                            BoxShadow(color: Colors.black45, blurRadius: 8),
                          ],
                        ),
                        alignment: Alignment.center,
                        child: Text(
                          m.initials,
                          style: const TextStyle(
                            color: Colors.white,
                            fontWeight: FontWeight.bold,
                            fontSize: 12,
                          ),
                        ),
                      ),
                      const SizedBox(height: 3),
                      Container(
                        padding: const EdgeInsets.symmetric(
                            horizontal: 7, vertical: 2),
                        decoration: BoxDecoration(
                          color: isDark
                              ? const Color(0xE60D1321)
                              : Colors.white,
                          borderRadius: BorderRadius.circular(999),
                          border: Border.all(
                            color: isDark
                                ? const Color(0xFF334155)
                                : const Color(0xFFCBD5E1),
                          ),
                        ),
                        child: Text(
                          label,
                          style: TextStyle(
                            fontSize: 10,
                            fontWeight: FontWeight.w700,
                            color:
                                isDark ? Colors.white : const Color(0xFF0F172A),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              );
            }),
      ],
    );
  }
}
