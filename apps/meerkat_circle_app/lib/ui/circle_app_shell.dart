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
  return 2 * earthMiles * math.atan2(math.sqrt(a), math.sqrt(math.max(0.0, 1.0 - a)));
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
  if (iso == null || iso.isEmpty) return 'never';
  final parsed = DateTime.tryParse(iso);
  if (parsed == null) return 'just now';
  final diff = DateTime.now().toUtc().difference(parsed.toUtc()).inSeconds;
  if (diff < 45) return 'just now';
  if (diff < 3600) return '${diff ~/ 60}m ago';
  if (diff < 86400) return '${diff ~/ 3600}h ago';
  return '${diff ~/ 86400}d ago';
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

  double? _focusLat;
  double? _focusLon;
  int _focusSeq = 0;

  int _tabIndex = 0;
  bool _busy = false;
  bool _yearlyBilling = true;
  bool _passwordSignUp = false;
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

    // Automatic foreground GPS check-in every 60s when sharing is enabled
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

  void _showMemberDetailSheet(CircleDetail circle, CircleMember member) {
    _focusMember(member);
    final dist = _formatDistanceFrom(_myLocation(circle), member.location);
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: const Color(0xFF0D1321),
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (ctx) => Padding(
        padding: const EdgeInsets.fromLTRB(20, 16, 20, 28),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                CircleAvatar(
                  radius: 22,
                  backgroundColor: parseHexColor(member.avatarColor),
                  child: Text(
                    member.initials,
                    style: const TextStyle(
                        color: Colors.white, fontWeight: FontWeight.bold),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        member.displayName,
                        style: const TextStyle(
                            fontSize: 17, fontWeight: FontWeight.bold),
                      ),
                      Text(
                        !member.sharingEnabled
                            ? 'Location paused (Ghost mode)'
                            : [
                                if (member.location?.zone != null)
                                  'At ${member.location!.zone}',
                                if (dist.isNotEmpty) dist,
                                'Updated ${_relativeTime(member.location?.updatedAt ?? member.lastSeen)}',
                              ].join(' · '),
                        style: const TextStyle(fontSize: 12, color: Colors.white70),
                      ),
                    ],
                  ),
                ),
                if (member.batteryPct != null)
                  Chip(
                    label: Text(
                      '${member.batteryPct!.round()}%${member.batteryCharging == true ? ' ⚡' : ''}',
                      style: const TextStyle(fontSize: 11),
                    ),
                  ),
              ],
            ),
            const SizedBox(height: 16),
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
                    icon: const Icon(Icons.directions, size: 18),
                    label: const Text('Directions'),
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
                    icon: const Icon(Icons.route, size: 18),
                    label: const Text('24h Trail'),
                  ),
                ),
              ],
            ),
          ],
        ),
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
          _toast('Circle plan unlocked for your whole group!');
        } catch (e) {
          _toast('Could not verify purchase: $e');
        }
      } else if (p.status == PurchaseStatus.error) {
        _toast(p.error?.message ?? 'Purchase failed');
      }
    }
  }

  Future<void> _signInWithClerkBrowser() async {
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
      final start = await _client.startClerkMobileAuth(
        deviceName: Platform.localHostname,
        platform: platform,
      );
      final outcome = await NativeAuthBrowser.openUrl(
        url: start.authUrl,
        callbackScheme: start.callbackScheme,
      );
      if (outcome == BrowserAuthOutcome.cancelled) {
        _toast('Sign-in cancelled.');
        return;
      }

      for (var i = 0; i < 60; i++) {
        await Future<void>.delayed(const Duration(seconds: 2));
        final poll = await _client.pollClerkMobileAuth(
          state: start.state,
          pollToken: start.pollToken,
        );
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
          _toast('Signed in as ${poll.email}');
          return;
        }
      }
      _toast('Sign-in timed out — please try again.');
    } catch (e) {
      _toast('Clerk sign-in failed: $e');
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

  /// Ensures this phone always has a live circle-scoped `checkin_token` so
  /// screen-off `/api/v1/agent/checkin` works automatically even on fresh installs.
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
    if (name.isEmpty) return;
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
      _toast('Created "${res.circle.name}" · Code ${res.circle.inviteCode}');
    } catch (e) {
      _toast('$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _joinCircle() async {
    final code = _inviteCodeCtrl.text.trim().toUpperCase();
    if (code.length < 6) {
      _toast('Enter the 6-character circle invite code.');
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
      await _syncNativeBackgroundCheckin(
        checkinToken: res.checkinToken,
        nodeId: res.nodeId,
        clientGroup: res.clientGroup,
        displayName: _config.displayName.isEmpty ? 'Me' : _config.displayName,
        enabled: true,
      );
      await _persistConfig(_config.copyWith(activeCircleId: res.circle.id));
      await _loadCircles();
      _toast('Joined "${res.circle.name}" for free!');
    } catch (e) {
      _toast('$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _checkinNow({String kind = 'checkin'}) async {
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
          note: kind == 'sos' ? 'triggered an SOS alert' : 'Checked in safely',
        );
        setState(() {
          _focusLat = gps.lat;
          _focusLon = gps.lon;
          _focusSeq += 1;
        });
        await _loadCircles(silent: true);
        _toast(
          kind == 'sos'
              ? 'SOS alert sent to ${circle.name}!'
              : zone != null
                  ? 'Checked in at $zone!'
                  : 'Location sent & breadcrumb saved.',
        );
      }
    } catch (e) {
      _toast('Check-in failed: $e');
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
      _toast('Loaded ${pts.length} breadcrumbs for ${member.displayName}');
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
      _toast('Enter a Place name (e.g. Home, School).');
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
        radiusM: 200,
      );
      _placeNameCtrl.clear();
      await _loadCircles(silent: true);
      _toast('Saved Place "$name"!');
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

  void _showAddOrJoinDialog() {
    showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: const Color(0xFF0D1321),
        title: const Text('Join or Create Circle'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Text('Join Free with 6-Char Code',
                  style: TextStyle(fontSize: 12, color: Color(0xFF34D399))),
              const SizedBox(height: 6),
              TextField(
                controller: _inviteCodeCtrl,
                maxLength: 6,
                textCapitalization: TextCapitalization.characters,
                decoration: const InputDecoration(
                  hintText: 'MK7F4Q',
                  border: OutlineInputBorder(),
                  isDense: true,
                ),
              ),
              FilledButton(
                onPressed: () {
                  Navigator.of(ctx).pop();
                  unawaited(_joinCircle());
                },
                child: const Text('Join Circle Free'),
              ),
              const Divider(height: 24),
              const Text('Or Create New Circle',
                  style: TextStyle(fontSize: 12, color: Colors.white70)),
              const SizedBox(height: 6),
              TextField(
                controller: _circleNameCtrl,
                decoration: const InputDecoration(
                  hintText: 'e.g. Road Trip Crew',
                  border: OutlineInputBorder(),
                  isDense: true,
                ),
              ),
              const SizedBox(height: 8),
              OutlinedButton(
                onPressed: () {
                  Navigator.of(ctx).pop();
                  unawaited(_createCircle());
                },
                child: const Text('Create Circle'),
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
                              fontSize: 15, fontWeight: FontWeight.bold)),
                      Text(
                        '${c.memberCount}/${c.maxMembers} people · ${c.inviteCode}',
                        style: const TextStyle(fontSize: 10, color: Colors.white60),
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
            tooltip: 'Join or Create Circle',
            onPressed: _showAddOrJoinDialog,
          ),
          IconButton(
            icon: const Icon(Icons.my_location),
            tooltip: 'Send My Location Now',
            onPressed: _busy ? null : () => _checkinNow(),
          ),
          IconButton(
            icon: const Icon(Icons.refresh),
            tooltip: 'Refresh Friends & Family',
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
          NavigationDestination(icon: Icon(Icons.people_outline), label: 'People'),
          NavigationDestination(icon: Icon(Icons.place_outlined), label: 'Places'),
          NavigationDestination(icon: Icon(Icons.shield_outlined), label: 'Circle'),
        ],
      ),
    );
  }

  Widget _buildSignInScreen() {
    return Scaffold(
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const SizedBox(height: 16),
              const Icon(Icons.explore, size: 52, color: Color(0xFF10B981)),
              const SizedBox(height: 12),
              const Text(
                'Meerkat Circle',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 28, fontWeight: FontWeight.w800),
              ),
              const SizedBox(height: 6),
              const Text(
                'Private Friends & Family location sharing.\n1 person pays (\$4.99/mo for 6 or \$8.99/mo for 15) · Everyone else joins free.',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 13, color: Colors.white70),
              ),
              const SizedBox(height: 24),
              FilledButton.icon(
                onPressed: _busy ? null : _signInWithClerkBrowser,
                icon: const Icon(Icons.verified_user),
                label: Text(_busy
                    ? 'Waiting for OpenMeerkat Sign-In…'
                    : 'Continue with OpenMeerkat Account (Clerk)'),
                style: FilledButton.styleFrom(
                  backgroundColor: const Color(0xFF10B981),
                  foregroundColor: const Color(0xFF022C22),
                  padding: const EdgeInsets.symmetric(vertical: 15),
                ),
              ),
              const SizedBox(height: 20),
              const Divider(),
              const SizedBox(height: 12),
              TextField(
                controller: _hubUrlCtrl,
                decoration: const InputDecoration(
                  labelText: 'Hub URL',
                  hintText: kDefaultHubUrl,
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 12),
              if (_passwordSignUp) ...[
                TextField(
                  controller: _nameCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Display Name',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 12),
              ],
              TextField(
                controller: _emailCtrl,
                keyboardType: TextInputType.emailAddress,
                decoration: const InputDecoration(
                  labelText: 'Email (or use Clerk above)',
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
              OutlinedButton(
                onPressed: _busy ? null : _signInWithPassword,
                child: Text(_passwordSignUp
                    ? 'Create Account with Email'
                    : 'Sign In with Email & Password'),
              ),
              TextButton(
                onPressed: () =>
                    setState(() => _passwordSignUp = !_passwordSignUp),
                child: Text(_passwordSignUp
                    ? 'Already have an account? Sign in'
                    : 'Need a local-staging account? Register'),
              ),
              if (_statusMessage != null)
                Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Text(
                    _statusMessage!,
                    textAlign: TextAlign.center,
                    style: const TextStyle(fontSize: 12, color: Colors.amber),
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
          IconButton(icon: const Icon(Icons.logout), onPressed: _signOut),
        ],
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Text(
                      'Join a Circle (Always Free)',
                      style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 6),
                    const Text(
                      'Enter the 6-character code from your family or group organizer.',
                      style: TextStyle(fontSize: 12, color: Colors.white70),
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      controller: _inviteCodeCtrl,
                      maxLength: 6,
                      textCapitalization: TextCapitalization.characters,
                      textAlign: TextAlign.center,
                      style: const TextStyle(
                        fontSize: 24,
                        fontWeight: FontWeight.bold,
                        letterSpacing: 6,
                      ),
                      decoration: const InputDecoration(
                        hintText: 'MK7F4Q',
                        border: OutlineInputBorder(),
                      ),
                    ),
                    const SizedBox(height: 8),
                    FilledButton(
                      onPressed: _busy ? null : _joinCircle,
                      child: const Text('Join Circle for Free'),
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 16),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Text(
                      'Or Create Your Own Circle',
                      style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 6),
                    const Text(
                      'Get an instant 6-character invite code. Upgrade to Family Circle (6 people, \$4.99/mo) or Extended Circle (15 people, \$8.99/mo) anytime.',
                      style: TextStyle(fontSize: 12, color: Colors.white70),
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      controller: _circleNameCtrl,
                      decoration: const InputDecoration(
                        labelText: 'Circle Name (e.g. Rivera Family)',
                        border: OutlineInputBorder(),
                      ),
                    ),
                    const SizedBox(height: 12),
                    OutlinedButton(
                      onPressed: _busy ? null : _createCircle,
                      child: const Text('Create Circle'),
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
          Row(
            children: [
              Expanded(
                child: FilledButton.icon(
                  onPressed: _busy ? null : () => _checkinNow(),
                  icon: const Icon(Icons.my_location, size: 16),
                  label: const Text('Check In'),
                ),
              ),
              const SizedBox(width: 8),
              OutlinedButton.icon(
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
                      },
                icon: Icon(
                  circle.mySharingEnabled ? Icons.visibility : Icons.visibility_off,
                  size: 16,
                ),
                label: Text(circle.mySharingEnabled ? 'Live' : 'Paused'),
              ),
              const SizedBox(width: 8),
              OutlinedButton(
                onPressed: _busy ? null : () => _checkinNow(kind: 'sos'),
                style: OutlinedButton.styleFrom(foregroundColor: Colors.redAccent),
                child: const Text('SOS'),
              ),
            ],
          ),
          if (_trailMemberName != null)
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Chip(
                label: Text(
                  'Trail: $_trailMemberName (${_activeTrail.length} pts)',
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
          // Quick-lookup Friends & Family avatar strip right below the map
          const SizedBox(height: 8),
          SizedBox(
            height: 76,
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
                    width: 152,
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                    decoration: BoxDecoration(
                      color: const Color(0xFF0D1321),
                      borderRadius: BorderRadius.circular(14),
                      border: Border.all(color: const Color(0xFF1E293B)),
                    ),
                    child: Row(
                      children: [
                        CircleAvatar(
                          radius: 18,
                          backgroundColor: parseHexColor(m.avatarColor),
                          child: Text(
                            m.initials,
                            style: const TextStyle(
                                color: Colors.white,
                                fontSize: 11,
                                fontWeight: FontWeight.bold),
                          ),
                        ),
                        const SizedBox(width: 8),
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
                                    fontSize: 12, fontWeight: FontWeight.bold),
                              ),
                              Text(
                                !m.sharingEnabled
                                    ? 'Paused'
                                    : m.location?.zone ??
                                        (dist.isNotEmpty ? dist : _relativeTime(m.lastSeen)),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(
                                    fontSize: 10, color: Color(0xFF34D399)),
                              ),
                              if (m.batteryPct != null)
                                Text(
                                  '${m.batteryPct!.round()}%${m.batteryCharging == true ? ' ⚡' : ''}',
                                  style: const TextStyle(
                                      fontSize: 10, color: Colors.white54),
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
        TextField(
          onChanged: (v) => setState(() => _peopleQuery = v),
          decoration: const InputDecoration(
            prefixIcon: Icon(Icons.search),
            hintText: 'Find a friend, family member, or Place…',
            border: OutlineInputBorder(),
            isDense: true,
          ),
        ),
        const SizedBox(height: 10),
        Card(
          color: const Color(0xFF064E3B).withValues(alpha: 0.35),
          child: ListTile(
            leading: const Icon(Icons.qr_code, color: Color(0xFF34D399)),
            title: Text(
              'Invite Code: ${circle.formattedInviteCode}',
              style: const TextStyle(fontWeight: FontWeight.bold),
            ),
            subtitle: Text(
              '${circle.seatsRemaining} free seat(s) left · Invited people join free',
            ),
            trailing: IconButton(
              icon: const Icon(Icons.copy),
              onPressed: () {
                Clipboard.setData(ClipboardData(text: circle.inviteCode));
                _toast('Copied invite code ${circle.inviteCode}');
              },
            ),
          ),
        ),
        const SizedBox(height: 8),
        for (final m in filtered)
          Card(
            child: ListTile(
              onTap: () => _showMemberDetailSheet(circle, m),
              leading: CircleAvatar(
                backgroundColor: parseHexColor(m.avatarColor),
                child: Text(m.initials, style: const TextStyle(color: Colors.white)),
              ),
              title: Text(m.displayName),
              subtitle: Text(
                !m.sharingEnabled
                    ? 'Location paused (Ghost mode)'
                    : [
                        if (m.location?.zone != null) 'At ${m.location!.zone}',
                        if (_formatDistanceFrom(myLoc, m.location).isNotEmpty)
                          _formatDistanceFrom(myLoc, m.location),
                        if (m.location?.speedMph != null)
                          '${m.location!.speedMph} mph',
                        _relativeTime(m.location?.updatedAt ?? m.lastSeen),
                      ].join(' · '),
              ),
              trailing: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (m.batteryPct != null)
                    Padding(
                      padding: const EdgeInsets.only(right: 4),
                      child: Text(
                        '${m.batteryPct!.round()}%',
                        style: const TextStyle(fontSize: 11),
                      ),
                    ),
                  IconButton(
                    icon: const Icon(Icons.my_location, color: Color(0xFF10B981)),
                    tooltip: 'Locate on Map',
                    onPressed: m.location != null ? () => _focusMember(m) : null,
                  ),
                  IconButton(
                    icon: const Icon(Icons.route, color: Color(0xFF38BDF8)),
                    tooltip: 'Show 24h Trail',
                    onPressed: m.sharingEnabled ? () => _loadMemberTrail(m) : null,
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
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _placeNameCtrl,
                          decoration: const InputDecoration(
                            labelText: 'New Place at current GPS',
                            border: OutlineInputBorder(),
                            isDense: true,
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      FilledButton(
                        onPressed: _busy ? null : () => _addPlaceHere(),
                        child: const Text('Add'),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 6,
                    children: [
                      for (final preset in const ['Home', 'School', 'Work', 'Gym'])
                        ActionChip(
                          label: Text('+ $preset', style: const TextStyle(fontSize: 11)),
                          onPressed: _busy ? null : () => _addPlaceHere(preset),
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
              'No saved Places yet. Add Home, School, or Work for arrival & departure alerts.',
              textAlign: TextAlign.center,
              style: TextStyle(color: Colors.white60),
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
                leading: const Icon(Icons.place, color: Color(0xFF10B981)),
                title: Text(p.name),
                subtitle: Text('${p.radiusM.round()}m geofence · Arrive & Leave alerts'),
                trailing: circle.isPayer
                    ? IconButton(
                        icon: const Icon(Icons.delete_outline),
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
    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  '24/7 Screen-Off Background Sharing',
                  style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                ),
                const SizedBox(height: 4),
                Text(
                  'Endpoint: ${_config.restBaseUrl}/api/v1/agent/checkin\n'
                  'Permission: ${_bgStatus?.locationPermission ?? 'desktop/web'}\n'
                  'Last background ping: ${_bgStatus?.lastCheckinAt ?? 'waiting for first ping'}',
                  style: const TextStyle(fontSize: 12, color: Colors.white70),
                ),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    OutlinedButton(
                      onPressed: () => _bgService.requestLocationAlways(),
                      child: const Text('Grant Always Location'),
                    ),
                    OutlinedButton(
                      onPressed: () => _bgService.openBatterySettings(),
                      child: const Text('Unrestricted Battery'),
                    ),
                    FilledButton.tonal(
                      onPressed: _busy
                          ? null
                          : () async {
                              final r = await _bgService.sendBackgroundCheckinNow();
                              final st = await _bgService.getStatus();
                              if (mounted) setState(() => _bgStatus = st);
                              _toast(r.message);
                            },
                      child: const Text('Test Background Ping'),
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
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Recent Circle Activity',
                    style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                  ),
                  const SizedBox(height: 8),
                  for (final ev in circle.recentEvents.take(6))
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 4),
                      child: Row(
                        children: [
                          Icon(
                            ev.kind == 'sos'
                                ? Icons.warning_amber
                                : Icons.notifications_active_outlined,
                            size: 16,
                            color: ev.kind == 'sos'
                                ? Colors.redAccent
                                : const Color(0xFF34D399),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              '${ev.message} · ${_relativeTime(ev.createdAt)}',
                              style: const TextStyle(fontSize: 12),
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
        const SizedBox(height: 12),
        if (circle.isPayer) ...[
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text(
                '1-Payer Circle Plans',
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
            Card(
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
                              fontSize: 16, fontWeight: FontWeight.bold),
                        ),
                        Text(
                          _yearlyBilling
                              ? '\$${spec.yearlyPriceUsd.toStringAsFixed(0)}/yr'
                              : '\$${spec.monthlyPriceUsd.toStringAsFixed(2)}/mo',
                          style: const TextStyle(
                            fontSize: 16,
                            fontWeight: FontWeight.w800,
                            color: Color(0xFF34D399),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text(spec.summary, style: const TextStyle(fontSize: 12, color: Colors.white70)),
                    const SizedBox(height: 10),
                    FilledButton(
                      onPressed: circle.planTier == spec.tier
                          ? null
                          : () => _upgradePlan(spec),
                      child: Text(circle.planTier == spec.tier
                          ? 'Active Plan'
                          : 'Upgrade to ${spec.title} (14-Day Free Trial)'),
                    ),
                  ],
                ),
              ),
            ),
        ],
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: _signOut,
          icon: const Icon(Icons.logout),
          label: const Text('Sign Out'),
        ),
      ],
    );
  }
}
