import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:material_ui/material_ui.dart';

import '../core/device_agent.dart';
import '../core/device_location_service.dart';
import '../core/hub_client.dart';
import '../core/managed_config.dart';
import '../core/models.dart';

class MeerkatShell extends StatefulWidget {
  const MeerkatShell({super.key});

  @override
  State<MeerkatShell> createState() => _MeerkatShellState();
}

class _MeerkatShellState extends State<MeerkatShell> {
  int _selectedIndex = 0;
  HubConnectionConfig _config = const HubConnectionConfig(
    hubBaseUrl: 'https://app.openmeerkat.com',
    operatorToken: '',
  );
  final ManagedConfigService _mdmService = ManagedConfigService();
  final DeviceLocationService _locationService = DeviceLocationService();
  late EmbeddedDeviceAgent _agent;

  String? _deviceClassFilter;
  List<NodeSummary> _nodes = const [];
  List<AlertItem> _alerts = const [];
  List<EnterpriseFeatureStatus> _enterpriseFeatures = const [];
  String _activeTier = 'community';
  bool _loading = false;
  bool _signingIn = false;
  bool _agentBusy = false;
  bool _locating = false;
  String? _locationStatus;
  String? _signedInLabel;
  String? _error;

  final _hubUrlCtrl = TextEditingController(text: 'https://app.openmeerkat.com');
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
      return File('/data/user/0/com.fortytwooclock.meerkat_app/files/meerkat_config.json');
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
  }

  @override
  void dispose() {
    _agent.stop();
    _hubUrlCtrl.dispose();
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

  @override
  Widget build(BuildContext context) {
    final isWide = MediaQuery.sizeOf(context).width >= 760;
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
      _buildThisDeviceView(),
      _buildConnectView(),
    ];

    return Scaffold(
      appBar: AppBar(
        title: const Text('Meerkat42'),
        actions: [
          if (_config.lockedByMdm)
            const Padding(
              padding: EdgeInsets.only(right: 8),
              child: Chip(label: Text('Enterprise MDM')),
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
      body: isWide
          ? Row(
              children: [
                NavigationRail(
                  selectedIndex: _selectedIndex,
                  onDestinationSelected: (i) => setState(() => _selectedIndex = i),
                  labelType: NavigationRailLabelType.all,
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
      bottomNavigationBar: isWide
          ? null
          : NavigationBar(
              selectedIndex: _selectedIndex,
              onDestinationSelected: (i) => setState(() => _selectedIndex = i),
              destinations: destinations,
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
              : RefreshIndicator(
                  onRefresh: _refreshAll,
                  child: ListView.builder(
                    padding: const EdgeInsets.all(16),
                    itemCount: _nodes.length,
                    itemBuilder: (context, idx) {
                      final n = _nodes[idx];
                      return Card(
                        margin: const EdgeInsets.only(bottom: 10),
                        child: ListTile(
                          leading: Icon(_iconForDeviceClass(n.deviceClass)),
                          title: Text(n.hostname),
                          subtitle: Text(
                            '${n.clientGroup} · ${n.platform ?? n.deviceClass} · '
                            'CPU ${n.cpuUsagePct.toStringAsFixed(0)}% · '
                            'RAM ${n.ramUsagePct.toStringAsFixed(0)}%'
                            '${n.batteryPct != null ? ' · Batt ${n.batteryPct!.toStringAsFixed(0)}%' : ''}',
                          ),
                          trailing: Chip(
                            label: Text(n.status),
                            visualDensity: VisualDensity.compact,
                          ),
                        ),
                      );
                    },
                  ),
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
    return ListView.builder(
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
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Sign In to OpenMeerkat Cloud',
                  style: TextStyle(fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 4),
                Text(
                  _signedInLabel != null
                      ? 'Signed in as $_signedInLabel'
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
                  decoration: const InputDecoration(
                    labelText: 'Password',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 12),
                FilledButton(
                  onPressed: _signingIn ? null : _signInWithPassword,
                  child: Text(_signingIn ? 'Signing in…' : 'Sign In'),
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
