import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:ui' show DisplayFeature, DisplayFeatureType;

import 'package:material_ui/material_ui.dart';

import '../core/device_agent.dart';
import '../core/device_location_service.dart';
import '../core/hub_client.dart';
import '../core/managed_config.dart';
import '../core/models.dart';
import '../core/store_billing_service.dart';

class MeerkatShell extends StatefulWidget {
  const MeerkatShell({super.key});

  @override
  State<MeerkatShell> createState() => _MeerkatShellState();
}

class _MeerkatShellState extends State<MeerkatShell> {
  int _selectedIndex = 0;
  String? _selectedNodeId;
  HubConnectionConfig _config = const HubConnectionConfig(
    hubBaseUrl: 'https://app.openmeerkat.com',
    operatorToken: '',
  );
  final ManagedConfigService _mdmService = ManagedConfigService();
  final DeviceLocationService _locationService = DeviceLocationService();
  final StoreBillingService _storeBilling = StoreBillingService();
  late EmbeddedDeviceAgent _agent;

  String? _deviceClassFilter;
  List<NodeSummary> _nodes = const [];
  List<AlertItem> _alerts = const [];
  List<EnterpriseFeatureStatus> _enterpriseFeatures = const [];
  List<StorePlanItem> _storePlans = const [];
  String _activeTier = 'community';
  bool _loading = false;
  bool _signingIn = false;
  bool _createAccountMode = false;
  bool _billingYearly = false;
  bool _storeBusy = false;
  bool _agentBusy = false;
  bool _locating = false;
  String? _locationStatus;
  String? _signedInLabel;
  String? _error;

  final _hubUrlCtrl = TextEditingController(text: 'https://app.openmeerkat.com');
  final _displayNameCtrl = TextEditingController();
  final _workspaceCtrl = TextEditingController();
  final _emailCtrl = TextEditingController();
  final _passwordCtrl = TextEditingController();
  final _operatorTokenCtrl = TextEditingController();
  final _enrollTokenCtrl = TextEditingController();
  final _groupCtrl = TextEditingController(text: 'default');
  final _pairingUriCtrl = TextEditingController();

  static String _generateNodeId() {
    final platform = EmbeddedDeviceAgent.detectPlatform();
    final rawHost = Platform.localHostname
        .replaceAll(RegExp(r'[^a-zA-Z0-9._-]'), '-')
        .toLowerCase();
    if (rawHost.isNotEmpty && rawHost != 'localhost' && rawHost != 'android') {
      return '$platform-$rawHost';
    }
    final rng = Random.secure();
    final suffix = List.generate(
      4,
      (_) => rng.nextInt(256).toRadixString(16).padLeft(2, '0'),
    ).join();
    return '$platform-$suffix';
  }

  File? _localConfigFile() {
    if (Platform.isAndroid) {
      return File('/data/user/0/com.openmeerkat.app/files/meerkat_config.json');
    }
    return null;
  }

  Future<void> _persistLocalConfig() async {
    try {
      final file = _localConfigFile();
      if (file == null) return;
      await file.parent.create(recursive: true);
      await file.writeAsString(jsonEncode({
        'hub_base_url': _config.hubBaseUrl,
        'operator_token': _config.operatorToken,
        'enrollment_token': _config.enrollmentToken,
        'client_group': _config.clientGroup,
        'node_id': _agent.nodeId,
        'signed_in_label': _signedInLabel,
        'include_location': _agent.includeLocation,
      }));
    } catch (_) {
      // Ignore storage failures in test/sandboxed environments
    }
  }

  EmbeddedDeviceAgent _createAgent(String nodeId, {bool includeLocation = false}) {
    final agent = EmbeddedDeviceAgent(
      nodeId: nodeId,
      locationProvider: () => _locationService.fetchLocation(requestPermission: false),
    );
    agent.includeLocation = includeLocation;
    return agent;
  }

  @override
  void initState() {
    super.initState();
    _agent = _createAgent(_generateNodeId());
    _initConfigs();
  }

  Future<void> _initConfigs() async {
    final managed = await _mdmService.loadManagedConfig();
    if (managed != null && mounted) {
      setState(() {
        _config = managed;
        _hubUrlCtrl.text = managed.hubBaseUrl;
        _operatorTokenCtrl.text = managed.operatorToken;
        _enrollTokenCtrl.text = managed.enrollmentToken;
        _groupCtrl.text = managed.clientGroup;
      });
      await _refreshAll();
      await _initStoreBilling();
      return;
    }
    try {
      final file = _localConfigFile();
      if (file != null && await file.exists()) {
        final raw = await file.readAsString();
        final data = decodeJsonObject(raw);
        final savedNodeId = data['node_id'] as String?;
        final savedHub = data['hub_base_url'] as String?;
        final savedOp = data['operator_token'] as String?;
        final savedEnroll = data['enrollment_token'] as String?;
        final savedGroup = data['client_group'] as String?;
        final savedLabel = data['signed_in_label'] as String?;
        final savedIncludeLocation = data['include_location'] == true;
        if (mounted) {
          setState(() {
            if (savedNodeId != null && savedNodeId.isNotEmpty) {
              _agent = _createAgent(
                savedNodeId,
                includeLocation: savedIncludeLocation,
              );
            } else {
              _agent.includeLocation = savedIncludeLocation;
            }
            _config = _config.copyWith(
              hubBaseUrl: (savedHub != null && savedHub.isNotEmpty)
                  ? savedHub
                  : _config.hubBaseUrl,
              operatorToken: savedOp ?? _config.operatorToken,
              enrollmentToken: savedEnroll ?? _config.enrollmentToken,
              clientGroup: (savedGroup != null && savedGroup.isNotEmpty)
                  ? savedGroup
                  : _config.clientGroup,
            );
            _hubUrlCtrl.text = _config.hubBaseUrl;
            _operatorTokenCtrl.text = _config.operatorToken;
            _enrollTokenCtrl.text = _config.enrollmentToken;
            _groupCtrl.text = _config.clientGroup;
            _signedInLabel = savedLabel;
          });
          if (_config.operatorToken.isNotEmpty) {
            await _refreshAll();
          }
        }
      }
    } catch (_) {
      // Ignore corrupt/unavailable local storage
    }
    await _initStoreBilling();
  }

  @override
  void dispose() {
    _agent.stop();
    _storeBilling.dispose();
    _hubUrlCtrl.dispose();
    _displayNameCtrl.dispose();
    _workspaceCtrl.dispose();
    _emailCtrl.dispose();
    _passwordCtrl.dispose();
    _operatorTokenCtrl.dispose();
    _enrollTokenCtrl.dispose();
    _groupCtrl.dispose();
    _pairingUriCtrl.dispose();
    super.dispose();
  }

  Future<void> _refreshAll() async {
    if (!_config.isConfigured) return;
    setState(() {
      _loading = true;
      _error = null;
    });
    final client = HubClient(config: _config);
    try {
      final results = await Future.wait([
        client.listNodes(deviceClass: _deviceClassFilter),
        client.listAlerts(),
        client.getLicenseFeatures(),
      ]);
      if (!mounted) return;
      final lic = results[2]
          as ({String tier, List<EnterpriseFeatureStatus> enterprise});
      setState(() {
        _nodes = results[0] as List<NodeSummary>;
        _alerts = results[1] as List<AlertItem>;
        _activeTier = lic.tier;
        _enterpriseFeatures = lic.enterprise;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString();
      });
    } finally {
      if (mounted) {
        setState(() {
          _loading = false;
        });
      }
    }
  }

  void _applyPairingUri() {
    final parsed = HubConnectionConfig.tryParseEnrollmentUri(_pairingUriCtrl.text);
    if (parsed == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Invalid pairing URI. Expected meerkat42://enroll?hub=...'),
        ),
      );
      return;
    }
    setState(() {
      _config = parsed;
      _hubUrlCtrl.text = parsed.restBaseUrl;
      _enrollTokenCtrl.text = parsed.enrollmentToken;
      _groupCtrl.text = parsed.clientGroup;
      if (parsed.operatorToken.isNotEmpty) {
        _operatorTokenCtrl.text = parsed.operatorToken;
      }
    });
    _persistLocalConfig();
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text('Loaded Hub ${parsed.restBaseUrl}')),
    );
  }

  void _saveManualConfig() {
    setState(() {
      _config = _config.copyWith(
        hubBaseUrl: _hubUrlCtrl.text.trim(),
        operatorToken: _operatorTokenCtrl.text.trim(),
        enrollmentToken: _enrollTokenCtrl.text.trim(),
        clientGroup:
            _groupCtrl.text.trim().isEmpty ? 'default' : _groupCtrl.text.trim(),
      );
    });
    _persistLocalConfig();
    _refreshAll();
  }

  Future<void> _signInWithPassword() async {
    final hubUrl = _hubUrlCtrl.text.trim().isEmpty
        ? 'https://app.openmeerkat.com'
        : _hubUrlCtrl.text.trim();
    final email = _emailCtrl.text.trim();
    final password = _passwordCtrl.text;
    if (email.isEmpty || password.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Enter your email and password to sign in.')),
      );
      return;
    }
    setState(() {
      _signingIn = true;
      _error = null;
    });
    try {
      final client = HubClient(
        config: HubConnectionConfig(hubBaseUrl: hubUrl, operatorToken: ''),
      );
      final res = await client.loginWithPassword(email: email, password: password);
      if (!mounted) return;
      setState(() {
        _config = _config.copyWith(
          hubBaseUrl: hubUrl,
          operatorToken: res.token,
        );
        _hubUrlCtrl.text = hubUrl;
        _operatorTokenCtrl.text = res.token;
        _signedInLabel = '${res.tenantName} (${res.email})';
        _passwordCtrl.clear();
        _selectedIndex = 0;
      });
      await _persistLocalConfig();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Signed in to ${res.tenantName}')),
      );
      await _refreshAll();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Sign-in failed: $e')),
      );
    } finally {
      if (mounted) {
        setState(() {
          _signingIn = false;
        });
      }
    }
  }

  Future<void> _registerWithPassword() async {
    final hubUrl = _hubUrlCtrl.text.trim().isEmpty
        ? 'https://app.openmeerkat.com'
        : _hubUrlCtrl.text.trim();
    final email = _emailCtrl.text.trim();
    final password = _passwordCtrl.text;
    if (email.isEmpty || password.length < 8) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Enter a valid email and a password of at least 8 characters.'),
        ),
      );
      return;
    }
    setState(() {
      _signingIn = true;
      _error = null;
    });
    try {
      final client = HubClient(
        config: HubConnectionConfig(hubBaseUrl: hubUrl, operatorToken: ''),
      );
      final res = await client.registerAccount(
        email: email,
        password: password,
        displayName: _displayNameCtrl.text.trim(),
        workspaceName: _workspaceCtrl.text.trim(),
      );
      if (!mounted) return;
      setState(() {
        _config = _config.copyWith(
          hubBaseUrl: hubUrl,
          operatorToken: res.token,
        );
        _hubUrlCtrl.text = hubUrl;
        _operatorTokenCtrl.text = res.token;
        _signedInLabel = '${res.tenantName} (${res.email})';
        _passwordCtrl.clear();
        _createAccountMode = false;
        _selectedIndex = 0;
      });
      await _persistLocalConfig();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Welcome! Workspace "${res.tenantName}" is ready.')),
      );
      await _refreshAll();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Signup failed: $e')),
      );
    } finally {
      if (mounted) {
        setState(() {
          _signingIn = false;
        });
      }
    }
  }

  Future<void> _promptDeleteAccount() async {
    final pwdCtrl = TextEditingController();
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete OpenMeerkat Account'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'This permanently deletes your login and revokes all active API tokens. Enter your password to confirm.',
            ),
            const SizedBox(height: 12),
            TextField(
              controller: pwdCtrl,
              obscureText: true,
              decoration: const InputDecoration(
                labelText: 'Current Password',
                border: OutlineInputBorder(),
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Delete Account'),
          ),
        ],
      ),
    );
    final password = pwdCtrl.text;
    pwdCtrl.dispose();
    if (confirmed != true || password.isEmpty) return;

    try {
      await HubClient(config: _config).deleteAccount(password: password);
      await _agent.stop();
      if (!mounted) return;
      setState(() {
        _config = _config.copyWith(operatorToken: '', enrollmentToken: '');
        _operatorTokenCtrl.clear();
        _enrollTokenCtrl.clear();
        _signedInLabel = null;
        _nodes = const [];
        _alerts = const [];
        _activeTier = 'community';
      });
      await _persistLocalConfig();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Your account has been deleted.')),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Could not delete account: $e')),
      );
    }
  }

  Future<void> _initStoreBilling() async {
    try {
      final catalog = await HubClient(config: _config).getStoreCatalog();
      if (mounted) {
        setState(() {
          _storePlans = catalog;
        });
      }
      final allSkus = <String>{
        for (final p in catalog) ...[p.monthlySku, p.yearlySku],
      }..removeWhere((s) => s.isEmpty);

      await _storeBilling.initialize(
        productIds: allSkus,
        onVerifiedPurchase: (purchase) async {
          if (_config.operatorToken.isEmpty) {
            if (mounted) {
              ScaffoldMessenger.of(context).showSnackBar(
                const SnackBar(
                  content: Text('Sign in first so we can link your store subscription to your account.'),
                ),
              );
            }
            return;
          }
          final res = await HubClient(config: _config).verifyStorePurchase(
            store: _storeBilling.storeName,
            productId: purchase.productID,
            transactionId: purchase.purchaseID,
            purchaseToken: purchase.verificationData.serverVerificationData,
            signedTransaction: purchase.verificationData.localVerificationData,
          );
          if (!mounted) return;
          setState(() {
            _activeTier = res.activeTier;
          });
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(
              content: Text('Plan activated: ${res.activeTier.toUpperCase()}!'),
            ),
          );
          await _refreshAll();
        },
        onStatusMessage: (msg) {
          if (!mounted) return;
          ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));
        },
      );
      if (mounted) setState(() {});
    } catch (_) {
      // Hub unreachable or store billing unavailable in test environment
    }
  }

  Future<void> _buyStorePlan(StorePlanItem plan) async {
    if (_config.operatorToken.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Create an account or sign in above before subscribing.'),
        ),
      );
      return;
    }
    final sku = _billingYearly ? plan.yearlySku : plan.monthlySku;
    if (!_storeBilling.isAvailable || !_storeBilling.productsById.containsKey(sku)) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            'Store SKU "$sku" is not yet published in this storefront. Subscribe via ${_config.restBaseUrl}/portal or once store products are live.',
          ),
        ),
      );
      return;
    }
    setState(() => _storeBusy = true);
    try {
      await _storeBilling.buySubscription(sku);
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Store checkout failed: $e')),
      );
    } finally {
      if (mounted) setState(() => _storeBusy = false);
    }
  }

  Future<void> _restoreStorePurchases() async {
    if (!_storeBilling.isAvailable) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Store billing is only available on iOS, macOS, and Android store installs.')),
      );
      return;
    }
    setState(() => _storeBusy = true);
    try {
      await _storeBilling.restorePurchases();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Checking store for active subscriptions…')),
      );
    } finally {
      if (mounted) setState(() => _storeBusy = false);
    }
  }

  Future<void> _toggleAgent(bool enabled) async {
    if (_agentBusy) return;
    if (!enabled) {
      await _agent.stop();
      if (mounted) setState(() {});
      return;
    }

    setState(() {
      _agentBusy = true;
    });
    try {
      var activeConfig = _config;

      // Cloud Email/Password login yields an operator API token, whereas
      // /api/v1/agent/stream requires a dedicated AgentEnrollmentToken.
      // Auto-mint one seamlessly for this device if needed!
      if (activeConfig.enrollmentToken.isEmpty &&
          activeConfig.operatorToken.isNotEmpty) {
        setState(() {
          _agent.statusMessage = 'Provisioning device enrollment token…';
        });
        final client = HubClient(config: activeConfig);
        final minted = await client.createAgentEnrollmentToken(
          name: 'Mobile Device (${_agent.nodeId})',
          preferredGroupSlug: activeConfig.clientGroup,
        );
        activeConfig = activeConfig.copyWith(
          enrollmentToken: minted.token,
          clientGroup: minted.groupSlug,
        );
        if (mounted) {
          setState(() {
            _config = activeConfig;
            _enrollTokenCtrl.text = minted.token;
            _groupCtrl.text = minted.groupSlug;
          });
        }
        await _persistLocalConfig();
      }

      if (activeConfig.enrollmentToken.isEmpty &&
          activeConfig.operatorToken.isEmpty) {
        if (mounted) {
          setState(() {
            _agent.statusMessage =
                'Sign in on the Connect tab (or paste an Agent Enrollment Token) first.';
          });
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(
              content: Text('Sign in on the Connect tab before enabling device monitoring.'),
            ),
          );
        }
        return;
      }

      await _agent.start(
        activeConfig,
        onStatusChanged: () {
          if (mounted) setState(() {});
        },
      );
      // Give the Hub a brief moment to register the new node, then refresh Fleet
      Future<void>.delayed(const Duration(seconds: 1), () {
        if (mounted && _config.operatorToken.isNotEmpty) {
          _refreshAll();
        }
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _agent.statusMessage = 'Connection failed: $e';
      });
    } finally {
      if (mounted) {
        setState(() {
          _agentBusy = false;
        });
      }
    }
  }

  Rect? _findVerticalHinge(BuildContext context) {
    final features = MediaQuery.displayFeaturesOf(context);
    for (final DisplayFeature f in features) {
      if ((f.type == DisplayFeatureType.hinge || f.type == DisplayFeatureType.fold) &&
          f.bounds.height > f.bounds.width &&
          f.bounds.left > 0) {
        return f.bounds;
      }
    }
    return null;
  }

  Widget _constrainReadable(Widget child, {double maxWidth = 760}) {
    return Align(
      alignment: Alignment.topCenter,
      child: ConstrainedBox(
        constraints: BoxConstraints(maxWidth: maxWidth),
        child: child,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final width = MediaQuery.sizeOf(context).width;
    final useRail = width >= 600;
    final extendRail = width >= 1120;
    const destinations = [
      NavigationDestination(
        icon: Icon(Icons.dns_outlined),
        selectedIcon: Icon(Icons.dns),
        label: 'Fleet',
      ),
      NavigationDestination(
        icon: Icon(Icons.notifications_outlined),
        selectedIcon: Icon(Icons.notifications_active),
        label: 'Alerts',
      ),
      NavigationDestination(
        icon: Icon(Icons.devices_outlined),
        selectedIcon: Icon(Icons.devices),
        label: 'This Device',
      ),
      NavigationDestination(
        icon: Icon(Icons.settings_outlined),
        selectedIcon: Icon(Icons.settings),
        label: 'Connect',
      ),
    ];

    final pages = [
      _buildFleetView(),
      _buildAlertsView(),
      _constrainReadable(_buildThisDeviceView()),
      _constrainReadable(_buildConnectView(), maxWidth: 820),
    ];

    return Scaffold(
      appBar: AppBar(
        title: const Text('OpenMeerkat'),
        actions: [
          if (_config.lockedByMdm)
            const Padding(
              padding: EdgeInsets.only(right: 8),
              child: Chip(label: Text('Enterprise MDM')),
            ),
          if (_activeTier != 'community')
            Padding(
              padding: const EdgeInsets.only(right: 8),
              child: Chip(
                label: Text(_activeTier.toUpperCase()),
                visualDensity: VisualDensity.compact,
              ),
            ),
          IconButton(
            tooltip: 'Refresh',
            onPressed: _loading ? null : _refreshAll,
            icon: _loading
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.refresh),
          ),
        ],
      ),
      body: SafeArea(
        child: useRail
            ? Row(
                children: [
                  NavigationRail(
                    selectedIndex: _selectedIndex,
                    extended: extendRail,
                    onDestinationSelected: (i) => setState(() => _selectedIndex = i),
                    labelType: extendRail
                        ? NavigationRailLabelType.none
                        : NavigationRailLabelType.all,
                    destinations: destinations
                        .map(
                          (d) => NavigationRailDestination(
                            icon: d.icon,
                            selectedIcon: d.selectedIcon,
                            label: Text(d.label),
                          ),
                        )
                        .toList(),
                  ),
                  const VerticalDivider(width: 1),
                  Expanded(child: pages[_selectedIndex]),
                ],
              )
            : pages[_selectedIndex],
      ),
      bottomNavigationBar: useRail
          ? null
          : NavigationBar(
              selectedIndex: _selectedIndex,
              onDestinationSelected: (i) => setState(() => _selectedIndex = i),
              destinations: destinations,
            ),
    );
  }

  NodeSummary? _resolveSelectedNode() {
    if (_nodes.isEmpty) return null;
    if (_selectedNodeId != null) {
      for (final n in _nodes) {
        if (n.nodeId == _selectedNodeId) return n;
      }
    }
    return _nodes.first;
  }

  Widget _buildNodeDetailContent(NodeSummary n) {
    final loc = n.lastLocation;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Row(
          children: [
            Icon(_iconForDeviceClass(n.deviceClass), size: 28),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    n.hostname,
                    style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600),
                  ),
                  Text(
                    '${n.clientGroup} · ${n.platform ?? n.deviceClass} · ${n.arch ?? 'unknown'}',
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                ],
              ),
            ),
            Chip(
              label: Text(n.status),
              visualDensity: VisualDensity.compact,
            ),
          ],
        ),
        const SizedBox(height: 16),
        Wrap(
          spacing: 10,
          runSpacing: 10,
          children: [
            _metricPill('CPU', '${n.cpuUsagePct.toStringAsFixed(0)}%'),
            _metricPill('RAM', '${n.ramUsagePct.toStringAsFixed(0)}%'),
            _metricPill('Load', n.load1.toStringAsFixed(2)),
            if (n.batteryPct != null)
              _metricPill('Battery', '${n.batteryPct!.toStringAsFixed(0)}%'),
            if (n.containersTotal > 0)
              _metricPill('Containers', '${n.containersRunning}/${n.containersTotal}'),
          ],
        ),
        const SizedBox(height: 16),
        Card(
          child: ListTile(
            leading: const Icon(Icons.location_on_outlined),
            title: Text(
              loc?.zone != null && loc!.zone!.isNotEmpty
                  ? 'Place: ${loc.zone}'
                  : (loc != null ? 'Last GPS Position' : 'No GPS coordinates yet'),
            ),
            subtitle: Text(
              loc != null
                  ? '${loc.lat.toStringAsFixed(5)}, ${loc.lon.toStringAsFixed(5)}'
                      '${loc.accuracyM != null ? ' (±${loc.accuracyM!.round()}m)' : ''}'
                      '${loc.source != null ? ' · ${loc.source}' : ''}'
                  : 'Enable opt-in location tracking or pin this device on the Geo Map.',
            ),
          ),
        ),
        const SizedBox(height: 8),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Device Metadata', style: TextStyle(fontWeight: FontWeight.w600)),
                const SizedBox(height: 6),
                Text('Node ID: ${n.nodeId}'),
                Text('Circle / Group: ${n.clientGroup}'),
                Text('Class: ${n.deviceClass}'),
                if (n.lastSeen != null) Text('Last seen: ${n.lastSeen}'),
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _metricPill(String label, String value) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: Theme.of(context).dividerColor),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(label, style: Theme.of(context).textTheme.labelSmall),
          Text(value, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 15)),
        ],
      ),
    );
  }

  void _showMobileNodeSheet(NodeSummary n) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (ctx) => SizedBox(
        height: MediaQuery.sizeOf(ctx).height * 0.62,
        child: _buildNodeDetailContent(n),
      ),
    );
  }

  Widget _buildNodeCard(NodeSummary n, {required bool selected, required bool splitPane}) {
    final loc = n.lastLocation;
    return Card(
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: selected && splitPane
            ? BorderSide(color: Theme.of(context).colorScheme.primary, width: 1.5)
            : BorderSide.none,
      ),
      child: InkWell(
        borderRadius: BorderRadius.circular(12),
        onTap: () {
          setState(() => _selectedNodeId = n.nodeId);
          if (!splitPane) {
            _showMobileNodeSheet(n);
          }
        },
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          child: Row(
            children: [
              Icon(_iconForDeviceClass(n.deviceClass)),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      n.hostname,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontWeight: FontWeight.w600),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      '${n.clientGroup} · ${n.platform ?? n.deviceClass} · '
                      'CPU ${n.cpuUsagePct.toStringAsFixed(0)}% · '
                      'RAM ${n.ramUsagePct.toStringAsFixed(0)}%'
                      '${n.batteryPct != null ? ' · Batt ${n.batteryPct!.toStringAsFixed(0)}%' : ''}',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.bodySmall,
                    ),
                    if (loc?.zone != null && loc!.zone!.isNotEmpty)
                      Text(
                        'At ${loc.zone}',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: Theme.of(context).textTheme.labelSmall,
                      ),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              Chip(
                label: Text(n.status),
                visualDensity: VisualDensity.compact,
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildFleetView() {
    const filters = [
      (null, 'All'),
      ('server', 'Servers'),
      ('workstation', 'Workstations'),
      ('mobile', 'Mobile'),
      ('iot', 'IoT'),
    ];
    return Column(
      children: [
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
          child: Row(
            children: filters.map((item) {
              final selected = _deviceClassFilter == item.$1;
              return Padding(
                padding: const EdgeInsets.only(right: 8),
                child: FilterChip(
                  label: Text(item.$2),
                  selected: selected,
                  onSelected: (_) {
                    setState(() => _deviceClassFilter = item.$1);
                    _refreshAll();
                  },
                ),
              );
            }).toList(),
          ),
        ),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
            child: Card(
              color: Theme.of(context).colorScheme.errorContainer,
              child: ListTile(
                leading: const Icon(Icons.warning_amber_rounded),
                title: Text(_error!),
                trailing: TextButton(
                  onPressed: () => setState(() => _selectedIndex = 3),
                  child: const Text('Configure'),
                ),
              ),
            ),
          ),
        Expanded(
          child: _nodes.isEmpty
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(24),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.monitor_heart_outlined, size: 48),
                        const SizedBox(height: 12),
                        const Text(
                          'No devices loaded yet',
                          style: TextStyle(fontWeight: FontWeight.w600),
                        ),
                        const SizedBox(height: 6),
                        const Text(
                          'Connect to your self-hosted or cloud Hub in the Connect tab, or enable monitoring for this device.',
                          textAlign: TextAlign.center,
                        ),
                        const SizedBox(height: 12),
                        FilledButton.tonal(
                          onPressed: _refreshAll,
                          child: const Text('Load Fleet'),
                        ),
                      ],
                    ),
                  ),
                )
              : LayoutBuilder(
                  builder: (context, constraints) {
                    final screenWidth = MediaQuery.sizeOf(context).width;
                    final hinge = _findVerticalHinge(context);
                    final showSplitPane =
                        hinge != null || constraints.maxWidth >= 820 || screenWidth >= 900;
                    final selectedNode = _resolveSelectedNode();

                    Widget buildAdaptiveGrid({required bool split}) {
                      return RefreshIndicator(
                        onRefresh: _refreshAll,
                        child: GridView.builder(
                          padding: const EdgeInsets.all(16),
                          gridDelegate: SliverGridDelegateWithMaxCrossAxisExtent(
                            maxCrossAxisExtent: split ? 440 : 460,
                            mainAxisExtent: 96,
                            crossAxisSpacing: 10,
                            mainAxisSpacing: 10,
                          ),
                          itemCount: _nodes.length,
                          itemBuilder: (context, idx) {
                            final n = _nodes[idx];
                            return _buildNodeCard(
                              n,
                              selected: selectedNode?.nodeId == n.nodeId,
                              splitPane: split,
                            );
                          },
                        ),
                      );
                    }

                    if (!showSplitPane || selectedNode == null) {
                      return buildAdaptiveGrid(split: false);
                    }

                    // Hinge-aware two-pane split for foldables (Galaxy Z Fold / Pixel Fold)
                    if (hinge != null && hinge.left > 240) {
                      final railOffset = screenWidth - constraints.maxWidth;
                      final leftPaneWidth =
                          (hinge.left - railOffset).clamp(240.0, constraints.maxWidth - 280.0);
                      return Row(
                        children: [
                          SizedBox(
                            width: leftPaneWidth,
                            child: buildAdaptiveGrid(split: true),
                          ),
                          SizedBox(width: hinge.width.clamp(8.0, 48.0)),
                          Expanded(child: _buildNodeDetailContent(selectedNode)),
                        ],
                      );
                    }

                    // Standard tablet / iPad / desktop master-detail split
                    return Row(
                      children: [
                        Expanded(flex: 3, child: buildAdaptiveGrid(split: true)),
                        const VerticalDivider(width: 1),
                        Expanded(
                          flex: 2,
                          child: _buildNodeDetailContent(selectedNode),
                        ),
                      ],
                    );
                  },
                ),
        ),
      ],
    );
  }

  Widget _buildAlertsView() {
    if (_alerts.isEmpty) {
      return const Center(
        child: Text('No active alerts. Your fleet looks healthy.'),
      );
    }
    return _constrainReadable(
      ListView.builder(
        padding: const EdgeInsets.all(16),
        itemCount: _alerts.length,
        itemBuilder: (context, idx) {
          final a = _alerts[idx];
          return Card(
            margin: const EdgeInsets.only(bottom: 10),
            child: ListTile(
              leading: Icon(
                Icons.warning_rounded,
                color: a.severity == 'CRITICAL' ? Colors.red : Colors.amber,
              ),
              title: Text('${a.nodeId}: ${a.subject}'),
              subtitle: Text('${a.message} (${a.state})'),
              trailing: a.state == 'FIRING'
                  ? OutlinedButton(
                      onPressed: () async {
                        await HubClient(config: _config).acknowledgeAlert(a.id);
                        await _refreshAll();
                      },
                      child: const Text('Ack'),
                    )
                  : null,
            ),
          );
        },
      ),
    );
  }

  Future<void> _toggleLocationTracking(bool enable) async {
    setState(() {
      _agent.includeLocation = enable;
      if (!enable) {
        _locationStatus = null;
      }
    });
    await _persistLocalConfig();
    if (!enable) return;
    await _refreshGpsFix(requestPermission: true);
  }

  Future<void> _refreshGpsFix({required bool requestPermission}) async {
    if (_locating) return;
    setState(() {
      _locating = true;
      _locationStatus = 'Acquiring GPS fix…';
    });
    try {
      final loc = await _locationService.fetchLocation(
        requestPermission: requestPermission,
      );
      if (!mounted) return;
      if (loc != null) {
        setState(() {
          _agent.lastLocation = loc;
          final acc = loc.accuracyM != null ? ' (±${loc.accuracyM!.round()}m)' : '';
          _locationStatus =
              '${loc.lat.toStringAsFixed(5)}, ${loc.lon.toStringAsFixed(5)}$acc';
        });
        if (_agent.isRunning) {
          await _agent.sendNow(
            onStatusChanged: () {
              if (mounted) setState(() {});
            },
          );
        }
      } else {
        setState(() {
          _locationStatus =
              'Location unavailable — grant Location permission in Android Settings.';
        });
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Could not acquire GPS fix. Allow Location permission for OpenMeerkat in Settings.',
            ),
          ),
        );
      }
    } finally {
      if (mounted) {
        setState(() {
          _locating = false;
        });
      }
    }
  }

  Widget _buildThisDeviceView() {
    final hw = EmbeddedDeviceAgent.collectHardwareSummary();
    final loc = _agent.lastLocation;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Card(
          child: SwitchListTile(
            title: const Text('Monitor this device'),
            subtitle: Text(_agent.statusMessage),
            value: _agent.isRunning,
            onChanged: _agentBusy ? null : _toggleAgent,
          ),
        ),
        const SizedBox(height: 8),
        Card(
          child: Column(
            children: [
              SwitchListTile(
                title: const Text('Opt-in device location tracking'),
                subtitle: Text(
                  _locationStatus ??
                      (loc != null
                          ? 'GPS: ${loc.lat.toStringAsFixed(5)}, ${loc.lon.toStringAsFixed(5)}'
                          : 'Include device GPS coordinates in check-ins for the Fleet Geo Map.'),
                ),
                value: _agent.includeLocation,
                onChanged: _locating ? null : _toggleLocationTracking,
              ),
              if (_agent.includeLocation)
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                  child: Row(
                    children: [
                      FilledButton.tonalIcon(
                        onPressed: _locating
                            ? null
                            : () => _refreshGpsFix(requestPermission: true),
                        icon: const Icon(Icons.my_location, size: 18),
                        label: Text(_locating ? 'Locating…' : 'Update GPS Now'),
                      ),
                    ],
                  ),
                ),
            ],
          ),
        ),
        const SizedBox(height: 8),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Local Device Identity',
                  style: TextStyle(fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 8),
                Text('Node ID: ${_agent.nodeId}'),
                Text('Platform: ${EmbeddedDeviceAgent.detectPlatform()}'),
                Text('Device class: ${EmbeddedDeviceAgent.detectDeviceClass()}'),
                Text('CPU cores: ${hw['cpu_cores']}'),
                Text('Hub stream: ${_config.agentStreamUrl}'),
                if (loc != null)
                  Text(
                    'Last GPS fix: ${loc.lat.toStringAsFixed(5)}, ${loc.lon.toStringAsFixed(5)}'
                    '${loc.accuracyM != null ? ' (±${loc.accuracyM!.round()}m)' : ''}',
                  ),
                if (_agent.lastSentAt != null)
                  Text('Last telemetry push: ${_agent.lastSentAt!.toLocal()}'),
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildConnectView() {
    final storeLabel = Platform.isAndroid
        ? 'Google Play'
        : (Platform.isIOS || Platform.isMacOS)
            ? 'App Store'
            : 'OpenMeerkat Cloud';
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        _createAccountMode
                            ? 'Create Free OpenMeerkat Account'
                            : 'Sign In to OpenMeerkat Cloud',
                        style: const TextStyle(fontWeight: FontWeight.w600),
                      ),
                    ),
                    TextButton(
                      onPressed: _signingIn
                          ? null
                          : () => setState(
                                () => _createAccountMode = !_createAccountMode,
                              ),
                      child: Text(
                        _createAccountMode ? 'Have an account? Sign In' : 'Create Account',
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 4),
                Text(
                  _signedInLabel != null
                      ? 'Signed in as $_signedInLabel · Active plan: ${_activeTier.toUpperCase()}'
                      : _createAccountMode
                          ? 'Start free with up to 3 devices. Upgrade anytime via $storeLabel.'
                          : 'Sign in with your OpenMeerkat Cloud or Dedicated Box account.',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: _hubUrlCtrl,
                  enabled: !_config.lockedByMdm && !_signingIn,
                  keyboardType: TextInputType.url,
                  decoration: const InputDecoration(
                    labelText: 'Hub URL',
                    hintText: 'https://app.openmeerkat.com',
                    border: OutlineInputBorder(),
                  ),
                ),
                if (_createAccountMode) ...[
                  const SizedBox(height: 10),
                  TextField(
                    controller: _displayNameCtrl,
                    enabled: !_signingIn,
                    decoration: const InputDecoration(
                      labelText: 'Your Name',
                      hintText: 'Kyle',
                      border: OutlineInputBorder(),
                    ),
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    controller: _workspaceCtrl,
                    enabled: !_signingIn,
                    decoration: const InputDecoration(
                      labelText: 'Workspace / Family Circle Name (optional)',
                      hintText: 'My Home & Family',
                      border: OutlineInputBorder(),
                    ),
                  ),
                ],
                const SizedBox(height: 10),
                TextField(
                  controller: _emailCtrl,
                  enabled: !_signingIn,
                  keyboardType: TextInputType.emailAddress,
                  decoration: const InputDecoration(
                    labelText: 'Account Email',
                    hintText: 'you@example.com',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: _passwordCtrl,
                  enabled: !_signingIn,
                  obscureText: true,
                  decoration: InputDecoration(
                    labelText: _createAccountMode
                        ? 'Password (min 8 characters)'
                        : 'Password',
                    border: const OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    FilledButton(
                      onPressed: _signingIn
                          ? null
                          : (_createAccountMode
                              ? _registerWithPassword
                              : _signInWithPassword),
                      child: Text(
                        _signingIn
                            ? (_createAccountMode ? 'Creating account…' : 'Signing in…')
                            : (_createAccountMode ? 'Create Free Account' : 'Sign In'),
                      ),
                    ),
                    if (_config.operatorToken.isNotEmpty)
                      OutlinedButton(
                        onPressed: _promptDeleteAccount,
                        child: const Text('Delete Account'),
                      ),
                  ],
                ),
              ],
            ),
          ),
        ),
        if (_storePlans.isNotEmpty) ...[
          const SizedBox(height: 12),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          'Plans & Upgrades ($storeLabel)',
                          style: const TextStyle(fontWeight: FontWeight.w600),
                        ),
                      ),
                      Chip(
                        label: Text(_activeTier.toUpperCase()),
                        visualDensity: VisualDensity.compact,
                      ),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Row(
                    children: [
                      ChoiceChip(
                        label: const Text('Monthly'),
                        selected: !_billingYearly,
                        onSelected: (_) => setState(() => _billingYearly = false),
                      ),
                      const SizedBox(width: 8),
                      ChoiceChip(
                        label: const Text('Yearly (2 mo free)'),
                        selected: _billingYearly,
                        onSelected: (_) => setState(() => _billingYearly = true),
                      ),
                      const Spacer(),
                      if (_storeBilling.isSupportedPlatform)
                        TextButton(
                          onPressed: _storeBusy ? null : _restoreStorePurchases,
                          child: const Text('Restore'),
                        ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  ..._storePlans.map((plan) {
                    final sku = _billingYearly ? plan.yearlySku : plan.monthlySku;
                    final storeProduct = _storeBilling.productsById[sku];
                    final fallbackPrice = _billingYearly
                        ? '\$${plan.yearlyPriceUsd.toStringAsFixed(0)}/yr'
                        : '\$${plan.monthlyPriceUsd.toStringAsFixed(0)}/mo';
                    final priceLabel = storeProduct?.price ?? fallbackPrice;
                    final isCurrent = _activeTier.toLowerCase() == plan.tier.toLowerCase();
                    return ListTile(
                      contentPadding: EdgeInsets.zero,
                      title: Text('${plan.title} · $priceLabel'),
                      subtitle: Text(plan.summary),
                      trailing: isCurrent
                          ? const Chip(
                              label: Text('Current'),
                              visualDensity: VisualDensity.compact,
                            )
                          : FilledButton.tonal(
                              onPressed: _storeBusy ? null : () => _buyStorePlan(plan),
                              child: const Text('Upgrade'),
                            ),
                    );
                  }),
                ],
              ),
            ),
          ),
        ],
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Quick Pair (QR / Enrollment URI)',
                  style: TextStyle(fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: _pairingUriCtrl,
                  enabled: !_config.lockedByMdm,
                  decoration: const InputDecoration(
                    labelText: 'meerkat42://enroll?hub=...&token=...',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 8),
                FilledButton.tonal(
                  onPressed: _config.lockedByMdm ? null : _applyPairingUri,
                  child: const Text('Apply Pairing URI'),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Hub Connection',
                  style: TextStyle(fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: _hubUrlCtrl,
                  enabled: !_config.lockedByMdm,
                  decoration: const InputDecoration(
                    labelText: 'Hub URL (https://monitor.example.com)',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: _operatorTokenCtrl,
                  obscureText: true,
                  decoration: const InputDecoration(
                    labelText: 'Operator / API Token (for Fleet & Alerts)',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: _enrollTokenCtrl,
                  obscureText: true,
                  enabled: !_config.lockedByMdm,
                  decoration: const InputDecoration(
                    labelText: 'Agent Enrollment Token (for This Device)',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: _groupCtrl,
                  enabled: !_config.lockedByMdm,
                  decoration: const InputDecoration(
                    labelText: 'Room / Client Group',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 12),
                FilledButton(
                  onPressed: _saveManualConfig,
                  child: const Text('Save & Connect'),
                ),
              ],
            ),
          ),
        ),
        if (_enterpriseFeatures.isNotEmpty) ...[
          const SizedBox(height: 12),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Hub Edition: ${_activeTier.toUpperCase()}',
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                  const SizedBox(height: 8),
                  ..._enterpriseFeatures.map(
                    (f) => ListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      title: Text(f.name),
                      subtitle: Text(f.description),
                      trailing: Chip(
                        label: Text(f.enabled ? 'Active' : 'Enterprise'),
                        visualDensity: VisualDensity.compact,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ],
    );
  }

  IconData _iconForDeviceClass(String deviceClass) {
    switch (deviceClass) {
      case 'workstation':
        return Icons.laptop_mac;
      case 'mobile':
        return Icons.smartphone;
      case 'iot':
        return Icons.memory;
      default:
        return Icons.dns;
    }
  }
}
