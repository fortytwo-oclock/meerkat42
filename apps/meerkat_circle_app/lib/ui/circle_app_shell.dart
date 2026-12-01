import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:flutter/services.dart';
import 'package:in_app_purchase/in_app_purchase.dart';
import 'package:material_ui/material_ui.dart';

import '../core/circle_hub_client.dart';
import '../core/circle_models.dart';
import '../core/native_services.dart';
import 'circle_map_canvas.dart';
import 'openfreemap_view.dart';

double _haversineMiles(double lat1, double lon1, double lat2, double lon2) {
  const earthMiles = 3958.7613;
  final dLat = (lat2 - lat1) * math.pi / 180.0;
  final dLon = (lon2 - lon1) * math.pi / 180.0;
  final a = math.sin(dLat / 2) * math.sin(dLat / 2) +
      math.cos(lat1 * math.pi / 180.0) *
          math.cos(lat2 * math.pi / 180.0) *
          math.sin(dLon / 2) *
          math.sin(dLon / 2);
  return 2 *
      earthMiles *
      math.atan2(math.sqrt(a), math.sqrt(math.max(0.0, 1.0 - a)));
}

String _formatDistanceFrom(MemberLocation? me, MemberLocation? other) {
  if (me == null || other == null) return '';
  final miles = _haversineMiles(me.lat, me.lon, other.lat, other.lon);
  if (miles < 0.1) {
    final ft = (miles * 5280).round();
    return ft < 40 ? 'Right here' : '${ft}ft away';
  }
  return '${miles.toStringAsFixed(1)} mi away';
}

String _relativeTime(String? iso) {
  if (iso == null || iso.isEmpty) return 'not yet';
  final parsed = DateTime.tryParse(iso);
  if (parsed == null) return 'just now';
  final diff = DateTime.now().toUtc().difference(parsed.toUtc()).inSeconds;
  if (diff < 45) return 'just now';
  if (diff < 3600) return '${diff ~/ 60}m ago';
  if (diff < 86400) return '${diff ~/ 3600}h ago';
  return '${diff ~/ 86400}d ago';
}

String _friendlyStatus(String raw) {
  switch (raw.toUpperCase()) {
    case 'ONLINE':
      return 'Live';
    case 'STALE':
      return 'Recent';
    default:
      return 'Waiting';
  }
}

class CircleAppShell extends StatefulWidget {
  const CircleAppShell({super.key});

  @override
  State<CircleAppShell> createState() => _CircleAppShellState();
}

class _CircleAppShellState extends State<CircleAppShell> {
  final _bgService = NativeBackgroundLocationService();
  late final CircleStoreBilling _storeBilling;

  CircleConnectionConfig _config = const CircleConnectionConfig();
  List<CircleDetail> _circles = const [];
  List<BreadcrumbPoint> _activeTrail = const [];
  String? _trailMemberName;
  NativeLocationStatus? _bgStatus;
  Map<String, ProductDetails> _storeProducts = const {};

  InvitePreviewInfo? _invitePreview;
  String? _invitePreviewError;

  double? _focusLat;
  double? _focusLon;
  int _focusSeq = 0;

  int _tabIndex = 0;
  bool _busy = false;
  bool _yearlyBilling = true;
  bool _showAdvancedAuth = false;
  bool _passwordSignUp = false;
  double _newPlaceRadiusM = 200.0;
  double? _newPlaceMaxSpeedMph;
  String _peopleQuery = '';
  String? _statusMessage;

  final _hubUrlCtrl = TextEditingController(text: kDefaultHubUrl);
  final _emailCtrl = TextEditingController();
  final _passwordCtrl = TextEditingController();
  final _nameCtrl = TextEditingController();
  final _inviteCodeCtrl = TextEditingController();
  final _circleNameCtrl = TextEditingController();
  final _placeNameCtrl = TextEditingController();

  Timer? _refreshTimer;
  Timer? _foregroundLocationTimer;

  CircleHubClient get _client => CircleHubClient(config: _config);

  CircleDetail? get _activeCircle {
    if (_circles.isEmpty) return null;
    for (final c in _circles) {
      if (c.id == _config.activeCircleId) return c;
    }
    return _circles.first;
  }

  MemberLocation? _myLocation(CircleDetail circle) {
    for (final m in circle.members) {
      if (m.id == circle.myMemberId) return m.location;
    }
    return null;
  }

  @override
  void initState() {
    super.initState();
    _storeBilling = CircleStoreBilling(onPurchaseUpdated: _handleStorePurchases);
    unawaited(_bootstrap());
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    _foregroundLocationTimer?.cancel();
    _storeBilling.dispose();
    _hubUrlCtrl.dispose();
    _emailCtrl.dispose();
    _passwordCtrl.dispose();
    _nameCtrl.dispose();
    _inviteCodeCtrl.dispose();
    _circleNameCtrl.dispose();
    _placeNameCtrl.dispose();
    super.dispose();
  }

  Future<void> _bootstrap() async {
    final saved = await _bgService.loadConfigJson();
    if (saved != null && saved.trim().isNotEmpty) {
      try {
        final cfg = CircleConnectionConfig.fromJson(decodeJsonObject(saved));
        if (mounted) {
          setState(() {
            _config = cfg;
            _hubUrlCtrl.text = cfg.restBaseUrl;
          });
        }
      } catch (_) {}
    }

    if (await _storeBilling.initialize()) {
      final prods = await _storeBilling.queryCircleProducts();
      if (mounted) setState(() => _storeProducts = prods);
    }

    final bg = await _bgService.getStatus();
    if (mounted) setState(() => _bgStatus = bg);

    if (_config.isSignedIn) {
      await _loadCircles();
      _startTimers();
    }
  }

  void _startTimers() {
    _refreshTimer?.cancel();
    _refreshTimer = Timer.periodic(const Duration(seconds: 15), (_) {
      if (_config.isSignedIn && mounted) {
        unawaited(_loadCircles(silent: true));
      }
    });

    _foregroundLocationTimer?.cancel();
    _foregroundLocationTimer = Timer.periodic(const Duration(seconds: 60), (_) {
      final c = _activeCircle;
      if (_config.isSignedIn &&
          mounted &&
          c != null &&
          c.mySharingEnabled &&
          _bgService.isMobile) {
        unawaited(_silentForegroundCheckin(c));
      }
    });
  }

  Future<void> _silentForegroundCheckin(CircleDetail circle) async {
    try {
      final gps = await _bgService.fetchCurrentGps(requestPermission: false);
      if (gps == null) return;
      await _client.checkin(
        circleId: circle.id,
        lat: gps.lat,
        lon: gps.lon,
        accuracyM: gps.accuracyM,
        batteryPct: _bgStatus?.batteryPct,
        charging: _bgStatus?.charging,
      );
      await _loadCircles(silent: true);
    } catch (_) {}
  }

  Future<void> _persistConfig(CircleConnectionConfig next) async {
    setState(() => _config = next);
    await _bgService.saveConfigJson(jsonEncode(next.toJson()));
  }

  void _toast(String msg) {
    if (!mounted) return;
    setState(() => _statusMessage = msg);
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(msg)));
  }

  Future<void> _onInviteCodeChanged(String raw) async {
    final clean = raw.replaceAll(RegExp(r'[^A-Za-z0-9]'), '').toUpperCase();
    if (clean.length != 6) {
      if (_invitePreview != null || _invitePreviewError != null) {
        setState(() {
          _invitePreview = null;
          _invitePreviewError = null;
        });
      }
      return;
    }
    try {
      final info = await _client.previewInvite(clean);
      if (!mounted) return;
      setState(() {
        _invitePreview = info;
        _invitePreviewError = null;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _invitePreview = null;
        _invitePreviewError = 'We could not find a circle with that 6-letter code. Double-check with your family.';
      });
    }
  }

  void _focusMember(CircleMember m) {
    final loc = m.location;
    if (loc == null) {
      _toast('${m.displayName} has not shared a location yet.');
      return;
    }
    setState(() {
      _focusLat = loc.lat;
      _focusLon = loc.lon;
      _focusSeq += 1;
      _tabIndex = 0;
    });
  }

  Future<void> _openDirectionsTo(CircleMember m) async {
    final loc = m.location;
    if (loc == null) return;
    final url = Platform.isIOS || Platform.isMacOS
        ? 'https://maps.apple.com/?daddr=${loc.lat},${loc.lon}'
        : 'https://www.google.com/maps/dir/?api=1&destination=${loc.lat},${loc.lon}';
    try {
      await NativeAuthBrowser.openUrl(url: url);
    } catch (e) {
      _toast('Could not open maps: $e');
    }
  }

  void _showCheckinOptionsSheet() {
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: const Color(0xFF0D1321),
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(22)),
      ),
      builder: (ctx) => Padding(
        padding: const EdgeInsets.fromLTRB(20, 18, 20, 28),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text(
              'Share Your Location Now',
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 4),
            const Text(
              'Pick a quick note so your family knows you are safe:',
              style: TextStyle(fontSize: 13, color: Colors.white70),
            ),
            const SizedBox(height: 14),
            for (final note in const [
              'Made it safely ✓',
              'On my way home 🚗',
              'At school / practice 🎒',
              'Just updating my spot',
            ])
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: FilledButton.tonal(
                  onPressed: () {
                    Navigator.of(ctx).pop();
                    unawaited(_checkinNow(note: note));
                  },
                  style: FilledButton.styleFrom(
                    padding: const EdgeInsets.symmetric(vertical: 14),
                    alignment: Alignment.centerLeft,
                  ),
                  child: Text(note, style: const TextStyle(fontSize: 15)),
                ),
              ),
          ],
        ),
      ),
    );
  }

  Future<void> _confirmAndSendSos(CircleDetail circle) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: const Color(0xFF0D1321),
        title: const Row(
          children: [
            Icon(Icons.warning_amber_rounded, color: Colors.redAccent, size: 28),
            SizedBox(width: 10),
            Expanded(child: Text('Send Emergency SOS?')),
          ],
        ),
        content: Text(
          'This will immediately alert everyone in "${circle.name}" with your exact current GPS location.',
          style: const TextStyle(fontSize: 15, height: 1.4),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel', style: TextStyle(fontSize: 15)),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            style: FilledButton.styleFrom(backgroundColor: Colors.redAccent),
            child: const Text('Yes, Send SOS Alert', style: TextStyle(fontSize: 15)),
          ),
        ],
      ),
    );
    if (confirmed == true) {
      await _checkinNow(kind: 'sos', note: 'needs help right now!');
    }
  }

  void _showMemberDetailSheet(CircleDetail circle, CircleMember member) {
    _focusMember(member);
    final dist = _formatDistanceFrom(_myLocation(circle), member.location);
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: const Color(0xFF0D1321),
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(22)),
      ),
      builder: (ctx) => Padding(
        padding: const EdgeInsets.fromLTRB(20, 18, 20, 28),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                CircleAvatar(
                  radius: 24,
                  backgroundColor: parseHexColor(member.avatarColor),
                  child: Text(
                    member.initials,
                    style: const TextStyle(
                        color: Colors.white,
                        fontSize: 15,
                        fontWeight: FontWeight.bold),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Wrap(
                        spacing: 8,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          Text(
                            member.displayName,
                            style: const TextStyle(
                                fontSize: 18, fontWeight: FontWeight.bold),
                          ),
                          if (member.teenDriverEnabled)
                            Container(
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 8, vertical: 2),
                              decoration: BoxDecoration(
                                color: Colors.amber.withValues(alpha: 0.18),
                                borderRadius: BorderRadius.circular(10),
                                border: Border.all(
                                    color: Colors.amber.withValues(alpha: 0.55)),
                              ),
                              child: const Text(
                                'Teen Driver',
                                style: TextStyle(
                                  fontSize: 11,
                                  fontWeight: FontWeight.bold,
                                  color: Colors.amber,
                                ),
                              ),
                            ),
                        ],
                      ),
                      const SizedBox(height: 2),
                      Text(
                        !member.sharingEnabled
                            ? 'Location paused right now'
                            : [
                                if (member.location?.zone != null)
                                  'At ${member.location!.zone}',
                                if (dist.isNotEmpty) dist,
                                'Updated ${_relativeTime(member.location?.updatedAt ?? member.lastSeen)}',
                              ].join(' · '),
                        style: const TextStyle(fontSize: 13, color: Colors.white70),
                      ),
                    ],
                  ),
                ),
                if (member.batteryPct != null)
                  Chip(
                    label: Text(
                      '${member.batteryPct!.round()}%${member.batteryCharging == true ? ' ⚡' : ''}',
                      style: const TextStyle(fontSize: 12),
                    ),
                  ),
              ],
            ),
            const SizedBox(height: 18),
            Row(
              children: [
                Expanded(
                  child: FilledButton.icon(
                    onPressed: member.location == null
                        ? null
                        : () {
                            Navigator.of(ctx).pop();
                            unawaited(_openDirectionsTo(member));
                          },
                    style: FilledButton.styleFrom(
                      padding: const EdgeInsets.symmetric(vertical: 14),
                    ),
                    icon: const Icon(Icons.directions, size: 19),
                    label: const Text('Directions', style: TextStyle(fontSize: 15)),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: !member.sharingEnabled
                        ? null
                        : () {
                            Navigator.of(ctx).pop();
                            unawaited(_loadMemberTrail(member));
                          },
                    style: OutlinedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(vertical: 14),
                    ),
                    icon: const Icon(Icons.route, size: 19),
                    label: const Text("Today's Route", style: TextStyle(fontSize: 15)),
                  ),
                ),
              ],
            ),
            if (circle.isPayer || member.teenDriverEnabled) ...[
              const SizedBox(height: 10),
              OutlinedButton.icon(
                onPressed: () {
                  Navigator.of(ctx).pop();
                  unawaited(_showDriverSafetySheet(circle, member));
                },
                style: OutlinedButton.styleFrom(
                  padding: const EdgeInsets.symmetric(vertical: 13),
                  foregroundColor: member.teenDriverEnabled
                      ? Colors.amber
                      : const Color(0xFF34D399),
                ),
                icon: const Icon(Icons.speed, size: 19),
                label: Text(
                  member.teenDriverEnabled
                      ? 'Teen Driver Safety & Speed Report'
                      : 'Set Up Teen Driver Safety',
                  style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
                ),
              ),
            ],
            const SizedBox(height: 10),
            OutlinedButton.icon(
              onPressed: () {
                Navigator.of(ctx).pop();
                unawaited(_showFamilyCareSheet(circle, member));
              },
              style: OutlinedButton.styleFrom(
                padding: const EdgeInsets.symmetric(vertical: 13),
                foregroundColor: const Color(0xFF38BDF8),
              ),
              icon: const Icon(Icons.watch_outlined, size: 19),
              label: Text(
                member.watches.isNotEmpty
                    ? 'Family Care, ICE & Watches (${member.watches.length})'
                    : 'Family Care, Medical ICE & Pair Watch',
                style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _showFamilyCareSheet(
    CircleDetail circle,
    CircleMember member,
  ) async {
    final canEdit = circle.isPayer || member.id == circle.myMemberId;
    var tab = 0; // 0 = Safety & Care, 1 = Medical ICE, 2 = Watches
    var busy = false;

    // Care state
    var lowBattEnabled = member.lowBatteryAlertEnabled;
    var lowBattThreshold = member.lowBatteryThreshold;
    var nightWander = member.nightWanderEnabled;
    var wellnessEnabled = member.wellnessCheckinEnabled;
    final expectedPlaceCtrl =
        TextEditingController(text: member.expectedPlaceName ?? '');
    final expectedTimeCtrl =
        TextEditingController(text: member.expectedByTime ?? '08:15');

    // ICE state
    final bloodCtrl = TextEditingController(text: member.ice.bloodType ?? '');
    final allergyCtrl = TextEditingController(text: member.ice.allergies ?? '');
    final medsCtrl = TextEditingController(text: member.ice.medications ?? '');
    final docCtrl = TextEditingController(text: member.ice.doctorPhone ?? '');
    final notesCtrl = TextEditingController(text: member.ice.notes ?? '');

    // Watch state
    var watchPlatform = 'watchos';
    WatchPairCodeInfo? generatedCode;

    try {
      await showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        backgroundColor: const Color(0xFF0D1321),
        shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(22)),
        ),
        builder: (ctx) => StatefulBuilder(
          builder: (ctx, setModalState) => SafeArea(
            child: Padding(
              padding: EdgeInsets.fromLTRB(
                20,
                16,
                20,
                24 + MediaQuery.of(ctx).viewInsets.bottom,
              ),
              child: ConstrainedBox(
                constraints: BoxConstraints(
                  maxHeight: MediaQuery.of(ctx).size.height * 0.85,
                ),
                child: SingleChildScrollView(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Text(
                        '${member.displayName} — Family Care & Watch',
                        style: const TextStyle(
                            fontSize: 18, fontWeight: FontWeight.bold),
                      ),
                      const SizedBox(height: 12),
                      SegmentedButton<int>(
                        segments: [
                          const ButtonSegment(value: 0, label: Text('Care')),
                          const ButtonSegment(value: 1, label: Text('Medical')),
                          ButtonSegment(
                            value: 2,
                            label: Text('Watch (${member.watches.length})'),
                          ),
                        ],
                        selected: {tab},
                        onSelectionChanged: (s) =>
                            setModalState(() => tab = s.first),
                      ),
                      const SizedBox(height: 14),
                      if (tab == 0) ...[
                        SwitchListTile(
                          contentPadding: EdgeInsets.zero,
                          title: const Text('Low-Battery Warning'),
                          subtitle: Text(
                            'Alert your Circle below $lowBattThreshold% before the phone/watch dies',
                            style: const TextStyle(fontSize: 12),
                          ),
                          value: lowBattEnabled,
                          onChanged: canEdit
                              ? (v) => setModalState(() => lowBattEnabled = v)
                              : null,
                        ),
                        if (lowBattEnabled)
                          Wrap(
                            spacing: 8,
                            children: [
                              for (final pct in const [10, 15, 20, 25])
                                ChoiceChip(
                                  label: Text('$pct%'),
                                  selected: lowBattThreshold == pct,
                                  onSelected: canEdit
                                      ? (_) => setModalState(
                                            () => lowBattThreshold = pct,
                                          )
                                      : null,
                                ),
                            ],
                          ),
                        const Divider(height: 20),
                        SwitchListTile(
                          contentPadding: EdgeInsets.zero,
                          title: const Text('Nighttime Left-Home Alert'),
                          subtitle: const Text(
                            'Alert if they leave Home late at night (10 PM – 6 AM)',
                            style: TextStyle(fontSize: 12),
                          ),
                          value: nightWander,
                          onChanged: canEdit
                              ? (v) => setModalState(() => nightWander = v)
                              : null,
                        ),
                        SwitchListTile(
                          contentPadding: EdgeInsets.zero,
                          title: const Text('Daily Morning Wellness Check-In'),
                          subtitle: const Text(
                            'Gentle reminder if no activity or tap by 11:00 AM',
                            style: TextStyle(fontSize: 12),
                          ),
                          value: wellnessEnabled,
                          onChanged: canEdit
                              ? (v) => setModalState(() => wellnessEnabled = v)
                              : null,
                        ),
                        const SizedBox(height: 8),
                        Row(
                          children: [
                            Expanded(
                              flex: 2,
                              child: TextField(
                                controller: expectedPlaceCtrl,
                                enabled: canEdit,
                                decoration: const InputDecoration(
                                  labelText: 'Expected Place (e.g. School)',
                                  border: OutlineInputBorder(),
                                ),
                              ),
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              child: TextField(
                                controller: expectedTimeCtrl,
                                enabled: canEdit,
                                decoration: const InputDecoration(
                                  labelText: 'By (HH:MM)',
                                  border: OutlineInputBorder(),
                                ),
                              ),
                            ),
                          ],
                        ),
                        if (canEdit) ...[
                          const SizedBox(height: 14),
                          FilledButton(
                            onPressed: busy
                                ? null
                                : () async {
                                    setModalState(() => busy = true);
                                    try {
                                      await _client.updateCareSafety(
                                        circleId: circle.id,
                                        memberId: member.id,
                                        lowBatteryAlertEnabled: lowBattEnabled,
                                        lowBatteryThreshold: lowBattThreshold,
                                        nightWanderEnabled: nightWander,
                                        wellnessCheckinEnabled: wellnessEnabled,
                                        expectedPlaceName:
                                            expectedPlaceCtrl.text.trim(),
                                        expectedByTime: expectedPlaceCtrl.text
                                                .trim()
                                                .isNotEmpty
                                            ? expectedTimeCtrl.text.trim()
                                            : '',
                                      );
                                      await _loadCircles(silent: true);
                                      if (ctx.mounted) Navigator.of(ctx).pop();
                                      _toast(
                                        'Family Care rules saved for ${member.displayName}.',
                                      );
                                    } catch (e) {
                                      setModalState(() => busy = false);
                                      _toast('$e');
                                    }
                                  },
                            style: FilledButton.styleFrom(
                              backgroundColor: const Color(0xFF10B981),
                              foregroundColor: const Color(0xFF022C22),
                              padding: const EdgeInsets.symmetric(vertical: 14),
                            ),
                            child: Text(busy ? 'Saving…' : 'Save Care Rules'),
                          ),
                        ],
                      ] else if (tab == 1) ...[
                        const Text(
                          'Private to your Circle only — never shared outside your family.',
                          style: TextStyle(fontSize: 12, color: Colors.white70),
                        ),
                        const SizedBox(height: 10),
                        TextField(
                          controller: bloodCtrl,
                          enabled: canEdit,
                          decoration: const InputDecoration(
                            labelText: 'Blood Type (e.g. O+)',
                            border: OutlineInputBorder(),
                          ),
                        ),
                        const SizedBox(height: 10),
                        TextField(
                          controller: allergyCtrl,
                          enabled: canEdit,
                          decoration: const InputDecoration(
                            labelText: 'Allergies',
                            border: OutlineInputBorder(),
                          ),
                        ),
                        const SizedBox(height: 10),
                        TextField(
                          controller: medsCtrl,
                          enabled: canEdit,
                          decoration: const InputDecoration(
                            labelText: 'Current Medications',
                            border: OutlineInputBorder(),
                          ),
                        ),
                        const SizedBox(height: 10),
                        TextField(
                          controller: docCtrl,
                          enabled: canEdit,
                          decoration: const InputDecoration(
                            labelText: 'Primary Doctor Phone',
                            border: OutlineInputBorder(),
                          ),
                        ),
                        const SizedBox(height: 10),
                        TextField(
                          controller: notesCtrl,
                          enabled: canEdit,
                          decoration: const InputDecoration(
                            labelText: 'Emergency Notes',
                            border: OutlineInputBorder(),
                          ),
                        ),
                        if (canEdit) ...[
                          const SizedBox(height: 14),
                          FilledButton(
                            onPressed: busy
                                ? null
                                : () async {
                                    setModalState(() => busy = true);
                                    try {
                                      await _client.updateIceCard(
                                        circleId: circle.id,
                                        memberId: member.id,
                                        bloodType: bloodCtrl.text.trim(),
                                        allergies: allergyCtrl.text.trim(),
                                        medications: medsCtrl.text.trim(),
                                        doctorPhone: docCtrl.text.trim(),
                                        notes: notesCtrl.text.trim(),
                                      );
                                      await _loadCircles(silent: true);
                                      if (ctx.mounted) Navigator.of(ctx).pop();
                                      _toast('Private Medical Card saved.');
                                    } catch (e) {
                                      setModalState(() => busy = false);
                                      _toast('$e');
                                    }
                                  },
                            style: FilledButton.styleFrom(
                              backgroundColor: Colors.redAccent,
                              padding: const EdgeInsets.symmetric(vertical: 14),
                            ),
                            child: Text(
                              busy ? 'Saving…' : 'Save Medical / ICE Card',
                            ),
                          ),
                        ],
                      ] else ...[
                        const Text(
                          'Pair an Apple Watch, Google/Samsung Watch (Wear OS), or Garmin using a 6-letter code — works standalone over LTE without a phone!',
                          style: TextStyle(fontSize: 12, color: Colors.white70),
                        ),
                        const SizedBox(height: 10),
                        if (canEdit) ...[
                          Wrap(
                            spacing: 8,
                            children: [
                              for (final entry in const [
                                ('watchos', 'Apple Watch'),
                                ('wearos', 'Wear OS'),
                                ('garmin', 'Garmin'),
                              ])
                                ChoiceChip(
                                  label: Text(entry.$2),
                                  selected: watchPlatform == entry.$1,
                                  onSelected: (_) => setModalState(
                                    () => watchPlatform = entry.$1,
                                  ),
                                ),
                            ],
                          ),
                          const SizedBox(height: 10),
                          FilledButton.icon(
                            onPressed: busy
                                ? null
                                : () async {
                                    setModalState(() => busy = true);
                                    try {
                                      final res =
                                          await _client.createWatchPairCode(
                                        circleId: circle.id,
                                        memberId: member.id,
                                        platform: watchPlatform,
                                      );
                                      setModalState(() {
                                        generatedCode = res;
                                        busy = false;
                                      });
                                    } catch (e) {
                                      setModalState(() => busy = false);
                                      _toast('$e');
                                    }
                                  },
                            icon: const Icon(Icons.watch),
                            label: const Text('Generate 6-Letter Watch Code'),
                          ),
                        ],
                        if (generatedCode != null) ...[
                          const SizedBox(height: 12),
                          Container(
                            padding: const EdgeInsets.all(14),
                            decoration: BoxDecoration(
                              color: const Color(0xFF0C4A6E)
                                  .withValues(alpha: 0.35),
                              borderRadius: BorderRadius.circular(14),
                              border: Border.all(color: const Color(0xFF38BDF8)),
                            ),
                            child: Column(
                              children: [
                                const Text(
                                  'Enter this code on the watch (valid 15 min):',
                                  style: TextStyle(
                                      fontSize: 12, color: Colors.white70),
                                ),
                                const SizedBox(height: 4),
                                Text(
                                  generatedCode!.formattedCode,
                                  style: const TextStyle(
                                    fontSize: 28,
                                    fontWeight: FontWeight.w900,
                                    letterSpacing: 4,
                                    color: Colors.white,
                                  ),
                                ),
                                TextButton.icon(
                                  onPressed: () {
                                    Clipboard.setData(
                                      ClipboardData(text: generatedCode!.code),
                                    );
                                    _toast('Watch code copied!');
                                  },
                                  icon: const Icon(Icons.copy, size: 16),
                                  label: const Text('Copy Code'),
                                ),
                              ],
                            ),
                          ),
                        ],
                        const SizedBox(height: 12),
                        if (member.watches.isEmpty)
                          const Text(
                            'No watches paired yet.',
                            style:
                                TextStyle(fontSize: 13, color: Colors.white54),
                          )
                        else
                          for (final w in member.watches)
                            Card(
                              child: ListTile(
                                leading: const Icon(Icons.watch,
                                    color: Color(0xFF38BDF8)),
                                title: Text(w.label),
                                subtitle: Text(
                                  [
                                    w.platformTitle,
                                    if (w.batteryPct != null)
                                      '${w.batteryPct!.round()}%',
                                    if (w.heartRateBpm != null)
                                      '${w.heartRateBpm} bpm',
                                  ].join(' · '),
                                ),
                                trailing: canEdit
                                    ? IconButton(
                                        icon: const Icon(Icons.delete_outline),
                                        onPressed: () async {
                                          await _client.unpairWatch(
                                            circle.id,
                                            w.id,
                                          );
                                          await _loadCircles(silent: true);
                                          if (ctx.mounted) {
                                            Navigator.of(ctx).pop();
                                          }
                                          _toast('Watch unpaired.');
                                        },
                                      )
                                    : null,
                              ),
                            ),
                      ],
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      );
    } finally {
      expectedPlaceCtrl.dispose();
      expectedTimeCtrl.dispose();
      bloodCtrl.dispose();
      allergyCtrl.dispose();
      medsCtrl.dispose();
      docCtrl.dispose();
      notesCtrl.dispose();
    }
  }

  Future<void> _showDriverSafetySheet(
    CircleDetail circle,
    CircleMember member,
  ) async {
    var enabled = member.teenDriverEnabled;
    var maxSpeed = member.maxSpeedMph ?? 70.0;
    var overLimit = member.speedOverLimitMph;
    var curfewEnabled = member.curfewEnabled;
    final curfewStart = member.curfewStart ?? '23:00';
    final curfewEnd = member.curfewEnd ?? '05:00';
    var saving = false;
    var loadingSummary = true;
    DrivingSummary? summary;
    String? loadError;

    void Function(void Function())? modalSetState;

    unawaited(
      _client
          .getDrivingSummary(circle.id, member.id, days: 7)
          .then((res) {
        summary = res;
        loadingSummary = false;
        modalSetState?.call(() {});
      }).catchError((Object err) {
        loadError = '$err';
        loadingSummary = false;
        modalSetState?.call(() {});
      }),
    );

    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: const Color(0xFF0D1321),
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(22)),
      ),
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setModalState) {
          modalSetState = setModalState;
          final score = summary?.safetyScore ?? 100;
          final scoreColor = score >= 85
              ? const Color(0xFF34D399)
              : score >= 70
                  ? Colors.amber
                  : Colors.redAccent;

          return SafeArea(
            child: Padding(
              padding: EdgeInsets.fromLTRB(
                20,
                16,
                20,
                24 + MediaQuery.of(ctx).viewInsets.bottom,
              ),
              child: ConstrainedBox(
                constraints: BoxConstraints(
                  maxHeight: MediaQuery.of(ctx).size.height * 0.82,
                ),
                child: SingleChildScrollView(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Row(
                        children: [
                          const Icon(Icons.speed, color: Colors.amber, size: 26),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  '${member.displayName} — Driving Safety',
                                  style: const TextStyle(
                                      fontSize: 18, fontWeight: FontWeight.bold),
                                ),
                                const Text(
                                  'Checks local road limits, Slow Zones, and highway caps',
                                  style: TextStyle(
                                      fontSize: 12, color: Colors.white60),
                                ),
                              ],
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 14),
                      if (loadingSummary)
                        const Padding(
                          padding: EdgeInsets.symmetric(vertical: 16),
                          child: Center(child: CircularProgressIndicator()),
                        )
                      else if (loadError != null)
                        Text(
                          loadError!,
                          style: const TextStyle(color: Colors.amber, fontSize: 13),
                        )
                      else if (summary != null) ...[
                        Row(
                          children: [
                            Expanded(
                              child: _DrivingMetricCard(
                                label: '7-Day Score',
                                value: '${summary!.safetyScore}/100',
                                color: scoreColor,
                              ),
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              child: _DrivingMetricCard(
                                label: 'Top Speed',
                                value: '${summary!.topSpeedMph.round()} mph',
                                color: Colors.white,
                              ),
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              child: _DrivingMetricCard(
                                label: 'Speed Alerts',
                                value: '${summary!.speedingCount}',
                                color: summary!.speedingCount > 0
                                    ? Colors.amber
                                    : const Color(0xFF34D399),
                              ),
                            ),
                          ],
                        ),
                      ],
                      if (circle.isPayer) ...[
                        const SizedBox(height: 14),
                        Card(
                          child: Padding(
                            padding: const EdgeInsets.all(12),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                SwitchListTile(
                                  contentPadding: EdgeInsets.zero,
                                  title: const Text(
                                    'Teen Driver Speed Alerts',
                                    style: TextStyle(
                                        fontSize: 15, fontWeight: FontWeight.bold),
                                  ),
                                  subtitle: const Text(
                                    'Notify the Circle when speeding on roads or Slow Zones',
                                    style: TextStyle(fontSize: 12),
                                  ),
                                  value: enabled,
                                  onChanged: (v) =>
                                      setModalState(() => enabled = v),
                                ),
                                if (enabled) ...[
                                  const SizedBox(height: 6),
                                  const Text(
                                    'Highway / Max Speed Cap',
                                    style: TextStyle(
                                        fontSize: 12, color: Colors.white70),
                                  ),
                                  const SizedBox(height: 6),
                                  Wrap(
                                    spacing: 8,
                                    children: [
                                      for (final cap in const [65.0, 70.0, 75.0, 80.0])
                                        ChoiceChip(
                                          label: Text('${cap.round()} mph'),
                                          selected: (maxSpeed - cap).abs() < 1,
                                          onSelected: (_) =>
                                              setModalState(() => maxSpeed = cap),
                                        ),
                                    ],
                                  ),
                                  const SizedBox(height: 10),
                                  const Text(
                                    'Alert When Over Road Speed Limit By',
                                    style: TextStyle(
                                        fontSize: 12, color: Colors.white70),
                                  ),
                                  const SizedBox(height: 6),
                                  Wrap(
                                    spacing: 8,
                                    children: [
                                      for (final buf in const [5.0, 10.0, 15.0])
                                        ChoiceChip(
                                          label: Text('+${buf.round()} mph'),
                                          selected: (overLimit - buf).abs() < 1,
                                          onSelected: (_) =>
                                              setModalState(() => overLimit = buf),
                                        ),
                                    ],
                                  ),
                                  const SizedBox(height: 6),
                                  SwitchListTile(
                                    contentPadding: EdgeInsets.zero,
                                    title: const Text(
                                      'Late-Night Driving Alert',
                                      style: TextStyle(fontSize: 14),
                                    ),
                                    subtitle: Text(
                                      'Alert if driving between $curfewStart and $curfewEnd',
                                      style: const TextStyle(fontSize: 12),
                                    ),
                                    value: curfewEnabled,
                                    onChanged: (v) =>
                                        setModalState(() => curfewEnabled = v),
                                  ),
                                ],
                                const SizedBox(height: 8),
                                SizedBox(
                                  width: double.infinity,
                                  child: FilledButton(
                                    onPressed: saving
                                        ? null
                                        : () async {
                                            setModalState(() => saving = true);
                                            try {
                                              await _client.updateDriverSafety(
                                                circleId: circle.id,
                                                memberId: member.id,
                                                teenDriverEnabled: enabled,
                                                maxSpeedMph: maxSpeed,
                                                speedOverLimitMph: overLimit,
                                                curfewEnabled: curfewEnabled,
                                                curfewStart: curfewStart,
                                                curfewEnd: curfewEnd,
                                              );
                                              await _loadCircles(silent: true);
                                              if (ctx.mounted) {
                                                Navigator.of(ctx).pop();
                                              }
                                              _toast(
                                                enabled
                                                    ? 'Teen Driver Safety saved for ${member.displayName}.'
                                                    : 'Teen Driver Safety turned off for ${member.displayName}.',
                                              );
                                            } catch (e) {
                                              setModalState(() => saving = false);
                                              _toast('$e');
                                            }
                                          },
                                    style: FilledButton.styleFrom(
                                      backgroundColor: const Color(0xFF10B981),
                                      foregroundColor: const Color(0xFF022C22),
                                      padding: const EdgeInsets.symmetric(vertical: 13),
                                    ),
                                    child: Text(
                                      saving ? 'Saving…' : 'Save Driving Rules',
                                      style: const TextStyle(
                                          fontSize: 15, fontWeight: FontWeight.bold),
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ],
                      if (summary != null) ...[
                        const SizedBox(height: 14),
                        const Text(
                          'Recent Speeding & Curfew Alerts (7 Days)',
                          style: TextStyle(
                              fontSize: 14, fontWeight: FontWeight.bold),
                        ),
                        const SizedBox(height: 6),
                        if (summary!.incidents.isEmpty)
                          const Card(
                            child: Padding(
                              padding: EdgeInsets.all(14),
                              child: Text(
                                'No speeding alerts in the last 7 days — great driving!',
                                style: TextStyle(
                                    fontSize: 13, color: Color(0xFF34D399)),
                              ),
                            ),
                          )
                        else
                          for (final inc in summary!.incidents)
                            Card(
                              child: ListTile(
                                dense: true,
                                leading: const Icon(
                                  Icons.warning_amber_rounded,
                                  color: Colors.amber,
                                ),
                                title: Text(
                                  inc.message,
                                  style: const TextStyle(fontSize: 13),
                                ),
                                subtitle: Text(
                                  [
                                    if (inc.roadOrZone != null &&
                                        inc.roadOrZone!.isNotEmpty)
                                      inc.roadOrZone!,
                                    _relativeTime(inc.createdAt),
                                  ].join(' · '),
                                  style: const TextStyle(fontSize: 11),
                                ),
                                trailing: inc.lat != null && inc.lon != null
                                    ? const Icon(Icons.map_outlined, size: 18)
                                    : null,
                                onTap: inc.lat != null && inc.lon != null
                                    ? () {
                                        Navigator.of(ctx).pop();
                                        setState(() {
                                          _focusLat = inc.lat;
                                          _focusLon = inc.lon;
                                          _focusSeq += 1;
                                          _tabIndex = 0;
                                        });
                                      }
                                    : null,
                              ),
                            ),
                      ],
                    ],
                  ),
                ),
              ),
            ),
          );
        },
      ),
    );
  }

  Future<void> _handleStorePurchases(List<PurchaseDetails> purchases) async {
    for (final p in purchases) {
      if (p.status == PurchaseStatus.purchased ||
          p.status == PurchaseStatus.restored) {
        try {
          final store = Platform.isIOS || Platform.isMacOS ? 'apple' : 'google';
          await _client.verifyStorePurchase(
            store: store,
            productId: p.productID,
            transactionId: store == 'apple' ? p.purchaseID : null,
            purchaseToken:
                store == 'google' ? p.verificationData.serverVerificationData : null,
          );
          await _storeBilling.completePurchase(p);
          await _loadCircles();
          _toast('Your Circle plan is now active for the whole group!');
        } catch (e) {
          _toast('Could not verify purchase: $e');
        }
      } else if (p.status == PurchaseStatus.error) {
        _toast(p.error?.message ?? 'Purchase failed');
      }
    }
  }

  Future<void> _signInWithBrowser() async {
    final hubUrl = _hubUrlCtrl.text.trim().isEmpty
        ? kDefaultHubUrl
        : _hubUrlCtrl.text.trim();
    await _persistConfig(_config.copyWith(hubBaseUrl: hubUrl));
    setState(() => _busy = true);
    try {
      final platform = Platform.isIOS
          ? 'ios'
          : Platform.isAndroid
              ? 'android'
              : Platform.isMacOS
                  ? 'macos'
                  : Platform.isWindows
                      ? 'windows'
                      : 'linux';
      final start = await _client.startMobileBrowserAuth(
        deviceName: Platform.localHostname,
        platform: platform,
      );
      final outcome = await NativeAuthBrowser.openUrl(
        url: start.authUrl,
        callbackScheme: start.callbackScheme,
      );
      if (outcome == BrowserAuthOutcome.cancelled) {
        _toast('Sign-in was cancelled.');
        return;
      }

      var consecutiveErrors = 0;
      for (var i = 0; i < 60; i++) {
        if (i > 0) {
          await Future<void>.delayed(const Duration(seconds: 2));
        }
        ({bool completed, String token, String email, String displayName}) poll;
        try {
          poll = await _client.pollMobileBrowserAuth(
            state: start.state,
            pollToken: start.pollToken,
          );
          consecutiveErrors = 0;
        } on CircleApiException catch (err) {
          if (err.statusCode == 401 || err.statusCode == 404) rethrow;
          consecutiveErrors += 1;
          if (consecutiveErrors >= 5) rethrow;
          continue;
        } catch (_) {
          consecutiveErrors += 1;
          if (consecutiveErrors >= 5) rethrow;
          continue;
        }
        if (poll.completed && poll.token.isNotEmpty) {
          await _persistConfig(
            _config.copyWith(
              hubToken: poll.token,
              email: poll.email,
              displayName: poll.displayName,
            ),
          );
          await _loadCircles();
          _startTimers();
          _toast('Welcome, ${poll.displayName.isNotEmpty ? poll.displayName : poll.email}!');
          return;
        }
      }
      _toast('Sign-in timed out — please tap Sign In again.');
    } catch (e) {
      _toast('Could not sign in right now. Please try again. ($e)');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _signInWithPassword() async {
    final hubUrl = _hubUrlCtrl.text.trim().isEmpty
        ? kDefaultHubUrl
        : _hubUrlCtrl.text.trim();
    await _persistConfig(_config.copyWith(hubBaseUrl: hubUrl));
    setState(() => _busy = true);
    try {
      final res = _passwordSignUp
          ? await _client.registerWithPassword(
              email: _emailCtrl.text.trim(),
              password: _passwordCtrl.text,
              displayName: _nameCtrl.text.trim(),
            )
          : await _client.loginWithPassword(
              email: _emailCtrl.text.trim(),
              password: _passwordCtrl.text,
            );
      await _persistConfig(
        _config.copyWith(
          hubToken: res.token,
          email: res.email,
          displayName: res.displayName,
        ),
      );
      _passwordCtrl.clear();
      await _loadCircles();
      _startTimers();
      _toast('Signed in as ${res.email}');
    } catch (e) {
      _toast('$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _ensureBackgroundCheckinEnrolled(CircleDetail circle) async {
    if (!_bgService.isMobile) return;
    final needsToken = _config.checkinToken.isEmpty ||
        (circle.myNodeId != null && _config.nodeId != circle.myNodeId);
    if (!needsToken) return;
    try {
      final tok = await _client.refreshDeviceCheckinToken(circle.id);
      await _syncNativeBackgroundCheckin(
        checkinToken: tok.checkinToken,
        nodeId: tok.nodeId,
        clientGroup: tok.clientGroup,
        displayName: _config.displayName.isEmpty ? 'Me' : _config.displayName,
        enabled: circle.mySharingEnabled,
      );
    } catch (_) {}
  }

  Future<void> _loadCircles({bool silent = false}) async {
    if (!silent) setState(() => _busy = true);
    try {
      final list = await _client.listCircles();
      if (!mounted) return;
      final selectedId = list.any((c) => c.id == _config.activeCircleId)
          ? _config.activeCircleId
          : (list.isNotEmpty ? list.first.id : '');
      setState(() {
        _circles = list;
        _config = _config.copyWith(activeCircleId: selectedId);
      });
      if (_activeCircle != null) {
        unawaited(_ensureBackgroundCheckinEnrolled(_activeCircle!));
      }
    } catch (e) {
      if (!silent) _toast('$e');
    } finally {
      if (!silent && mounted) setState(() => _busy = false);
    }
  }

  Future<void> _syncNativeBackgroundCheckin({
    required String checkinToken,
    required String nodeId,
    required String clientGroup,
    required String displayName,
    bool? enabled,
  }) async {
    final bgEnabled = enabled ?? _config.backgroundSharingEnabled;
    await _persistConfig(
      _config.copyWith(
        checkinToken: checkinToken,
        nodeId: nodeId,
        clientGroup: clientGroup,
        backgroundSharingEnabled: bgEnabled,
      ),
    );
    final st = await _bgService.configureCheckin(
      enabled: bgEnabled,
      hubBaseUrl: _config.restBaseUrl,
      checkinToken: checkinToken,
      nodeId: nodeId,
      clientGroup: clientGroup,
      displayName: displayName,
    );
    if (mounted) setState(() => _bgStatus = st);
  }

  Future<void> _createCircle() async {
    final name = _circleNameCtrl.text.trim();
    if (name.isEmpty) {
      _toast('Give your Circle a name, like "Smith Family".');
      return;
    }
    setState(() => _busy = true);
    try {
      final res = await _client.createCircle(
        name: name,
        displayName: _config.displayName,
        platform: Platform.isAndroid ? 'android' : 'ios',
      );
      _circleNameCtrl.clear();
      await _syncNativeBackgroundCheckin(
        checkinToken: res.checkinToken,
        nodeId: res.nodeId,
        clientGroup: res.clientGroup,
        displayName: _config.displayName.isEmpty ? 'Me' : _config.displayName,
        enabled: true,
      );
      await _persistConfig(_config.copyWith(activeCircleId: res.circle.id));
      await _loadCircles();
      _toast('Created "${res.circle.name}"! Share code ${res.circle.inviteCode} with your family.');
    } catch (e) {
      _toast('$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _joinCircle() async {
    final code = _inviteCodeCtrl.text
        .replaceAll(RegExp(r'[^A-Za-z0-9]'), '')
        .toUpperCase();
    if (code.length != 6) {
      _toast('Please type the 6-letter code your family sent you.');
      return;
    }
    setState(() => _busy = true);
    try {
      final res = await _client.joinCircle(
        inviteCode: code,
        displayName: _config.displayName,
        platform: Platform.isAndroid ? 'android' : 'ios',
      );
      _inviteCodeCtrl.clear();
      setState(() {
        _invitePreview = null;
        _invitePreviewError = null;
      });
      await _syncNativeBackgroundCheckin(
        checkinToken: res.checkinToken,
        nodeId: res.nodeId,
        clientGroup: res.clientGroup,
        displayName: _config.displayName.isEmpty ? 'Me' : _config.displayName,
        enabled: true,
      );
      await _persistConfig(_config.copyWith(activeCircleId: res.circle.id));
      await _loadCircles();
      _toast('You joined "${res.circle.name}" for free!');
    } catch (e) {
      _toast('$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _checkinNow({String kind = 'checkin', String? note}) async {
    final circle = _activeCircle;
    if (circle == null) return;
    setState(() => _busy = true);
    try {
      final gps = await _bgService.fetchCurrentGps(requestPermission: true);
      if (gps == null) {
        final bgRes = await _bgService.sendBackgroundCheckinNow();
        await _loadCircles(silent: true);
        _toast(bgRes.message);
      } else {
        final zone = await _client.checkin(
          circleId: circle.id,
          lat: gps.lat,
          lon: gps.lon,
          accuracyM: gps.accuracyM,
          batteryPct: _bgStatus?.batteryPct,
          charging: _bgStatus?.charging,
          kind: kind,
          note: note ?? (kind == 'sos' ? 'needs help right now!' : 'Made it safely ✓'),
        );
        setState(() {
          _focusLat = gps.lat;
          _focusLon = gps.lon;
          _focusSeq += 1;
        });
        await _loadCircles(silent: true);
        _toast(
          kind == 'sos'
              ? 'Emergency SOS sent to everyone in ${circle.name}!'
              : zone != null
                  ? 'Updated! Your family sees you at $zone.'
                  : 'Your location is updated on the family map.',
        );
      }
    } catch (e) {
      _toast('Could not update location: $e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _loadMemberTrail(CircleMember member) async {
    final circle = _activeCircle;
    if (circle == null) return;
    setState(() => _busy = true);
    try {
      final pts = await _client.getMemberHistory(circle.id, member.id, hours: 24);
      setState(() {
        _activeTrail = pts;
        _trailMemberName = member.displayName;
        if (pts.isNotEmpty) {
          _focusLat = pts.last.lat;
          _focusLon = pts.last.lon;
          _focusSeq += 1;
        }
        _tabIndex = 0;
      });
      _toast(
        pts.isEmpty
            ? 'No stops recorded for ${member.displayName} in the last 24 hours yet.'
            : "Showing ${member.displayName}'s route (${pts.length} stops).",
      );
    } catch (e) {
      _toast('$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _addPlaceHere([String? presetName]) async {
    final circle = _activeCircle;
    final name = (presetName ?? _placeNameCtrl.text).trim();
    if (circle == null || name.isEmpty) {
      _toast('Type a Place name like "Home" or "School" first.');
      return;
    }
    setState(() => _busy = true);
    try {
      final gps = await _bgService.fetchCurrentGps(requestPermission: true);
      final lat = gps?.lat ?? _myLocation(circle)?.lat ?? 37.7749;
      final lon = gps?.lon ?? _myLocation(circle)?.lon ?? -122.4194;
      await _client.createPlace(
        circleId: circle.id,
        name: name,
        lat: lat,
        lon: lon,
        radiusM: _newPlaceRadiusM,
        maxSpeedMph: _newPlaceMaxSpeedMph,
      );
      final savedLimit = _newPlaceMaxSpeedMph;
      _placeNameCtrl.clear();
      setState(() => _newPlaceMaxSpeedMph = null);
      await _loadCircles(silent: true);
      _toast(
        savedLimit != null
            ? 'Saved "$name" with a ${savedLimit.round()} mph Slow Zone!'
            : 'Saved "$name"! You will get alerts when family arrives or leaves.',
      );
    } catch (e) {
      _toast('$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _upgradePlan(CirclePlanSpec spec) async {
    final sku = _yearlyBilling ? spec.yearlySku : spec.monthlySku;
    final storeProduct = _storeProducts[sku];
    if (storeProduct != null) {
      await _storeBilling.buySubscription(storeProduct);
      return;
    }
    try {
      final url = await _client.startStripeCheckout(
        plan: spec.tier,
        interval: _yearlyBilling ? 'year' : 'month',
        circleId: _activeCircle?.id,
      );
      if (url.isNotEmpty) {
        await NativeAuthBrowser.openUrl(url: url);
      }
    } catch (e) {
      _toast('$e');
    }
  }

  void _copyInviteMessage(CircleDetail circle) {
    final text =
        'Join our private "${circle.name}" family map on Meerkat Circle — it is completely free for you! '
        'Open https://meerkatcircle.app/join?code=${circle.inviteCode} or enter code ${circle.inviteCode}.';
    Clipboard.setData(ClipboardData(text: text));
    _toast('Copied ready-to-text invite message! Paste it in Messages or WhatsApp.');
  }

  void _showAddOrJoinDialog() {
    showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: const Color(0xFF0D1321),
        title: const Text('Join or Start a Circle'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Text('Have a 6-letter invite code? Join free:',
                  style: TextStyle(fontSize: 13, color: Color(0xFF34D399))),
              const SizedBox(height: 8),
              TextField(
                controller: _inviteCodeCtrl,
                maxLength: 6,
                textCapitalization: TextCapitalization.characters,
                decoration: const InputDecoration(
                  hintText: 'MK7F4Q',
                  border: OutlineInputBorder(),
                ),
              ),
              FilledButton(
                onPressed: () {
                  Navigator.of(ctx).pop();
                  unawaited(_joinCircle());
                },
                child: const Text('Join Circle Free'),
              ),
              const Divider(height: 28),
              const Text('Or start a new Circle:',
                  style: TextStyle(fontSize: 13, color: Colors.white70)),
              const SizedBox(height: 8),
              TextField(
                controller: _circleNameCtrl,
                decoration: const InputDecoration(
                  hintText: 'e.g. Weekend Road Trip',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 10),
              OutlinedButton(
                onPressed: () {
                  Navigator.of(ctx).pop();
                  unawaited(_createCircle());
                },
                child: const Text('Start New Circle'),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _signOut() async {
    _refreshTimer?.cancel();
    _foregroundLocationTimer?.cancel();
    await _persistConfig(
      CircleConnectionConfig(hubBaseUrl: _config.restBaseUrl),
    );
    setState(() {
      _circles = const [];
      _activeTrail = const [];
    });
  }

  @override
  Widget build(BuildContext context) {
    if (!_config.isSignedIn) {
      return _buildSignInScreen();
    }
    if (_circles.isEmpty) {
      return _buildOnboardingScreen();
    }
    final circle = _activeCircle!;
    return Scaffold(
      appBar: AppBar(
        title: DropdownButtonHideUnderline(
          child: DropdownButton<String>(
            value: circle.id,
            dropdownColor: const Color(0xFF0D1321),
            items: [
              for (final c in _circles)
                DropdownMenuItem(
                  value: c.id,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(c.name,
                          style: const TextStyle(
                              fontSize: 16, fontWeight: FontWeight.bold)),
                      Text(
                        '${c.memberCount} of ${c.maxMembers} people · Code ${c.inviteCode}',
                        style: const TextStyle(fontSize: 11, color: Colors.white70),
                      ),
                    ],
                  ),
                ),
            ],
            onChanged: (nextId) {
              if (nextId == null) return;
              setState(() {
                _config = _config.copyWith(activeCircleId: nextId);
                _activeTrail = const [];
                _trailMemberName = null;
              });
              final nextCircle = _activeCircle;
              if (nextCircle != null) {
                unawaited(_ensureBackgroundCheckinEnrolled(nextCircle));
              }
            },
          ),
        ),
        actions: [
          IconButton(
            icon: const Icon(Icons.add_circle_outline),
            tooltip: 'Join or Start Another Circle',
            onPressed: _showAddOrJoinDialog,
          ),
          IconButton(
            icon: const Icon(Icons.refresh),
            tooltip: 'Refresh Map',
            onPressed: _busy ? null : () => _loadCircles(),
          ),
        ],
      ),
      body: IndexedStack(
        index: _tabIndex,
        children: [
          _buildMapTab(circle),
          _buildPeopleTab(circle),
          _buildPlacesTab(circle),
          _buildCircleSettingsTab(circle),
        ],
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tabIndex,
        onDestinationSelected: (i) => setState(() => _tabIndex = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.map_outlined), label: 'Map'),
          NavigationDestination(icon: Icon(Icons.people_outline), label: 'Family'),
          NavigationDestination(icon: Icon(Icons.home_outlined), label: 'Places'),
          NavigationDestination(icon: Icon(Icons.settings_outlined), label: 'Settings'),
        ],
      ),
    );
  }

  Widget _buildSignInScreen() {
    return Scaffold(
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 28),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const SizedBox(height: 16),
              const Icon(Icons.location_on_rounded, size: 60, color: Color(0xFF10B981)),
              const SizedBox(height: 14),
              const Text(
                'Meerkat Circle',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 30, fontWeight: FontWeight.w800),
              ),
              const SizedBox(height: 10),
              const Text(
                'See where your family and close friends are — safely, privately, and with zero ads.',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 15, color: Colors.white70, height: 1.4),
              ),
              const SizedBox(height: 22),
              const Card(
                child: Padding(
                  padding: EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      _TrustRow(
                        icon: Icons.card_giftcard,
                        text: 'Only 1 person pays — everyone else joins completely free',
                      ),
                      SizedBox(height: 10),
                      _TrustRow(
                        icon: Icons.lock_outline,
                        text: 'Private & ad-free — we never sell your location',
                      ),
                      SizedBox(height: 10),
                      _TrustRow(
                        icon: Icons.visibility_off_outlined,
                        text: 'Pause your own location sharing in 1 tap anytime',
                      ),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 24),
              FilledButton.icon(
                onPressed: _busy ? null : _signInWithBrowser,
                icon: const Icon(Icons.login, size: 22),
                label: Text(
                  _busy
                      ? 'Opening Sign-In…'
                      : 'Sign In or Create Free Account',
                  style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                ),
                style: FilledButton.styleFrom(
                  backgroundColor: const Color(0xFF10B981),
                  foregroundColor: const Color(0xFF022C22),
                  padding: const EdgeInsets.symmetric(vertical: 17),
                ),
              ),
              const SizedBox(height: 8),
              const Text(
                'Sign in with Google, Passkey, email code, or password.',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 13, color: Colors.white60),
              ),
              const SizedBox(height: 6),
              Wrap(
                alignment: WrapAlignment.center,
                spacing: 4,
                children: [
                  TextButton(
                    onPressed: () => unawaited(
                      NativeAuthBrowser.openUrl(
                        url: 'https://meerkatcircle.app/privacy',
                      ),
                    ),
                    child: const Text(
                      'Privacy Policy',
                      style: TextStyle(fontSize: 12, color: Color(0xFF34D399)),
                    ),
                  ),
                  TextButton(
                    onPressed: () => unawaited(
                      NativeAuthBrowser.openUrl(
                        url: 'https://meerkatcircle.app/terms',
                      ),
                    ),
                    child: const Text(
                      'Terms of Service',
                      style: TextStyle(fontSize: 12, color: Color(0xFF34D399)),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              TextButton(
                onPressed: () =>
                    setState(() => _showAdvancedAuth = !_showAdvancedAuth),
                child: Text(
                  _showAdvancedAuth
                      ? 'Hide email & server options'
                      : 'Use email & password instead',
                  style: const TextStyle(fontSize: 13, color: Colors.white54),
                ),
              ),
              if (_showAdvancedAuth) ...[
                const SizedBox(height: 8),
                if (_passwordSignUp) ...[
                  TextField(
                    controller: _nameCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Your Name',
                      border: OutlineInputBorder(),
                    ),
                  ),
                  const SizedBox(height: 12),
                ],
                TextField(
                  controller: _emailCtrl,
                  keyboardType: TextInputType.emailAddress,
                  decoration: const InputDecoration(
                    labelText: 'Email Address',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: _passwordCtrl,
                  obscureText: true,
                  decoration: const InputDecoration(
                    labelText: 'Password',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: _hubUrlCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Server Address (optional)',
                    hintText: kDefaultHubUrl,
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 12),
                OutlinedButton(
                  onPressed: _busy ? null : _signInWithPassword,
                  style: OutlinedButton.styleFrom(
                    padding: const EdgeInsets.symmetric(vertical: 14),
                  ),
                  child: Text(
                    _passwordSignUp ? 'Create Free Account' : 'Sign In',
                    style: const TextStyle(fontSize: 15),
                  ),
                ),
                TextButton(
                  onPressed: () =>
                      setState(() => _passwordSignUp = !_passwordSignUp),
                  child: Text(_passwordSignUp
                      ? 'Already have an account? Sign in'
                      : 'Need a new email account? Sign up'),
                ),
              ],
              if (_statusMessage != null)
                Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: Text(
                    _statusMessage!,
                    textAlign: TextAlign.center,
                    style: const TextStyle(fontSize: 13, color: Colors.amber),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildOnboardingScreen() {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Meerkat Circle'),
        actions: [
          IconButton(
            icon: const Icon(Icons.logout),
            tooltip: 'Sign Out',
            onPressed: _signOut,
          ),
        ],
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text(
              'Let\'s connect you with your family',
              style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 6),
            const Text(
              'Did someone text you a 6-letter code? Enter it below to join free — or start a new family circle.',
              style: TextStyle(fontSize: 14, color: Colors.white70, height: 1.4),
            ),
            const SizedBox(height: 18),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(18),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Text(
                      'Join a Family Circle (Free)',
                      style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 6),
                    const Text(
                      'Type the 6-letter code your family sent you. You will never be asked for a credit card.',
                      style: TextStyle(fontSize: 13, color: Colors.white70),
                    ),
                    const SizedBox(height: 14),
                    TextField(
                      controller: _inviteCodeCtrl,
                      maxLength: 6,
                      textCapitalization: TextCapitalization.characters,
                      textAlign: TextAlign.center,
                      onChanged: (v) => unawaited(_onInviteCodeChanged(v)),
                      style: const TextStyle(
                        fontSize: 28,
                        fontWeight: FontWeight.w800,
                        letterSpacing: 7,
                      ),
                      decoration: const InputDecoration(
                        hintText: 'MK7F4Q',
                        border: OutlineInputBorder(),
                      ),
                    ),
                    if (_invitePreview != null)
                      Container(
                        margin: const EdgeInsets.only(bottom: 12),
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: const Color(0xFF064E3B).withValues(alpha: 0.45),
                          borderRadius: BorderRadius.circular(12),
                          border: Border.all(color: const Color(0xFF10B981)),
                        ),
                        child: Text(
                          '✓ Joining "${_invitePreview!.circleName}"\n'
                          'Invited by ${_invitePreview!.organizerName} · Always Free for you',
                          style: const TextStyle(fontSize: 13, height: 1.4),
                        ),
                      ),
                    if (_invitePreviewError != null)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 10),
                        child: Text(
                          _invitePreviewError!,
                          style: const TextStyle(fontSize: 13, color: Colors.amber),
                        ),
                      ),
                    FilledButton(
                      onPressed: _busy ? null : _joinCircle,
                      style: FilledButton.styleFrom(
                        backgroundColor: const Color(0xFF10B981),
                        foregroundColor: const Color(0xFF022C22),
                        padding: const EdgeInsets.symmetric(vertical: 15),
                      ),
                      child: const Text(
                        'Join Circle for Free',
                        style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                      ),
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 16),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(18),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Text(
                      'Start Your Own Circle',
                      style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 6),
                    const Text(
                      'Try free with 2 people, or cover up to 6 people for \$4.99/mo (\$49/yr) or up to 15 people for \$8.99/mo (\$89/yr). Only you pay.',
                      style: TextStyle(fontSize: 13, color: Colors.white70, height: 1.4),
                    ),
                    const SizedBox(height: 14),
                    TextField(
                      controller: _circleNameCtrl,
                      decoration: const InputDecoration(
                        labelText: 'Family or Group Name (e.g. Rivera Family)',
                        border: OutlineInputBorder(),
                      ),
                    ),
                    const SizedBox(height: 14),
                    OutlinedButton(
                      onPressed: _busy ? null : _createCircle,
                      style: OutlinedButton.styleFrom(
                        padding: const EdgeInsets.symmetric(vertical: 15),
                      ),
                      child: const Text(
                        'Create Circle & Get Invite Code',
                        style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildMapTab(CircleDetail circle) {
    final myLoc = _myLocation(circle);
    return Padding(
      padding: const EdgeInsets.all(10),
      child: Column(
        children: [
          // Clear, unmistakable action bar for all ages
          Row(
            children: [
              Expanded(
                flex: 3,
                child: FilledButton.icon(
                  onPressed: _busy ? null : _showCheckinOptionsSheet,
                  style: FilledButton.styleFrom(
                    backgroundColor: const Color(0xFF10B981),
                    foregroundColor: const Color(0xFF022C22),
                    padding: const EdgeInsets.symmetric(vertical: 12),
                  ),
                  icon: const Icon(Icons.my_location, size: 18),
                  label: const Text('I\'m Here',
                      style: TextStyle(fontSize: 14, fontWeight: FontWeight.bold)),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                flex: 3,
                child: OutlinedButton.icon(
                  onPressed: _busy
                      ? null
                      : () async {
                          final next = !circle.mySharingEnabled;
                          await _client.setSharingEnabled(circle.id, next);
                          if (_config.checkinToken.isNotEmpty) {
                            await _syncNativeBackgroundCheckin(
                              checkinToken: _config.checkinToken,
                              nodeId: _config.nodeId,
                              clientGroup: _config.clientGroup,
                              displayName: _config.displayName.isEmpty
                                  ? 'Me'
                                  : _config.displayName,
                              enabled: next,
                            );
                          }
                          await _loadCircles(silent: true);
                          _toast(
                            next
                                ? 'Location sharing is ON — your family can see you.'
                                : 'Location sharing is PAUSED — you are hidden from the map.',
                          );
                        },
                  style: OutlinedButton.styleFrom(
                    padding: const EdgeInsets.symmetric(vertical: 12),
                    foregroundColor:
                        circle.mySharingEnabled ? const Color(0xFF34D399) : Colors.amber,
                  ),
                  icon: Icon(
                    circle.mySharingEnabled ? Icons.visibility : Icons.visibility_off,
                    size: 18,
                  ),
                  label: Text(
                    circle.mySharingEnabled ? 'Sharing: ON' : 'Sharing: OFF',
                    style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              OutlinedButton(
                onPressed: _busy ? null : () => _confirmAndSendSos(circle),
                style: OutlinedButton.styleFrom(
                  foregroundColor: Colors.redAccent,
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                ),
                child: const Text('SOS',
                    style: TextStyle(fontSize: 13, fontWeight: FontWeight.bold)),
              ),
            ],
          ),
          if (!circle.mySharingEnabled)
            Container(
              width: double.infinity,
              margin: const EdgeInsets.only(top: 6),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
              decoration: BoxDecoration(
                color: Colors.amber.withValues(alpha: 0.14),
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: Colors.amber.withValues(alpha: 0.4)),
              ),
              child: const Text(
                'Your location is paused. Tap "Sharing: OFF" anytime to share again.',
                style: TextStyle(fontSize: 12, color: Colors.amber),
              ),
            ),
          if (_trailMemberName != null)
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Chip(
                label: Text(
                  "Showing $_trailMemberName's route (${_activeTrail.length} stops)",
                  style: const TextStyle(fontSize: 12),
                ),
                onDeleted: () => setState(() {
                  _activeTrail = const [];
                  _trailMemberName = null;
                }),
              ),
            ),
          const SizedBox(height: 8),
          Expanded(
            child: OpenFreeMapView(
              members: circle.members,
              places: circle.places,
              trailPoints: _activeTrail,
              mapStyle: _config.mapStyle,
              focusLat: _focusLat,
              focusLon: _focusLon,
              focusSeq: _focusSeq,
              onToggleStyle: () {
                final next = _config.mapStyle == 'fiord' ? 'liberty' : 'fiord';
                unawaited(_persistConfig(_config.copyWith(mapStyle: next)));
              },
              onSelectMember: (m) => _showMemberDetailSheet(circle, m),
            ),
          ),
          const SizedBox(height: 8),
          SizedBox(
            height: 82,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              itemCount: circle.members.length,
              separatorBuilder: (_, _) => const SizedBox(width: 8),
              itemBuilder: (context, idx) {
                final m = circle.members[idx];
                final dist = _formatDistanceFrom(myLoc, m.location);
                return InkWell(
                  borderRadius: BorderRadius.circular(14),
                  onTap: () => _showMemberDetailSheet(circle, m),
                  child: Container(
                    width: 164,
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                    decoration: BoxDecoration(
                      color: const Color(0xFF0D1321),
                      borderRadius: BorderRadius.circular(14),
                      border: Border.all(color: const Color(0xFF1E293B)),
                    ),
                    child: Row(
                      children: [
                        CircleAvatar(
                          radius: 20,
                          backgroundColor: parseHexColor(m.avatarColor),
                          child: Text(
                            m.initials,
                            style: const TextStyle(
                                color: Colors.white,
                                fontSize: 12,
                                fontWeight: FontWeight.bold),
                          ),
                        ),
                        const SizedBox(width: 9),
                        Expanded(
                          child: Column(
                            mainAxisAlignment: MainAxisAlignment.center,
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                m.displayName.split(' ').first,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(
                                    fontSize: 13, fontWeight: FontWeight.bold),
                              ),
                              Text(
                                !m.sharingEnabled
                                    ? 'Paused'
                                    : m.location?.zone != null
                                        ? 'At ${m.location!.zone}'
                                        : (dist.isNotEmpty
                                            ? dist
                                            : _friendlyStatus(m.status)),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(
                                    fontSize: 11, color: Color(0xFF34D399)),
                              ),
                              Text(
                                [
                                  if (m.batteryPct != null)
                                    '${m.batteryPct!.round()}%${m.batteryCharging == true ? '⚡' : ''}',
                                  _relativeTime(m.location?.updatedAt ?? m.lastSeen),
                                ].join(' · '),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(
                                    fontSize: 10, color: Colors.white60),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                );
              },
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildPeopleTab(CircleDetail circle) {
    final myLoc = _myLocation(circle);
    final q = _peopleQuery.trim().toLowerCase();
    final filtered = q.isEmpty
        ? circle.members
        : circle.members
            .where((m) =>
                m.displayName.toLowerCase().contains(q) ||
                (m.location?.zone?.toLowerCase().contains(q) ?? false))
            .toList();

    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        Card(
          color: const Color(0xFF064E3B).withValues(alpha: 0.4),
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  'Invite Code: ${circle.formattedInviteCode}',
                  style: const TextStyle(
                      fontSize: 20, fontWeight: FontWeight.w800, color: Color(0xFF34D399)),
                ),
                const SizedBox(height: 4),
                Text(
                  '${circle.seatsRemaining} free seat(s) left — everyone you invite joins completely free.',
                  style: const TextStyle(fontSize: 13, color: Colors.white70),
                ),
                const SizedBox(height: 12),
                FilledButton.icon(
                  onPressed: () => _copyInviteMessage(circle),
                  style: FilledButton.styleFrom(
                    backgroundColor: const Color(0xFF10B981),
                    foregroundColor: const Color(0xFF022C22),
                    padding: const EdgeInsets.symmetric(vertical: 12),
                  ),
                  icon: const Icon(Icons.share, size: 18),
                  label: const Text('Copy Invite Text for Family',
                      style: TextStyle(fontSize: 14, fontWeight: FontWeight.bold)),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 10),
        TextField(
          onChanged: (v) => setState(() => _peopleQuery = v),
          decoration: const InputDecoration(
            prefixIcon: Icon(Icons.search),
            hintText: 'Search by name or Place (e.g. Home, School)…',
            border: OutlineInputBorder(),
          ),
        ),
        const SizedBox(height: 10),
        for (final m in filtered)
          Card(
            child: ListTile(
              contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
              onTap: () => _showMemberDetailSheet(circle, m),
              leading: CircleAvatar(
                radius: 22,
                backgroundColor: parseHexColor(m.avatarColor),
                child: Text(m.initials,
                    style: const TextStyle(
                        color: Colors.white, fontWeight: FontWeight.bold)),
              ),
              title: Wrap(
                spacing: 8,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Text(m.displayName,
                      style: const TextStyle(
                          fontSize: 16, fontWeight: FontWeight.bold)),
                  if (m.teenDriverEnabled)
                    Container(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 7, vertical: 2),
                      decoration: BoxDecoration(
                        color: Colors.amber.withValues(alpha: 0.18),
                        borderRadius: BorderRadius.circular(10),
                        border: Border.all(
                            color: Colors.amber.withValues(alpha: 0.55)),
                      ),
                      child: const Text(
                        'Teen Driver',
                        style: TextStyle(
                          fontSize: 10,
                          fontWeight: FontWeight.bold,
                          color: Colors.amber,
                        ),
                      ),
                    ),
                ],
              ),
              subtitle: Padding(
                padding: const EdgeInsets.only(top: 3),
                child: Text(
                  !m.sharingEnabled
                      ? 'Location paused right now'
                      : [
                          if (m.location?.zone != null) 'At ${m.location!.zone}',
                          if (_formatDistanceFrom(myLoc, m.location).isNotEmpty)
                            _formatDistanceFrom(myLoc, m.location),
                          if (m.location?.speedMph != null)
                            'Driving ${m.location!.speedMph} mph',
                          _relativeTime(m.location?.updatedAt ?? m.lastSeen),
                        ].join(' · '),
                  style: const TextStyle(fontSize: 13),
                ),
              ),
              trailing: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (m.batteryPct != null)
                    Padding(
                      padding: const EdgeInsets.only(right: 4),
                      child: Text(
                        '${m.batteryPct!.round()}%',
                        style: const TextStyle(fontSize: 12),
                      ),
                    ),
                  if (circle.isPayer || m.teenDriverEnabled)
                    IconButton(
                      icon: Icon(
                        Icons.speed,
                        color: m.teenDriverEnabled
                            ? Colors.amber
                            : Colors.white60,
                      ),
                      tooltip: 'Driving Safety',
                      onPressed: () =>
                          unawaited(_showDriverSafetySheet(circle, m)),
                    ),
                  IconButton(
                    icon: const Icon(Icons.my_location, color: Color(0xFF10B981)),
                    tooltip: 'Show on Map',
                    onPressed: m.location != null ? () => _focusMember(m) : null,
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }

  Widget _buildPlacesTab(CircleDetail circle) {
    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        if (circle.isPayer)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Save a Place (Arrive & Leave Alerts)',
                    style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
                  ),
                  const SizedBox(height: 4),
                  const Text(
                    'Tap a preset while you are there to get automatic alerts when family arrives or leaves.',
                    style: TextStyle(fontSize: 13, color: Colors.white70),
                  ),
                  const SizedBox(height: 12),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      for (final preset in const ['Home', 'School', 'Work', 'Gym'])
                        ActionChip(
                          label: Text('+ Save $preset Here',
                              style: const TextStyle(fontSize: 13)),
                          onPressed: _busy ? null : () => _addPlaceHere(preset),
                        ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  const Text('Area Size',
                      style: TextStyle(fontSize: 12, color: Colors.white70)),
                  const SizedBox(height: 6),
                  SegmentedButton<double>(
                    segments: const [
                      ButtonSegment(value: 100.0, label: Text('Home')),
                      ButtonSegment(value: 200.0, label: Text('School')),
                      ButtonSegment(value: 500.0, label: Text('Campus')),
                    ],
                    selected: {_newPlaceRadiusM},
                    onSelectionChanged: (s) =>
                        setState(() => _newPlaceRadiusM = s.first),
                  ),
                  const SizedBox(height: 12),
                  const Text(
                    'Slow Zone Speed Limit (optional for Teen Drivers)',
                    style: TextStyle(fontSize: 12, color: Colors.white70),
                  ),
                  const SizedBox(height: 6),
                  Wrap(
                    spacing: 8,
                    children: [
                      ChoiceChip(
                        label: const Text('No limit'),
                        selected: _newPlaceMaxSpeedMph == null,
                        onSelected: (_) =>
                            setState(() => _newPlaceMaxSpeedMph = null),
                      ),
                      for (final mph in const [20.0, 25.0, 35.0])
                        ChoiceChip(
                          label: Text('${mph.round()} mph'),
                          selected: _newPlaceMaxSpeedMph != null &&
                              (_newPlaceMaxSpeedMph! - mph).abs() < 1,
                          onSelected: (_) =>
                              setState(() => _newPlaceMaxSpeedMph = mph),
                        ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _placeNameCtrl,
                          decoration: const InputDecoration(
                            labelText: 'Or type custom Place name',
                            border: OutlineInputBorder(),
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      FilledButton(
                        onPressed: _busy ? null : () => _addPlaceHere(),
                        style: FilledButton.styleFrom(
                          padding: const EdgeInsets.symmetric(
                              horizontal: 18, vertical: 16),
                        ),
                        child: const Text('Save'),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        const SizedBox(height: 8),
        if (circle.places.isEmpty)
          const Padding(
            padding: EdgeInsets.all(24),
            child: Text(
              'No Saved Places yet. Add Home, School, or Work to get automatic arrival & departure alerts.',
              textAlign: TextAlign.center,
              style: TextStyle(fontSize: 14, color: Colors.white60),
            ),
          )
        else
          for (final p in circle.places)
            Card(
              child: ListTile(
                onTap: () {
                  setState(() {
                    _focusLat = p.lat;
                    _focusLon = p.lon;
                    _focusSeq += 1;
                    _tabIndex = 0;
                  });
                },
                leading: Icon(
                  p.maxSpeedMph != null
                      ? Icons.speed
                      : Icons.home_work_outlined,
                  color: p.maxSpeedMph != null
                      ? Colors.amber
                      : const Color(0xFF10B981),
                ),
                title: Text(p.name,
                    style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
                subtitle: Text(
                  [
                    'Alerts on arrive & leave',
                    '~${(p.radiusM * 3.28084).round()} ft zone',
                    if (p.maxSpeedMph != null)
                      'Slow Zone ${p.maxSpeedMph!.round()} mph',
                  ].join(' · '),
                  style: const TextStyle(fontSize: 12),
                ),
                trailing: circle.isPayer
                    ? IconButton(
                        icon: const Icon(Icons.delete_outline),
                        tooltip: 'Remove Place',
                        onPressed: () async {
                          await _client.deletePlace(circle.id, p.id);
                          await _loadCircles(silent: true);
                        },
                      )
                    : null,
              ),
            ),
      ],
    );
  }

  Widget _buildCircleSettingsTab(CircleDetail circle) {
    final locPerm = _bgStatus?.locationPermission ?? '';
    final alwaysOk = locPerm == 'always' || locPerm == 'granted';
    final isMac = Platform.isMacOS;

    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  isMac ? 'macOS Location Health' : 'Phone Location Health',
                  style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 17),
                ),
                const SizedBox(height: 6),
                Text(
                  isMac
                      ? 'Allow macOS Location Services so your family sees updated locations from this Mac.'
                      : 'Keep these on so your family sees updated locations even when your phone screen is off.',
                  style: const TextStyle(fontSize: 13, color: Colors.white70),
                ),
                const SizedBox(height: 12),
                _TrustRow(
                  icon: alwaysOk ? Icons.check_circle : Icons.info_outline,
                  text: alwaysOk
                      ? (isMac
                          ? 'Location Access: Allowed (macOS CoreLocation)'
                          : 'Location Access: Always On (works with screen off)')
                      : (isMac
                          ? 'Location Access: Click below to allow macOS Location Services'
                          : 'Location Access: Tap below to allow "Always"'),
                ),
                if (!isMac) ...[
                  const SizedBox(height: 8),
                  _TrustRow(
                    icon: Icons.schedule,
                    text: 'Last automatic update: ${_relativeTime(_bgStatus?.lastCheckinAt)}',
                  ),
                ],
                const SizedBox(height: 14),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    OutlinedButton(
                      onPressed: () async {
                        await _bgService.requestLocationAlways();
                        final st = await _bgService.getStatus();
                        if (mounted) setState(() => _bgStatus = st);
                      },
                      child: Text(isMac ? 'Allow Location' : 'Allow Always Location'),
                    ),
                    OutlinedButton(
                      onPressed: () => _bgService.openBatterySettings(),
                      child: Text(
                        isMac
                            ? 'Open Location Settings'
                            : 'Keep Running in Background',
                      ),
                    ),
                    if (!isMac)
                      FilledButton.tonal(
                        onPressed: _busy
                            ? null
                            : () async {
                                final r = await _bgService.sendBackgroundCheckinNow();
                                final st = await _bgService.getStatus();
                                if (mounted) setState(() => _bgStatus = st);
                                _toast(r.ok
                                    ? 'Test update succeeded! Your phone is ready.'
                                    : r.message);
                              },
                        child: const Text('Send Test Update'),
                      ),
                  ],
                ),
              ],
            ),
          ),
        ),
        if (circle.recentEvents.isNotEmpty) ...[
          const SizedBox(height: 10),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Recent Family Activity',
                    style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16),
                  ),
                  const SizedBox(height: 8),
                  for (final ev in circle.recentEvents.take(6))
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 5),
                      child: Row(
                        children: [
                          Icon(
                            ev.kind == 'sos'
                                ? Icons.warning_amber
                                : (ev.kind == 'speeding' ||
                                        ev.kind == 'curfew_driving')
                                    ? Icons.speed
                                    : Icons.notifications_active_outlined,
                            size: 18,
                            color: ev.kind == 'sos'
                                ? Colors.redAccent
                                : (ev.kind == 'speeding' ||
                                        ev.kind == 'curfew_driving')
                                    ? Colors.amber
                                    : const Color(0xFF34D399),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              '${ev.message} · ${_relativeTime(ev.createdAt)}',
                              style: const TextStyle(fontSize: 13),
                            ),
                          ),
                        ],
                      ),
                    ),
                ],
              ),
            ),
          ),
        ],
        const SizedBox(height: 14),
        if (circle.isPayer) ...[
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text(
                'Family Plans (1 Person Pays)',
                style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16),
              ),
              SegmentedButton<bool>(
                segments: const [
                  ButtonSegment(value: false, label: Text('Monthly')),
                  ButtonSegment(value: true, label: Text('Yearly')),
                ],
                selected: {_yearlyBilling},
                onSelectionChanged: (s) => setState(() => _yearlyBilling = s.first),
              ),
            ],
          ),
          const SizedBox(height: 8),
          for (final spec in kCirclePlans)
            Builder(builder: (context) {
              int rankFor(String tier) {
                switch (tier.toLowerCase()) {
                  case 'extended_circle':
                  case 'team':
                  case 'enterprise':
                  case 'dedicated':
                    return 2;
                  case 'family_circle':
                  case 'power':
                    return 1;
                  default:
                    return 0;
                }
              }

              final currentRank = rankFor(circle.planTier);
              final specRank = rankFor(spec.tier);
              final isCurrent = currentRank > 0 && currentRank == specRank;
              final isIncluded = currentRank > specRank;
              return Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          Text(
                            spec.title,
                            style: const TextStyle(
                                fontSize: 17, fontWeight: FontWeight.bold),
                          ),
                          Text(
                            _yearlyBilling
                                ? '\$${spec.yearlyPriceUsd.toStringAsFixed(0)}/yr'
                                : '\$${spec.monthlyPriceUsd.toStringAsFixed(2)}/mo',
                            style: const TextStyle(
                              fontSize: 17,
                              fontWeight: FontWeight.w800,
                              color: Color(0xFF34D399),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 4),
                      Text(
                        isIncluded
                            ? 'Already included in your current plan.'
                            : spec.summary,
                        style: const TextStyle(
                            fontSize: 13, color: Colors.white70),
                      ),
                      const SizedBox(height: 12),
                      FilledButton(
                        onPressed: (isCurrent || isIncluded)
                            ? null
                            : () => _upgradePlan(spec),
                        style: FilledButton.styleFrom(
                          padding: const EdgeInsets.symmetric(
                              horizontal: 18, vertical: 13),
                        ),
                        child: Text(isCurrent
                            ? 'Your Active Plan'
                            : isIncluded
                                ? 'Included in Your Plan'
                                : currentRank > 0
                                    ? 'Upgrade to ${spec.title}'
                                    : 'Start 14-Day Free Trial — ${spec.title}'),
                      ),
                    ],
                  ),
                ),
              );
            }),
        ],
        const SizedBox(height: 14),
        Card(
          child: Column(
            children: [
              ListTile(
                leading: const Icon(Icons.privacy_tip_outlined,
                    color: Color(0xFF34D399)),
                title: const Text('Privacy Policy'),
                subtitle: const Text(
                  'We never track you without consent or share your location outside your Circle',
                  style: TextStyle(fontSize: 12),
                ),
                trailing: const Icon(Icons.open_in_new, size: 18),
                onTap: () => unawaited(
                  NativeAuthBrowser.openUrl(
                    url: 'https://meerkatcircle.app/privacy',
                  ),
                ),
              ),
              const Divider(height: 1),
              ListTile(
                leading: const Icon(Icons.description_outlined,
                    color: Color(0xFF34D399)),
                title: const Text('Terms of Service'),
                subtitle: const Text(
                  'Consent rules, 1-payer plans, and safety notices',
                  style: TextStyle(fontSize: 12),
                ),
                trailing: const Icon(Icons.open_in_new, size: 18),
                onTap: () => unawaited(
                  NativeAuthBrowser.openUrl(
                    url: 'https://meerkatcircle.app/terms',
                  ),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: _signOut,
          style: OutlinedButton.styleFrom(
            padding: const EdgeInsets.symmetric(vertical: 14),
          ),
          icon: const Icon(Icons.logout),
          label: const Text('Sign Out', style: TextStyle(fontSize: 15)),
        ),
      ],
    );
  }
}

class _TrustRow extends StatelessWidget {
  const _TrustRow({required this.icon, required this.text});

  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, size: 18, color: const Color(0xFF34D399)),
        const SizedBox(width: 10),
        Expanded(
          child: Text(
            text,
            style: const TextStyle(fontSize: 13, color: Colors.white, height: 1.35),
          ),
        ),
      ],
    );
  }
}

class _DrivingMetricCard extends StatelessWidget {
  const _DrivingMetricCard({
    required this.label,
    required this.value,
    required this.color,
  });

  final String label;
  final String value;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 10),
      decoration: BoxDecoration(
        color: const Color(0xFF111827),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: const Color(0xFF1E293B)),
      ),
      child: Column(
        children: [
          Text(
            value,
            style: TextStyle(
              fontSize: 18,
              fontWeight: FontWeight.w800,
              color: color,
            ),
          ),
          const SizedBox(height: 2),
          Text(
            label,
            style: const TextStyle(fontSize: 11, color: Colors.white60),
          ),
        ],
      ),
    );
  }
}
