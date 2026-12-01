import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:ui' show DisplayFeature, DisplayFeatureType;

import 'package:material_ui/material_ui.dart';

import '../core/auth_browser_service.dart';
import '../core/background_monitor_service.dart';
import '../core/device_agent.dart';
import '../core/device_location_service.dart';
import '../core/hub_client.dart';
import '../core/managed_config.dart';
import '../core/models.dart';
import '../core/store_billing_service.dart';
import 'fleet_map_view.dart';

class MeerkatShell extends StatefulWidget {
  const MeerkatShell({super.key});

  @override
  State<MeerkatShell> createState() => _MeerkatShellState();
}

class _MeerkatShellState extends State<MeerkatShell> with WidgetsBindingObserver {
  int _selectedIndex = 0;
  String? _selectedNodeId;
  HubConnectionConfig _config = const HubConnectionConfig(
    hubBaseUrl: 'https://app.openmeerkat.com',
    operatorToken: '',
  );
  final ManagedConfigService _mdmService = ManagedConfigService();
  final DeviceLocationService _locationService = DeviceLocationService();
  final BackgroundMonitorService _bgMonitor = BackgroundMonitorService();
  final StoreBillingService _storeBilling = StoreBillingService();
  late EmbeddedDeviceAgent _agent;

  String? _deviceClassFilter;
  List<NodeSummary> _nodes = const [];
  List<AlertItem> _alerts = const [];
  List<GeofenceZoneSummary> _geofences = const [];
  String _mapStyle = 'fiord';
  double? _mapFocusLat;
  double? _mapFocusLon;
  int _mapFocusSeq = 0;
  int _mapFitAllSeq = 0;
  List<EnterpriseFeatureStatus> _enterpriseFeatures = const [];
  List<StorePlanItem> _storePlans = const [];
  String _activeTier = 'community';
  bool _loading = false;
  bool _signingIn = false;
  bool _browserAuthEnabled = true;
  bool _browserAuthWaiting = false;
  String? _pendingAuthHubUrl;
  String? _pendingAuthState;
  String? _pendingAuthPollToken;
  Timer? _browserAuthPollTimer;
  bool _createAccountMode = false;
  bool _otpSent = false;
  bool _billingYearly = false;
  bool _storeBusy = false;
  bool _agentBusy = false;
  bool _locating = false;
  bool _checkinBusy = false;
  bool _monitoringDesired = false;
  BackgroundMonitorStatus? _bgStatus;
  String? _macLocationPerm;
  String? _locationStatus;
  String? _signedInLabel;
  String? _error;

  /// True when the device is paired with a write-only Agent Enrollment Token and
  /// has no owner/operator session — hides Fleet & Alerts so this device only
  /// monitors itself without seeing other devices.
  bool get _isMonitorOnlyMode =>
      _config.operatorToken.isEmpty && _config.enrollmentToken.isNotEmpty;

  final _hubUrlCtrl = TextEditingController(text: 'https://app.openmeerkat.com');
  final _displayNameCtrl = TextEditingController();
  final _workspaceCtrl = TextEditingController();
  final _emailCtrl = TextEditingController();
  final _passwordCtrl = TextEditingController();
  final _otpCodeCtrl = TextEditingController();
  final _monitorOnlyTokenCtrl = TextEditingController();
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
    final payload = jsonEncode({
      'hub_base_url': _config.hubBaseUrl,
      'operator_token': _config.operatorToken,
      'enrollment_token': _config.enrollmentToken,
      'client_group': _config.clientGroup,
      'node_id': _agent.nodeId,
      'signed_in_label': _signedInLabel,
      'include_location': _agent.includeLocation,
      'monitoring_enabled': _monitoringDesired,
    });
    if (_bgMonitor.isSupported) {
      await _bgMonitor.saveConfigJson(payload);
    }
    try {
      final file = _localConfigFile();
      if (file == null) return;
      await file.parent.create(recursive: true);
      await file.writeAsString(payload);
    } catch (_) {
      // Ignore storage failures in test/sandboxed environments
    }
  }

  Future<void> _refreshBackgroundStatus() async {
    if (Platform.isMacOS) {
      final perm = await _locationService.getPermissionStatus();
      if (mounted && perm != null) {
        setState(() {
          _macLocationPerm = perm;
        });
      }
    }
    if (!_bgMonitor.isSupported) return;
    final st = await _bgMonitor.getStatus();
    if (mounted && st != null) {
      setState(() {
        _bgStatus = st;
      });
    }
  }

  Future<void> _syncNativeBackgroundMonitor({bool? enabledOverride}) async {
    if (!_bgMonitor.isSupported) return;
    final enabled = enabledOverride ?? _monitoringDesired;
    final authToken = _config.enrollmentToken.isNotEmpty
        ? _config.enrollmentToken
        : _config.operatorToken;
    final st = await _bgMonitor.configure(
      enabled: enabled && authToken.isNotEmpty,
      includeLocation: _agent.includeLocation,
      hubBaseUrl: _config.restBaseUrl,
      authToken: authToken,
      nodeId: _agent.nodeId,
      clientGroup: _config.clientGroup,
      hostname: _agent.displayHostname,
    );
    if (mounted && st != null) {
      setState(() {
        _bgStatus = st;
      });
    }
  }

  EmbeddedDeviceAgent _createAgent(String nodeId, {bool includeLocation = false}) {
    final agent = EmbeddedDeviceAgent(
      nodeId: nodeId,
      locationProvider: () => _locationService.fetchLocation(requestPermission: false),
      batteryProvider: () async {
        final st = await _bgMonitor.getStatus();
        if (st?.batteryPct == null) return null;
        return (pct: st!.batteryPct!, charging: st.charging);
      },
    );
    agent.includeLocation = includeLocation;
    return agent;
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _agent = _createAgent(_generateNodeId());
    _initConfigs();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      if (_browserAuthWaiting) {
        _pollBrowserAuthOnce();
      }
      _refreshBackgroundStatus();
      if (_monitoringDesired && !_agent.isRunning && !_agentBusy) {
        final token = _config.enrollmentToken.isNotEmpty
            ? _config.enrollmentToken
            : _config.operatorToken;
        if (token.isNotEmpty) {
          _toggleAgent(true);
        }
      }
    } else if (state == AppLifecycleState.paused) {
      if (_monitoringDesired) {
        _syncNativeBackgroundMonitor(enabledOverride: true);
      }
    }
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
      await _refreshBackgroundStatus();
      return;
    }
    try {
      String? raw;
      if (_bgMonitor.isSupported) {
        raw = await _bgMonitor.loadConfigJson();
      }
      if (raw == null || raw.isEmpty) {
        final file = _localConfigFile();
        if (file != null && await file.exists()) {
          raw = await file.readAsString();
        }
      }
      if (raw != null && raw.isNotEmpty) {
        final data = decodeJsonObject(raw);
        final savedNodeId = data['node_id'] as String?;
        final savedHub = data['hub_base_url'] as String?;
        final savedOp = data['operator_token'] as String?;
        final savedEnroll = data['enrollment_token'] as String?;
        final savedGroup = data['client_group'] as String?;
        final savedLabel = data['signed_in_label'] as String?;
        final savedIncludeLocation = data['include_location'] == true;
        final savedMonitoring = data['monitoring_enabled'] == true;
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
            _monitoringDesired = savedMonitoring;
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
          if (_monitoringDesired &&
              (_config.enrollmentToken.isNotEmpty || _config.operatorToken.isNotEmpty)) {
            await _toggleAgent(true);
          }
        }
      }
    } catch (_) {
      // Ignore corrupt/unavailable local storage
    }
    await _initStoreBilling();
    await _refreshBackgroundStatus();
    await _detectAuthProviders();
  }

  @override
  void dispose() {
    _browserAuthPollTimer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    _agent.stop();
    _storeBilling.dispose();
    _hubUrlCtrl.dispose();
    _displayNameCtrl.dispose();
    _workspaceCtrl.dispose();
    _emailCtrl.dispose();
    _passwordCtrl.dispose();
    _otpCodeCtrl.dispose();
    _monitorOnlyTokenCtrl.dispose();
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
        client.listGeofences(),
      ]);
      if (!mounted) return;
      final lic = results[2]
          as ({String tier, List<EnterpriseFeatureStatus> enterprise});
      setState(() {
        _nodes = results[0] as List<NodeSummary>;
        _alerts = results[1] as List<AlertItem>;
        _activeTier = lic.tier;
        _enterpriseFeatures = lic.enterprise;
        _geofences = results[3] as List<GeofenceZoneSummary>;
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

  Future<void> _detectAuthProviders() async {
    final hubUrl = _hubUrlCtrl.text.trim().isEmpty
        ? _config.hubBaseUrl
        : _hubUrlCtrl.text.trim();
    try {
      final client = HubClient(
        config: HubConnectionConfig(hubBaseUrl: hubUrl, operatorToken: ''),
      );
      final providers = await client.getAuthProviders();
      if (mounted) {
        setState(() {
          _browserAuthEnabled = providers.mobileBrowserAuthEnabled;
        });
      }
    } catch (_) {
      // Keep default visibility for OpenMeerkat Cloud if offline during startup
    }
  }

  void _cancelBrowserAuth({String? message}) {
    _browserAuthPollTimer?.cancel();
    _browserAuthPollTimer = null;
    _pendingAuthState = null;
    _pendingAuthPollToken = null;
    _pendingAuthHubUrl = null;
    if (mounted) {
      setState(() {
        _browserAuthWaiting = false;
        _signingIn = false;
      });
      if (message != null && message.isNotEmpty) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(message)),
        );
      }
    }
  }

  Future<void> _pollBrowserAuthOnce() async {
    final state = _pendingAuthState;
    final pollToken = _pendingAuthPollToken;
    final hubUrl = _pendingAuthHubUrl;
    if (state == null || pollToken == null || hubUrl == null) return;
    try {
      final client = HubClient(
        config: HubConnectionConfig(hubBaseUrl: hubUrl, operatorToken: ''),
      );
      final res = await client.pollMobileBrowserAuth(
        state: state,
        pollToken: pollToken,
      );
      if (!res.completed) return;

      _browserAuthPollTimer?.cancel();
      _browserAuthPollTimer = null;
      _pendingAuthState = null;
      _pendingAuthPollToken = null;
      _pendingAuthHubUrl = null;
      if (!mounted) return;

      setState(() {
        _browserAuthWaiting = false;
        _signingIn = false;
        _config = _config.copyWith(
          hubBaseUrl: hubUrl,
          operatorToken: res.token,
        );
        _hubUrlCtrl.text = hubUrl;
        _operatorTokenCtrl.text = res.token;
        _signedInLabel = '${res.tenantName} (${res.email})';
        _createAccountMode = false;
        _selectedIndex = 0;
      });
      await _persistLocalConfig();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Signed in to ${res.tenantName} as ${res.email}'),
        ),
      );
      await _refreshAll();
    } on HubApiException catch (e) {
      if (e.statusCode == 404 || e.statusCode == 401) {
        _cancelBrowserAuth(message: e.message);
      }
    } catch (_) {
      // Transient network hiccup while browser is in foreground; next tick retries.
    }
  }

  Future<void> _startFirstPartyBrowserSignIn() async {
    final hubUrl = _hubUrlCtrl.text.trim().isEmpty
        ? 'https://app.openmeerkat.com'
        : _hubUrlCtrl.text.trim();
    setState(() {
      _signingIn = true;
      _browserAuthWaiting = true;
      _error = null;
    });
    try {
      final client = HubClient(
        config: HubConnectionConfig(hubBaseUrl: hubUrl, operatorToken: ''),
      );
      final session = await client.startMobileBrowserAuth(
        deviceName: _agent.nodeId,
        platform: EmbeddedDeviceAgent.detectPlatform(),
      );
      _pendingAuthHubUrl = hubUrl;
      _pendingAuthState = session.state;
      _pendingAuthPollToken = session.pollToken;

      _browserAuthPollTimer?.cancel();
      _browserAuthPollTimer = Timer.periodic(
        const Duration(milliseconds: 1500),
        (_) => _pollBrowserAuthOnce(),
      );

      final outcome = await AuthBrowserService.openAuthSession(
        url: session.authUrl,
        callbackScheme: session.callbackScheme,
      );
      if (outcome == BrowserAuthLaunchOutcome.cancelled) {
        _cancelBrowserAuth(message: 'Sign-in cancelled.');
        return;
      }
      if (outcome == BrowserAuthLaunchOutcome.callbackReceived) {
        await _pollBrowserAuthOnce();
      }
    } catch (e) {
      _cancelBrowserAuth(message: 'Could not launch browser sign-in: $e');
    }
  }

  Future<void> _sendEmailOtp() async {
    final hubUrl = _hubUrlCtrl.text.trim().isEmpty
        ? 'https://app.openmeerkat.com'
        : _hubUrlCtrl.text.trim();
    final email = _emailCtrl.text.trim();
    if (email.isEmpty || !email.contains('@')) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Enter your email address first.')),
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
      await client.startEmailOtp(email: email);
      if (!mounted) return;
      setState(() {
        _otpSent = true;
      });
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Sent a 6-digit sign-in code to $email')),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Could not send code: $e')),
      );
    } finally {
      if (mounted) {
        setState(() {
          _signingIn = false;
        });
      }
    }
  }

  Future<void> _verifyEmailOtp() async {
    final hubUrl = _hubUrlCtrl.text.trim().isEmpty
        ? 'https://app.openmeerkat.com'
        : _hubUrlCtrl.text.trim();
    final email = _emailCtrl.text.trim();
    final code = _otpCodeCtrl.text.trim();
    if (email.isEmpty || code.length < 6) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Enter the 6-digit code from your email.')),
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
      final res = await client.verifyEmailOtp(email: email, code: code);
      if (!mounted) return;
      setState(() {
        _config = _config.copyWith(
          hubBaseUrl: hubUrl,
          operatorToken: res.token,
        );
        _hubUrlCtrl.text = hubUrl;
        _operatorTokenCtrl.text = res.token;
        _signedInLabel = '${res.tenantName} (${res.email})';
        _otpSent = false;
        _otpCodeCtrl.clear();
        _passwordCtrl.clear();
        _createAccountMode = false;
        _selectedIndex = 0;
      });
      await _persistLocalConfig();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Signed in to ${res.tenantName} as ${res.email}')),
      );
      await _refreshAll();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Invalid or expired code: $e')),
      );
    } finally {
      if (mounted) {
        setState(() {
          _signingIn = false;
        });
      }
    }
  }

  /// Connects this device using ONLY a write-only Agent Enrollment Token (or
  /// `meerkat42://enroll?...` URI) with NO owner/operator login, hiding the
  /// Fleet & Alerts tabs so this machine cannot view other fleet devices.
  Future<void> _activateMonitorOnlyMode() async {
    final rawInput = _monitorOnlyTokenCtrl.text.trim();
    if (rawInput.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Paste an Agent Enrollment Token or meerkat42://enroll URI.'),
        ),
      );
      return;
    }

    var hubUrl = _hubUrlCtrl.text.trim().isEmpty
        ? 'https://app.openmeerkat.com'
        : _hubUrlCtrl.text.trim();
    var enrollToken = rawInput;
    var group = _groupCtrl.text.trim().isEmpty ? 'default' : _groupCtrl.text.trim();

    if (rawInput.toLowerCase().startsWith('meerkat42://')) {
      final parsed = HubConnectionConfig.tryParseEnrollmentUri(rawInput);
      if (parsed == null || parsed.enrollmentToken.isEmpty) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Invalid enrollment URI. Expected meerkat42://enroll?hub=...&token=...'),
          ),
        );
        return;
      }
      hubUrl = parsed.hubBaseUrl;
      enrollToken = parsed.enrollmentToken;
      group = parsed.clientGroup;
    }

    setState(() {
      _config = _config.copyWith(
        hubBaseUrl: hubUrl,
        operatorToken: '',
        enrollmentToken: enrollToken,
        clientGroup: group,
      );
      _hubUrlCtrl.text = hubUrl;
      _operatorTokenCtrl.clear();
      _enrollTokenCtrl.text = enrollToken;
      _groupCtrl.text = group;
      _monitorOnlyTokenCtrl.clear();
      _signedInLabel = null;
      _nodes = const [];
      _alerts = const [];
      _selectedIndex = 0; // Index 0 in Monitor-Only mode is "This Device"
    });
    await _persistLocalConfig();
    await _toggleAgent(true);
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Monitor-Only Mode active — reporting this device only (other devices hidden).'),
      ),
    );
  }

  Future<void> _signOutAccount() async {
    setState(() {
      _config = _config.copyWith(operatorToken: '');
      _operatorTokenCtrl.clear();
      _signedInLabel = null;
      _nodes = const [];
      _alerts = const [];
      _geofences = const [];
      _otpSent = false;
      _otpCodeCtrl.clear();
      _selectedIndex = _isMonitorOnlyMode ? 0 : 4;
    });
    await _persistLocalConfig();
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Signed out of fleet account.')),
    );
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
      _monitoringDesired = false;
      await _agent.stop();
      await _syncNativeBackgroundMonitor(enabledOverride: false);
      await _persistLocalConfig();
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
      _monitoringDesired = true;
      await _persistLocalConfig();
      await _syncNativeBackgroundMonitor(enabledOverride: true);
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
    final monitorOnly = _isMonitorOnlyMode;
    final destinations = monitorOnly
        ? const [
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
          ]
        : const [
            NavigationDestination(
              icon: Icon(Icons.dns_outlined),
              selectedIcon: Icon(Icons.dns),
              label: 'Fleet',
            ),
            NavigationDestination(
              icon: Icon(Icons.map_outlined),
              selectedIcon: Icon(Icons.map),
              label: 'Map',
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

    final pages = monitorOnly
        ? [
            _constrainReadable(_buildThisDeviceView()),
            _constrainReadable(_buildConnectView(), maxWidth: 820),
          ]
        : [
            _buildFleetView(),
            _buildMapView(),
            _buildAlertsView(),
            _constrainReadable(_buildThisDeviceView()),
            _constrainReadable(_buildConnectView(), maxWidth: 820),
          ];

    final activeIndex = _selectedIndex.clamp(0, pages.length - 1);

    return Scaffold(
      appBar: AppBar(
        title: const Text('OpenMeerkat'),
        actions: [
          if (monitorOnly)
            const Padding(
              padding: EdgeInsets.only(right: 8),
              child: Chip(
                avatar: Icon(Icons.shield_outlined, size: 16),
                label: Text('Monitor-Only'),
                visualDensity: VisualDensity.compact,
              ),
            ),
          if (_config.lockedByMdm)
            const Padding(
              padding: EdgeInsets.only(right: 8),
              child: Chip(label: Text('Enterprise MDM')),
            ),
          if (!monitorOnly && _activeTier != 'community')
            Padding(
              padding: const EdgeInsets.only(right: 8),
              child: Chip(
                label: Text(_activeTier.toUpperCase()),
                visualDensity: VisualDensity.compact,
              ),
            ),
          if (!monitorOnly)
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
                    selectedIndex: activeIndex,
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
                  Expanded(child: pages[activeIndex]),
                ],
              )
            : pages[activeIndex],
      ),
      bottomNavigationBar: useRail
          ? null
          : NavigationBar(
              selectedIndex: activeIndex,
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
                  : 'Enable opt-in location tracking on This Device or pin this device on the Geo Map.',
            ),
            trailing: loc != null && !_isMonitorOnlyMode
                ? TextButton.icon(
                    onPressed: () {
                      Navigator.of(context).maybePop();
                      _focusNodeOnMap(n, switchTab: true);
                    },
                    icon: const Icon(Icons.map_outlined, size: 18),
                    label: const Text('Map'),
                  )
                : null,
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
                  onPressed: () => setState(() => _selectedIndex = 4),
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

  void _focusNodeOnMap(NodeSummary node, {bool switchTab = false}) {
    final loc = node.lastLocation;
    setState(() {
      _selectedNodeId = node.nodeId;
      if (loc != null) {
        _mapFocusLat = loc.lat;
        _mapFocusLon = loc.lon;
        _mapFocusSeq++;
      }
      if (switchTab && !_isMonitorOnlyMode) {
        _selectedIndex = 1;
      }
    });
  }

  List<NodeSummary> _buildMapNodesList() {
    final list = List<NodeSummary>.from(_nodes);
    final localLoc = _agent.lastLocation;
    if (localLoc != null) {
      final idx = list.indexWhere((n) => n.nodeId == _agent.nodeId);
      if (idx == -1) {
        list.insert(
          0,
          NodeSummary(
            nodeId: _agent.nodeId,
            hostname: _agent.displayHostname,
            deviceClass: EmbeddedDeviceAgent.detectDeviceClass(),
            platform: EmbeddedDeviceAgent.detectPlatform(),
            clientGroup: _config.clientGroup,
            status: 'ONLINE',
            cpuUsagePct: 0,
            ramUsagePct: 0,
            load1: 0,
            lastLocation: localLoc,
          ),
        );
      } else if (list[idx].lastLocation == null) {
        final existing = list[idx];
        list[idx] = NodeSummary(
          nodeId: existing.nodeId,
          hostname: existing.hostname,
          deviceClass: existing.deviceClass,
          platform: existing.platform,
          arch: existing.arch,
          clientGroup: existing.clientGroup,
          status: existing.status,
          lastSeen: existing.lastSeen,
          cpuUsagePct: existing.cpuUsagePct,
          ramUsagePct: existing.ramUsagePct,
          load1: existing.load1,
          batteryPct: existing.batteryPct,
          containersRunning: existing.containersRunning,
          containersTotal: existing.containersTotal,
          lastLocation: localLoc,
        );
      }
    }
    return list;
  }

  Widget _buildMapView() {
    final allNodes = _buildMapNodesList();
    final locatedNodes =
        allNodes.where((n) => n.lastLocation != null).toList();
    final unlocatedCount = allNodes.length - locatedNodes.length;
    final colorScheme = Theme.of(context).colorScheme;

    Widget buildControlsBar() {
      return Padding(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
        child: Wrap(
          spacing: 8,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Chip(
              avatar: const Icon(Icons.location_on, size: 16),
              label: Text(
                '${locatedNodes.length} located'
                '${_geofences.isNotEmpty ? ' · ${_geofences.length} zones' : ''}',
              ),
              visualDensity: VisualDensity.compact,
            ),
            FilledButton.tonalIcon(
              onPressed: _locating
                  ? null
                  : () async {
                      if (!_agent.includeLocation) {
                        await _toggleLocationTracking(true);
                      } else {
                        await _refreshGpsFix(requestPermission: true);
                      }
                      final loc = _agent.lastLocation;
                      if (mounted && loc != null) {
                        setState(() {
                          _selectedNodeId = _agent.nodeId;
                          _mapFocusLat = loc.lat;
                          _mapFocusLon = loc.lon;
                          _mapFocusSeq++;
                        });
                      }
                    },
              icon: const Icon(Icons.my_location, size: 17),
              label: Text(_locating ? 'Locating…' : 'Locate This Device'),
            ),
            if (locatedNodes.isNotEmpty)
              OutlinedButton.icon(
                onPressed: () => setState(() => _mapFitAllSeq++),
                icon: const Icon(Icons.fit_screen, size: 17),
                label: const Text('Fit All'),
              ),
            OutlinedButton.icon(
              onPressed: _loading ? null : _refreshAll,
              icon: const Icon(Icons.refresh, size: 17),
              label: const Text('Refresh'),
            ),
          ],
        ),
      );
    }

    Widget buildMapWidget() {
      return FleetMapView(
        nodes: locatedNodes,
        geofences: _geofences,
        mapStyle: _mapStyle,
        selectedNodeId: _selectedNodeId,
        focusLat: _mapFocusLat,
        focusLon: _mapFocusLon,
        focusSeq: _mapFocusSeq,
        fitAllSeq: _mapFitAllSeq,
        onToggleStyle: () {
          setState(() {
            _mapStyle = _mapStyle == 'fiord' ? 'liberty' : 'fiord';
          });
        },
        onSelectNode: (node) => _focusNodeOnMap(node),
      );
    }

    Widget buildLocationsList() {
      if (locatedNodes.isEmpty) {
        return Center(
          child: Padding(
            padding: const EdgeInsets.all(20),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(Icons.location_off_outlined, size: 42),
                const SizedBox(height: 10),
                const Text(
                  'No device locations reported yet',
                  style: TextStyle(fontWeight: FontWeight.w600, fontSize: 15),
                ),
                const SizedBox(height: 6),
                Text(
                  'Tap "Locate This Device" above (or enable Opt-in device location tracking in This Device) to pin devices on this map.',
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    fontSize: 13,
                    color: colorScheme.onSurfaceVariant,
                  ),
                ),
              ],
            ),
          ),
        );
      }

      return ListView.builder(
        padding: const EdgeInsets.fromLTRB(12, 8, 12, 16),
        itemCount: locatedNodes.length + (unlocatedCount > 0 ? 1 : 0),
        itemBuilder: (context, idx) {
          if (idx == locatedNodes.length) {
            return Padding(
              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 8),
              child: Text(
                '$unlocatedCount other fleet device${unlocatedCount == 1 ? '' : 's'} without GPS coordinates yet.',
                style: TextStyle(
                  fontSize: 12.5,
                  color: colorScheme.onSurfaceVariant,
                ),
              ),
            );
          }
          final n = locatedNodes[idx];
          final loc = n.lastLocation!;
          final selected = _selectedNodeId == n.nodeId;
          final statusColor = n.status == 'ONLINE'
              ? const Color(0xFF10B981)
              : n.status == 'STALE'
                  ? const Color(0xFFF59E0B)
                  : const Color(0xFF94A3B8);
          final subtitleParts = <String>[
            if (loc.zone != null && loc.zone!.isNotEmpty) 'Place: ${loc.zone}',
            '${loc.lat.toStringAsFixed(4)}, ${loc.lon.toStringAsFixed(4)}'
                '${loc.accuracyM != null ? ' (±${loc.accuracyM!.round()}m)' : ''}',
            if (n.batteryPct != null) '${n.batteryPct!.round()}% batt',
          ];

          return Card(
            margin: const EdgeInsets.only(bottom: 8),
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(12),
              side: BorderSide(
                color: selected
                    ? colorScheme.primary
                    : colorScheme.outlineVariant.withValues(alpha: 0.4),
                width: selected ? 1.6 : 1,
              ),
            ),
            child: ListTile(
              leading: Stack(
                clipBehavior: Clip.none,
                children: [
                  CircleAvatar(
                    backgroundColor: statusColor.withValues(alpha: 0.16),
                    child: Icon(
                      n.deviceClass == 'mobile'
                          ? Icons.smartphone
                          : n.deviceClass == 'workstation'
                              ? Icons.laptop_mac
                              : Icons.dns,
                      color: statusColor,
                      size: 20,
                    ),
                  ),
                  Positioned(
                    right: -1,
                    bottom: -1,
                    child: Container(
                      width: 11,
                      height: 11,
                      decoration: BoxDecoration(
                        color: statusColor,
                        shape: BoxShape.circle,
                        border: Border.all(
                          color: colorScheme.surface,
                          width: 2,
                        ),
                      ),
                    ),
                  ),
                ],
              ),
              title: Text(
                n.hostname,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontWeight: FontWeight.w600),
              ),
              subtitle: Text(
                subtitleParts.join(' · '),
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
              ),
              trailing: const Icon(Icons.my_location, size: 18),
              onTap: () => _focusNodeOnMap(n),
            ),
          );
        },
      );
    }

    return Column(
      children: [
        buildControlsBar(),
        Expanded(
          child: LayoutBuilder(
            builder: (context, constraints) {
              if (constraints.maxWidth >= 820) {
                return Padding(
                  padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
                  child: Row(
                    children: [
                      Expanded(flex: 3, child: buildMapWidget()),
                      const SizedBox(width: 12),
                      Expanded(
                        flex: 2,
                        child: Card(
                          margin: EdgeInsets.zero,
                          child: buildLocationsList(),
                        ),
                      ),
                    ],
                  ),
                );
              }
              return Column(
                children: [
                  Expanded(
                    flex: 5,
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 12),
                      child: buildMapWidget(),
                    ),
                  ),
                  const SizedBox(height: 8),
                  Expanded(
                    flex: 4,
                    child: buildLocationsList(),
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
    await _syncNativeBackgroundMonitor();
    if (!enable) return;
    await _refreshGpsFix(requestPermission: true);
    await _syncNativeBackgroundMonitor();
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
        if (!_locationService.isSupported) {
          setState(() {
            _locationStatus =
                'Automatic GPS is supported on iOS, Android, and macOS. You can set a manual pin on the web Geo Map.';
          });
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(
              content: Text(
                'Automatic GPS is supported on iOS, Android, and macOS. Pin this device on the Hub Geo Map instead.',
              ),
            ),
          );
          return;
        }
        final settingsLabel = Platform.isMacOS
            ? 'macOS System Settings → Privacy & Security → Location Services'
            : Platform.isIOS
                ? 'iOS Settings → Privacy & Security → Location Services'
                : 'Android Settings → Apps → OpenMeerkat → Permissions';
        setState(() {
          _locationStatus =
              'Location unavailable — grant Location permission in $settingsLabel.';
        });
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Could not acquire location. Allow Location Services for OpenMeerkat in $settingsLabel.',
            ),
          ),
        );
      }
    } finally {
      await _refreshBackgroundStatus();
      if (mounted) {
        setState(() {
          _locating = false;
        });
      }
    }
  }

  Future<void> _runManualBackgroundCheckin() async {
    if (_checkinBusy) return;
    setState(() => _checkinBusy = true);
    try {
      await _syncNativeBackgroundMonitor();
      final res = await _bgMonitor.sendCheckinNow();
      await _refreshBackgroundStatus();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            res.ok
                ? 'Background check-in sent (${res.message})'
                : 'Background check-in failed: ${res.message}',
          ),
        ),
      );
    } finally {
      if (mounted) setState(() => _checkinBusy = false);
    }
  }

  Widget _buildPermissionRow({
    required IconData icon,
    required String title,
    required String subtitle,
    required bool ready,
    String? actionLabel,
    VoidCallback? onAction,
  }) {
    final colorScheme = Theme.of(context).colorScheme;
    final badgeColor = ready ? const Color(0xFF10B981) : const Color(0xFFF59E0B);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          Icon(
            ready ? Icons.check_circle : icon,
            color: badgeColor,
            size: 22,
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 2),
                Text(
                  subtitle,
                  style: TextStyle(
                    fontSize: 12.5,
                    color: colorScheme.onSurfaceVariant,
                  ),
                ),
              ],
            ),
          ),
          if (!ready && actionLabel != null && onAction != null) ...[
            const SizedBox(width: 8),
            FilledButton.tonal(
              onPressed: onAction,
              child: Text(actionLabel),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildBackgroundReadinessCard() {
    final st = _bgStatus;
    final isIOS = Platform.isIOS;
    final isAndroid = Platform.isAndroid;
    if (!isIOS && !isAndroid) return const SizedBox.shrink();

    final colorScheme = Theme.of(context).colorScheme;
    final ready = st?.backgroundReady ?? false;
    final locPerm = st?.locationPermission ?? 'not_determined';
    final bgRefreshOk = st?.backgroundRefresh == 'available';
    final batteryOk = st?.batteryUnrestricted ?? false;
    final notifOk = st?.notificationsGranted ?? false;

    final statusColor = ready ? const Color(0xFF10B981) : const Color(0xFFF59E0B);
    final statusBadge = ready ? 'Ready for Screen-Off' : 'Recommended Setup';

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.shield_outlined, size: 20),
                const SizedBox(width: 8),
                const Expanded(
                  child: Text(
                    'Keep Monitoring When Screen Turns Off',
                    style: TextStyle(fontWeight: FontWeight.w600, fontSize: 15),
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                  decoration: BoxDecoration(
                    color: statusColor.withValues(alpha: 0.14),
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(color: statusColor.withValues(alpha: 0.4)),
                  ),
                  child: Text(
                    statusBadge,
                    style: TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.w600,
                      color: statusColor,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              st?.engineSummary.isNotEmpty == true
                  ? st!.engineSummary
                  : (isIOS
                      ? 'Uses iOS Background App Refresh and optional CoreLocation Always updates so your iPhone keeps checking in after the screen locks.'
                      : 'Uses Android JobScheduler periodic check-ins with automatic reboot recovery so your phone stays visible on your Hub after the screen turns off.'),
              style: TextStyle(
                fontSize: 12.5,
                color: colorScheme.onSurfaceVariant,
              ),
            ),
            const Divider(height: 20),
            if (isIOS) ...[
              _buildPermissionRow(
                icon: Icons.sync_problem_outlined,
                title: 'Background App Refresh',
                subtitle: bgRefreshOk
                    ? 'Enabled — iOS wakes OpenMeerkat periodically when locked.'
                    : 'Turn on Background App Refresh in iOS Settings so screen-off check-ins can run.',
                ready: bgRefreshOk,
                actionLabel: 'Open Settings',
                onAction: () => _bgMonitor.openAppSettings(),
              ),
              _buildPermissionRow(
                icon: Icons.location_searching,
                title: _agent.includeLocation
                    ? 'Location Access (Always Allow)'
                    : 'Location Access (Optional)',
                subtitle: locPerm == 'always'
                    ? 'Always Allow granted — live Geo Map & battery updates continue when the screen locks.'
                    : (locPerm == 'when_in_use'
                        ? 'Currently "While Using". Upgrade to "Always" so OpenMeerkat keeps updating after your screen turns off.'
                        : 'Allow Location so OpenMeerkat can report opt-in GPS coordinates to your Fleet Geo Map.'),
                ready: _agent.includeLocation ? locPerm == 'always' : locPerm != 'denied',
                actionLabel: locPerm == 'when_in_use'
                    ? 'Set to Always'
                    : (locPerm == 'denied' || locPerm == 'restricted'
                        ? 'Open Settings'
                        : 'Allow'),
                onAction: () async {
                  final next = await _bgMonitor.requestLocationAlways();
                  if (mounted && next != null) {
                    setState(() => _bgStatus = next);
                  } else {
                    await _refreshBackgroundStatus();
                  }
                },
              ),
            ],
            if (isAndroid) ...[
              _buildPermissionRow(
                icon: Icons.battery_alert_outlined,
                title: 'Unrestricted Battery Usage',
                subtitle: batteryOk
                    ? 'Unrestricted — Android will not put OpenMeerkat to sleep in Doze mode.'
                    : 'Optimized by Android. Tap Battery Settings → Battery → Unrestricted for reliable screen-off check-ins.',
                ready: batteryOk,
                actionLabel: 'Battery Settings',
                onAction: () => _bgMonitor.openBatterySettings(),
              ),
              _buildPermissionRow(
                icon: Icons.location_searching,
                title: _agent.includeLocation
                    ? 'Location Permission'
                    : 'Location Permission (Optional)',
                subtitle: locPerm == 'granted'
                    ? 'Granted — opt-in GPS coordinates included in check-ins.'
                    : 'Grant Location permission if you want this phone shown on the Fleet Geo Map.',
                ready: _agent.includeLocation ? locPerm == 'granted' : true,
                actionLabel: 'Allow',
                onAction: () async {
                  final next = await _bgMonitor.requestLocationPermission();
                  if (mounted && next != null) {
                    setState(() => _bgStatus = next);
                  } else {
                    await _refreshBackgroundStatus();
                  }
                },
              ),
            ],
            _buildPermissionRow(
              icon: Icons.notifications_none_outlined,
              title: 'Alert Notifications',
              subtitle: notifOk
                  ? 'Allowed — receive fleet alerts & device status notifications.'
                  : 'Allow notifications so fleet & geofence alerts can reach you.',
              ready: notifOk,
              actionLabel: 'Allow',
              onAction: () async {
                await _bgMonitor.requestNotifications();
                await _refreshBackgroundStatus();
              },
            ),
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                FilledButton.tonalIcon(
                  onPressed: (_checkinBusy || !_monitoringDesired)
                      ? null
                      : _runManualBackgroundCheckin,
                  icon: const Icon(Icons.cloud_upload_outlined, size: 18),
                  label: Text(
                    _checkinBusy ? 'Checking in…' : 'Test Background Check-In',
                  ),
                ),
                OutlinedButton.icon(
                  onPressed: _refreshBackgroundStatus,
                  icon: const Icon(Icons.refresh, size: 18),
                  label: const Text('Recheck'),
                ),
              ],
            ),
            if (st?.lastCheckinAt != null || st?.batteryPct != null) ...[
              const SizedBox(height: 10),
              if (st?.batteryPct != null)
                Text(
                  'Battery: ${st!.batteryPct!.round()}%${st.charging ? ' (Charging)' : ''}',
                  style: TextStyle(fontSize: 12, color: colorScheme.onSurfaceVariant),
                ),
              if (st?.lastCheckinAt != null)
                Text(
                  'Last background check-in: ${st!.lastCheckinAt} · ${st.lastCheckinStatus ?? ''}',
                  style: TextStyle(fontSize: 12, color: colorScheme.onSurfaceVariant),
                ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildMacLocationPermissionsCard() {
    final perm = _macLocationPerm ?? 'not_determined';
    final isAuthorized = perm == 'authorized';
    final isDenied = perm == 'denied' || perm == 'restricted';
    final isServicesOff = perm == 'services_disabled';
    final colorScheme = Theme.of(context).colorScheme;
    final badgeColor =
        isAuthorized ? const Color(0xFF10B981) : const Color(0xFFF59E0B);
    final badgeText = isAuthorized
        ? 'Allowed'
        : isServicesOff
            ? 'Services Off'
            : isDenied
                ? 'Permission Needed'
                : 'Not Requested';

    final subtitle = isAuthorized
        ? 'Granted — macOS CoreLocation can include this Mac on your Fleet Geo Map.'
        : isServicesOff
            ? 'Location Services are turned off system-wide in macOS System Settings → Privacy & Security → Location Services.'
            : isDenied
                ? 'Denied — open macOS System Settings → Privacy & Security → Location Services and enable OpenMeerkat.'
                : 'Click Allow to prompt macOS Location Services and register OpenMeerkat in System Settings → Privacy & Security → Location Services.';

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.location_searching, size: 20),
                const SizedBox(width: 8),
                const Expanded(
                  child: Text(
                    'macOS Location Permissions',
                    style: TextStyle(fontWeight: FontWeight.w600, fontSize: 15),
                  ),
                ),
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                  decoration: BoxDecoration(
                    color: badgeColor.withValues(alpha: 0.14),
                    borderRadius: BorderRadius.circular(12),
                    border:
                        Border.all(color: badgeColor.withValues(alpha: 0.4)),
                  ),
                  child: Text(
                    badgeText,
                    style: TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.w600,
                      color: badgeColor,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              subtitle,
              style: TextStyle(
                fontSize: 12.5,
                color: colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                if (!isAuthorized && !isDenied && !isServicesOff)
                  FilledButton.tonalIcon(
                    onPressed: _locating
                        ? null
                        : () async {
                            final next =
                                await _locationService.requestPermission();
                            if (mounted && next != null) {
                              setState(() => _macLocationPerm = next);
                            } else {
                              await _refreshBackgroundStatus();
                            }
                            if (_agent.includeLocation &&
                                _macLocationPerm == 'authorized') {
                              await _refreshGpsFix(requestPermission: false);
                            }
                          },
                    icon: const Icon(Icons.my_location, size: 18),
                    label: const Text('Allow Location'),
                  ),
                OutlinedButton.icon(
                  onPressed: () async {
                    await _locationService.openLocationSettings();
                  },
                  icon: const Icon(Icons.settings_outlined, size: 18),
                  label: const Text('Open Location Settings'),
                ),
                OutlinedButton.icon(
                  onPressed: _refreshBackgroundStatus,
                  icon: const Icon(Icons.refresh, size: 18),
                  label: const Text('Refresh'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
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
            value: _agent.isRunning || _monitoringDesired,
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
                  child: Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      FilledButton.tonalIcon(
                        onPressed: _locating
                            ? null
                            : () => _refreshGpsFix(requestPermission: true),
                        icon: const Icon(Icons.my_location, size: 18),
                        label: Text(_locating ? 'Locating…' : 'Update GPS Now'),
                      ),
                      if (Platform.isMacOS)
                        OutlinedButton.icon(
                          onPressed: () =>
                              _locationService.openLocationSettings(),
                          icon: const Icon(Icons.settings_outlined, size: 18),
                          label: const Text('Location Settings'),
                        ),
                    ],
                  ),
                ),
            ],
          ),
        ),
        if (Platform.isMacOS) ...[
          const SizedBox(height: 8),
          _buildMacLocationPermissionsCard(),
        ],
        if (_bgMonitor.isSupported) ...[
          const SizedBox(height: 8),
          _buildBackgroundReadinessCard(),
        ],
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
                    const Icon(Icons.shield_outlined, size: 20),
                    const SizedBox(width: 8),
                    const Expanded(
                      child: Text(
                        'Monitor This Device Only (No Password)',
                        style: TextStyle(fontWeight: FontWeight.w600),
                      ),
                    ),
                    if (_isMonitorOnlyMode)
                      const Chip(
                        label: Text('Active'),
                        visualDensity: VisualDensity.compact,
                      ),
                  ],
                ),
                const SizedBox(height: 6),
                Text(
                  _isMonitorOnlyMode
                      ? 'This device is reporting telemetry with a write-only Agent Enrollment Token. Fleet & Alerts tabs are hidden so other devices stay private.'
                      : 'Want to monitor this machine without signing in or exposing your other devices? Paste a write-only Agent Enrollment Token (from Settings → Devices & Tokens) or a meerkat42://enroll link.',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: _monitorOnlyTokenCtrl,
                  enabled: !_config.lockedByMdm && !_agentBusy,
                  obscureText: true,
                  decoration: const InputDecoration(
                    labelText: 'Agent Enrollment Token or meerkat42://enroll URI',
                    hintText: 'mk_agent_… or meerkat42://enroll?hub=…&token=…',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 10),
                FilledButton.tonalIcon(
                  onPressed: _config.lockedByMdm || _agentBusy
                      ? null
                      : _activateMonitorOnlyMode,
                  icon: const Icon(Icons.sensors, size: 18),
                  label: Text(
                    _isMonitorOnlyMode
                        ? 'Update Monitor-Only Token'
                        : 'Start Monitoring This Device Only',
                  ),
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
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        _createAccountMode
                            ? 'Create Free OpenMeerkat Account'
                            : 'Full Fleet Sign-In (SSO / Passwordless / Password)',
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
                          : 'Sign in with Google, Apple, Passkey, 6-digit Email Code, or password to view and manage your entire fleet.',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                const SizedBox(height: 12),
                if (_browserAuthEnabled) ...[
                  if (_browserAuthWaiting)
                    Container(
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(10),
                        border: Border.all(
                          color: Theme.of(context).colorScheme.primary.withValues(alpha: 0.45),
                        ),
                      ),
                      child: Row(
                        children: [
                          const SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          ),
                          const SizedBox(width: 12),
                          const Expanded(
                            child: Text(
                              'Finish signing in via your browser — this app will connect automatically.',
                              style: TextStyle(fontSize: 13),
                            ),
                          ),
                          TextButton(
                            onPressed: () => _cancelBrowserAuth(),
                            child: const Text('Cancel'),
                          ),
                        ],
                      ),
                    )
                  else
                    SizedBox(
                      width: double.infinity,
                      child: FilledButton.icon(
                        onPressed: _signingIn ? null : _startFirstPartyBrowserSignIn,
                        icon: const Icon(Icons.verified_user_outlined, size: 18),
                        label: const Text(
                          'Sign in with Google, Passkey or Magic Link',
                        ),
                      ),
                    ),
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      const Expanded(child: Divider()),
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 10),
                        child: Text(
                          'or in-app 6-digit email code / password',
                          style: Theme.of(context).textTheme.bodySmall,
                        ),
                      ),
                      const Expanded(child: Divider()),
                    ],
                  ),
                  const SizedBox(height: 12),
                ],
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
                if (_otpSent && !_createAccountMode) ...[
                  const SizedBox(height: 10),
                  TextField(
                    controller: _otpCodeCtrl,
                    enabled: !_signingIn,
                    keyboardType: TextInputType.number,
                    maxLength: 6,
                    decoration: const InputDecoration(
                      labelText: '6-Digit Email Sign-In Code',
                      hintText: '123456',
                      border: OutlineInputBorder(),
                    ),
                  ),
                ] else ...[
                  const SizedBox(height: 10),
                  TextField(
                    controller: _passwordCtrl,
                    enabled: !_signingIn,
                    obscureText: true,
                    decoration: InputDecoration(
                      labelText: _createAccountMode
                          ? 'Password (min 8 characters)'
                          : 'Password (leave blank for 6-digit email code)',
                      border: const OutlineInputBorder(),
                    ),
                  ),
                ],
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    if (_otpSent && !_createAccountMode) ...[
                      FilledButton(
                        onPressed: _signingIn ? null : _verifyEmailOtp,
                        child: Text(_signingIn ? 'Verifying…' : 'Verify 6-Digit Code'),
                      ),
                      OutlinedButton(
                        onPressed: _signingIn
                            ? null
                            : () => setState(() {
                                  _otpSent = false;
                                  _otpCodeCtrl.clear();
                                }),
                        child: const Text('Use Password Instead'),
                      ),
                    ] else ...[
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
                      if (!_createAccountMode)
                        FilledButton.tonalIcon(
                          onPressed: _signingIn ? null : _sendEmailOtp,
                          icon: const Icon(Icons.mark_email_read_outlined, size: 18),
                          label: const Text('Email 6-Digit Code'),
                        ),
                    ],
                    if (_config.operatorToken.isNotEmpty) ...[
                      OutlinedButton(
                        onPressed: _signOutAccount,
                        child: const Text('Sign Out'),
                      ),
                      OutlinedButton(
                        onPressed: _promptDeleteAccount,
                        child: const Text('Delete Account'),
                      ),
                    ],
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
                          _tierRank(_activeTier) >= 4
                              ? 'Plans & Subscription ($storeLabel)'
                              : 'Plans & Upgrades ($storeLabel)',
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
                    final isCurrent = _activeTier.trim().toLowerCase() ==
                        plan.tier.trim().toLowerCase();
                    final isIncluded = !isCurrent &&
                        _tierRank(plan.tier) < _tierRank(_activeTier);
                    return ListTile(
                      contentPadding: EdgeInsets.zero,
                      title: Text('${plan.title} · $priceLabel'),
                      subtitle: Text(plan.summary),
                      trailing: isCurrent
                          ? const Chip(
                              label: Text('Current'),
                              visualDensity: VisualDensity.compact,
                            )
                          : isIncluded
                              ? const Chip(
                                  label: Text('Included'),
                                  visualDensity: VisualDensity.compact,
                                )
                              : FilledButton.tonal(
                                  onPressed: _storeBusy
                                      ? null
                                      : () => _buyStorePlan(plan),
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

  int _tierRank(String tier) {
    switch (tier.trim().toLowerCase()) {
      case 'home':
        return 1;
      case 'power':
      case 'pro':
        return 2;
      case 'team':
      case 'msp':
        return 3;
      case 'enterprise':
        return 4;
      case 'dedicated':
        return 5;
      default:
        return 0;
    }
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
