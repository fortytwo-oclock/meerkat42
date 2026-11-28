import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'models.dart';

/// Store-safe embedded device telemetry & check-in agent for Windows, macOS,
/// iOS, Android, and Linux.
///
/// Connects outward to `/api/v1/agent/stream`, honors `set_stream_rate` live-tail
/// commands, and stays within App Store / Microsoft Store sandbox permissions.
class EmbeddedDeviceAgent {
  EmbeddedDeviceAgent({
    required this.nodeId,
    this.defaultInterval = const Duration(seconds: 15),
    this.locationProvider,
    this.batteryProvider,
  });

  final String nodeId;
  final Duration defaultInterval;
  final Future<DeviceLocation?> Function()? locationProvider;
  final Future<({double pct, bool charging})?> Function()? batteryProvider;

  WebSocket? _socket;
  Timer? _pushTimer;
  Timer? _revertTimer;
  bool _running = false;
  bool includeLocation = false;
  DeviceLocation? lastLocation;
  ({double pct, bool charging})? lastBattery;
  DateTime? lastSentAt;
  String? _lastServerError;
  String statusMessage = 'Stopped';

  bool get isRunning => _running;

  static String detectPlatform() {
    if (Platform.isIOS) return 'ios';
    if (Platform.isAndroid) return 'android';
    if (Platform.isMacOS) return 'macos';
    if (Platform.isWindows) return 'windows';
    return 'linux';
  }

  static String detectDeviceClass() {
    if (Platform.isIOS || Platform.isAndroid) return 'mobile';
    if (Platform.isMacOS || Platform.isWindows) return 'workstation';
    return 'server';
  }

  static Map<String, dynamic> collectHardwareSummary() {
    return {
      'os': Platform.operatingSystem,
      'os_version': Platform.operatingSystemVersion,
      'cpu_cores': Platform.numberOfProcessors,
      'runtime': 'flutter-store-agent',
    };
  }

  String get displayHostname {
    final host = Platform.localHostname.trim();
    if (host.isEmpty || host.toLowerCase() == 'localhost') {
      return nodeId;
    }
    return host;
  }

  Map<String, dynamic> buildHandshake(HubConnectionConfig config) {
    return {
      'node_id': nodeId,
      'auth_token': config.enrollmentToken.isNotEmpty
          ? config.enrollmentToken
          : config.operatorToken,
      'agent_version': '2.0.0-flutter-store',
      'hostname': displayHostname,
      'platform': detectPlatform(),
      'device_class': detectDeviceClass(),
      'arch': _guessArch(),
      'client_group': config.clientGroup,
      'hardware': collectHardwareSummary(),
    };
  }

  Map<String, dynamic> buildTelemetryFrame() {
    final rssMb = (ProcessInfo.currentRss / (1024 * 1024)).round();
    return {
      'node_id': nodeId,
      'hostname': displayHostname,
      'os': '${Platform.operatingSystem} ${Platform.operatingSystemVersion}',
      'platform': detectPlatform(),
      'device_class': detectDeviceClass(),
      'arch': _guessArch(),
      'kernel': Platform.operatingSystemVersion,
      'uptime_sec': 0,
      'timestamp': DateTime.now().toUtc().toIso8601String(),
      'host_metrics': {
        'load_1': 0.0,
        'load_5': 0.0,
        'load_15': 0.0,
        'cpu_usage_pct': 0.0,
        'total_ram_mb': 0,
        'avail_ram_mb': 0,
        'used_ram_mb': rssMb,
        'ram_usage_pct': 0.0,
      },
      'hardware': collectHardwareSummary(),
      if (includeLocation && lastLocation != null)
        'location': lastLocation!.toJson(),
      if (lastBattery != null)
        'battery': {
          'pct': lastBattery!.pct,
          'charging': lastBattery!.charging,
        },
      'metrics': {
        'cpu.cores': Platform.numberOfProcessors.toDouble(),
        'agent.rss_mb': rssMb.toDouble(),
        if (lastBattery != null) 'battery.pct': lastBattery!.pct,
      },
      'agent_version': '2.0.0-flutter-store',
    };
  }

  Future<void> start(
    HubConnectionConfig config, {
    void Function()? onStatusChanged,
  }) async {
    await stop();
    _lastServerError = null;
    final token = config.enrollmentToken.isNotEmpty
        ? config.enrollmentToken
        : config.operatorToken;
    if (token.isEmpty) {
      statusMessage = 'Sign in on Connect tab or add an Agent Enrollment Token first';
      onStatusChanged?.call();
      throw StateError(statusMessage);
    }

    statusMessage = 'Connecting to ${config.restBaseUrl}…';
    onStatusChanged?.call();

    final ws = await WebSocket.connect(
      config.agentStreamUrl,
      headers: {
        'X-Node-ID': nodeId,
        'X-Auth-Token': token,
      },
    ).timeout(const Duration(seconds: 12));
    ws.pingInterval = const Duration(seconds: 20);

    _socket = ws;
    _running = true;
    statusMessage = 'Connected (${detectPlatform()} / ${detectDeviceClass()})';
    onStatusChanged?.call();

    ws.add(jsonEncode(buildHandshake(config)));
    unawaited(_sendTelemetry(onStatusChanged));
    _schedulePush(defaultInterval, onStatusChanged);

    ws.listen(
      (event) {
        if (event is String) {
          _handleDownstream(event, onStatusChanged);
        }
      },
      onDone: () {
        _running = false;
        _pushTimer?.cancel();
        _revertTimer?.cancel();
        final code = ws.closeCode;
        if (_lastServerError != null) {
          statusMessage = 'Rejected: $_lastServerError';
        } else if (code != null && code != 1000) {
          statusMessage = 'Disconnected (code $code)';
        } else {
          statusMessage = 'Disconnected';
        }
        onStatusChanged?.call();
      },
      onError: (Object err) {
        _running = false;
        _pushTimer?.cancel();
        _revertTimer?.cancel();
        statusMessage = 'Error: $err';
        onStatusChanged?.call();
      },
      cancelOnError: true,
    );
  }

  void _schedulePush(Duration interval, void Function()? onStatusChanged) {
    _pushTimer?.cancel();
    _pushTimer = Timer.periodic(interval, (_) {
      unawaited(_sendTelemetry(onStatusChanged));
    });
  }

  Future<void> sendNow({void Function()? onStatusChanged}) async {
    await _sendTelemetry(onStatusChanged);
  }

  Future<void> _sendTelemetry(void Function()? onStatusChanged) async {
    final ws = _socket;
    if (ws == null || !_running) return;
    if (batteryProvider != null) {
      try {
        final batt = await batteryProvider!();
        if (batt != null) {
          lastBattery = batt;
        }
      } catch (_) {}
    }
    if (includeLocation && locationProvider != null) {
      try {
        final fresh = await locationProvider!();
        if (fresh != null) {
          lastLocation = fresh;
        }
      } catch (_) {
        // Keep last known fix if GPS temporarily unavailable.
      }
    }
    if (!_running || _socket != ws) return;
    ws.add(jsonEncode(buildTelemetryFrame()));
    lastSentAt = DateTime.now();
    onStatusChanged?.call();
  }

  void _handleDownstream(String raw, void Function()? onStatusChanged) {
    try {
      final msg = decodeJsonObject(raw);
      if (msg['error'] != null) {
        final errCode = msg['error'].toString();
        final errMsg = msg['message']?.toString() ?? errCode;
        _lastServerError = '$errMsg ($errCode)';
        statusMessage = 'Rejected: $_lastServerError';
        onStatusChanged?.call();
        return;
      }
      final action = msg['action'] as String?;
      final cmdId = msg['command_id'] as String? ?? '';
      if (action == 'ping') {
        _socket?.add(jsonEncode({
          'type': 'command_result',
          'command_id': cmdId,
          'action': action,
          'ok': true,
          'result': {'pong': 'ok'},
        }));
      } else if (action == 'set_stream_rate') {
        final payload = msg['payload'] as Map<String, dynamic>? ?? const {};
        final sec = (payload['interval_sec'] as num?)?.toInt() ?? 10;
        final ttl = (payload['ttl_sec'] as num?)?.toInt() ?? 60;
        if (sec >= 1 && sec <= 300) {
          _schedulePush(Duration(seconds: sec), onStatusChanged);
          _revertTimer?.cancel();
          _revertTimer = Timer(Duration(seconds: ttl.clamp(10, 600)), () {
            _schedulePush(defaultInterval, onStatusChanged);
          });
          _socket?.add(jsonEncode({
            'type': 'command_result',
            'command_id': cmdId,
            'action': action,
            'ok': true,
            'result': {'interval_sec': sec, 'ttl_sec': ttl},
          }));
        }
      }
    } catch (_) {
      // Ignore malformed downstream frames.
    }
  }

  Future<void> stop() async {
    _running = false;
    _pushTimer?.cancel();
    _pushTimer = null;
    _revertTimer?.cancel();
    _revertTimer = null;
    final ws = _socket;
    _socket = null;
    if (ws != null) {
      await ws.close();
    }
    statusMessage = 'Stopped';
  }

  static String _guessArch() {
    final v = Platform.version.toLowerCase();
    if (v.contains('arm64')) return 'arm64';
    if (v.contains('x64') || v.contains('amd64')) return 'amd64';
    if (v.contains('arm')) return 'arm';
    return 'unknown';
  }
}
