import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:in_app_purchase/in_app_purchase.dart';
import 'package:material_ui/material_ui.dart';

import '../core/circle_hub_client.dart';
import '../core/circle_models.dart';
import '../core/native_services.dart';
import 'circle_map_canvas.dart';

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

  int _tabIndex = 0;
  bool _busy = false;
  bool _yearlyBilling = true;
  bool _passwordSignUp = false;
  String? _statusMessage;

  final _hubUrlCtrl = TextEditingController(text: kDefaultHubUrl);
  final _emailCtrl = TextEditingController();
  final _passwordCtrl = TextEditingController();
  final _nameCtrl = TextEditingController();
  final _inviteCodeCtrl = TextEditingController();
  final _circleNameCtrl = TextEditingController();
  final _placeNameCtrl = TextEditingController();

  Timer? _refreshTimer;

  CircleHubClient get _client => CircleHubClient(config: _config);

  CircleDetail? get _activeCircle {
    if (_circles.isEmpty) return null;
    for (final c in _circles) {
      if (c.id == _config.activeCircleId) return c;
    }
    return _circles.first;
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
      _startAutoRefresh();
    }
  }

  void _startAutoRefresh() {
    _refreshTimer?.cancel();
    _refreshTimer = Timer.periodic(const Duration(seconds: 15), (_) {
      if (_config.isSignedIn && mounted) {
        unawaited(_loadCircles(silent: true));
      }
    });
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

      // Poll Hub /api/v1/auth/mobile/poll until completed (max ~2 minutes)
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
          _startAutoRefresh();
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
      _startAutoRefresh();
      _toast('Signed in as ${res.email}');
    } catch (e) {
      _toast('$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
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
  }) async {
    await _persistConfig(
      _config.copyWith(
        checkinToken: checkinToken,
        nodeId: nodeId,
        clientGroup: clientGroup,
      ),
    );
    final st = await _bgService.configureCheckin(
      enabled: _config.backgroundSharingEnabled,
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
        await _loadCircles(silent: true);
        _toast(
          kind == 'sos'
              ? 'SOS alert sent to ${circle.name}!'
              : zone != null
                  ? 'Checked in at $zone!'
                  : 'Location updated & breadcrumb saved.',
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
        _tabIndex = 0;
      });
      _toast('Loaded ${pts.length} breadcrumbs for ${member.displayName}');
    } catch (e) {
      _toast('$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _addPlaceHere() async {
    final circle = _activeCircle;
    final name = _placeNameCtrl.text.trim();
    if (circle == null || name.isEmpty) {
      _toast('Enter a Place name (e.g. Home, School).');
      return;
    }
    setState(() => _busy = true);
    try {
      final gps = await _bgService.fetchCurrentGps(requestPermission: true);
      final lat = gps?.lat ?? 37.7749;
      final lon = gps?.lon ?? -122.4194;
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
    // Fallback: open Hub Stripe Checkout in browser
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

  Future<void> _signOut() async {
    _refreshTimer?.cancel();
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
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(circle.name, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
            Text(
              '${circle.memberCount}/${circle.maxMembers} people · Code ${circle.inviteCode}',
              style: const TextStyle(fontSize: 11, color: Colors.white60),
            ),
          ],
        ),
        actions: [
          IconButton(
            icon: const Icon(Icons.my_location),
            tooltip: 'Check In Now',
            onPressed: _busy ? null : () => _checkinNow(),
          ),
          IconButton(
            icon: const Icon(Icons.refresh),
            tooltip: 'Refresh',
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
    return Padding(
      padding: const EdgeInsets.all(12),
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
                        await _client.setSharingEnabled(
                          circle.id,
                          !circle.mySharingEnabled,
                        );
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
              padding: const EdgeInsets.only(top: 8),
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
          const SizedBox(height: 10),
          Expanded(
            child: CircleMapCanvas(
              members: circle.members,
              places: circle.places,
              trailPoints: _activeTrail,
              mapStyle: _config.mapStyle,
              onToggleStyle: () {
                final next = _config.mapStyle == 'fiord' ? 'liberty' : 'fiord';
                unawaited(_persistConfig(_config.copyWith(mapStyle: next)));
              },
              onSelectMember: (m) => _toast(
                '${m.displayName}: ${m.location?.zone ?? m.status}',
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildPeopleTab(CircleDetail circle) {
    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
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
        for (final m in circle.members)
          Card(
            child: ListTile(
              leading: CircleAvatar(
                backgroundColor: parseHexColor(m.avatarColor),
                child: Text(m.initials, style: const TextStyle(color: Colors.white)),
              ),
              title: Text(m.displayName),
              subtitle: Text(
                !m.sharingEnabled
                    ? 'Location paused (Ghost mode)'
                    : m.location?.zone != null
                        ? 'At ${m.location!.zone}'
                        : m.location != null
                            ? '${m.location!.lat.toStringAsFixed(4)}, ${m.location!.lon.toStringAsFixed(4)}'
                            : 'Waiting for first check-in',
              ),
              trailing: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (m.batteryPct != null)
                    Padding(
                      padding: const EdgeInsets.only(right: 6),
                      child: Text(
                        '${m.batteryPct!.round()}%',
                        style: const TextStyle(fontSize: 12),
                      ),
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
              child: Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _placeNameCtrl,
                      decoration: const InputDecoration(
                        labelText: 'New Place at current GPS (e.g. Home)',
                        border: OutlineInputBorder(),
                        isDense: true,
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  FilledButton(
                    onPressed: _busy ? null : _addPlaceHere,
                    child: const Text('Add'),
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
                  '24/7 Screen-Off Background Check-Ins',
                  style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                ),
                const SizedBox(height: 4),
                Text(
                  'Endpoint: ${_config.restBaseUrl}/api/v1/agent/checkin\n'
                  'Location permission: ${_bgStatus?.locationPermission ?? 'desktop/web'}',
                  style: const TextStyle(fontSize: 12, color: Colors.white70),
                ),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 8,
                  children: [
                    OutlinedButton(
                      onPressed: () => _bgService.requestLocationAlways(),
                      child: const Text('Grant Always Location'),
                    ),
                    OutlinedButton(
                      onPressed: () => _bgService.openBatterySettings(),
                      child: const Text('Unrestricted Battery'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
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
