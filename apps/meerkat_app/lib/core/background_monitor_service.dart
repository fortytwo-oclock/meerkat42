import 'dart:io';

import 'package:flutter/services.dart';

class BackgroundMonitorStatus {
  const BackgroundMonitorStatus({
    required this.platform,
    required this.monitoringEnabled,
    required this.includeLocation,
    required this.locationPermission,
    required this.backgroundRefresh,
    required this.batteryUnrestricted,
    required this.notificationsGranted,
    required this.charging,
    required this.engineSummary,
    this.batteryPct,
    this.lastCheckinAt,
    this.lastCheckinStatus,
  });

  final String platform;
  final bool monitoringEnabled;
  final bool includeLocation;

  /// iOS: 'always' | 'when_in_use' | 'denied' | 'restricted' | 'not_determined'
  /// Android: 'granted' | 'denied'
  final String locationPermission;

  /// iOS: 'available' | 'denied' | 'restricted'
  /// Android: 'available' | 'optimized'
  final String backgroundRefresh;

  final bool batteryUnrestricted;
  final bool notificationsGranted;
  final double? batteryPct;
  final bool charging;
  final String? lastCheckinAt;
  final String? lastCheckinStatus;
  final String engineSummary;

  bool get isIOS => platform == 'ios';
  bool get isAndroid => platform == 'android';

  bool get locationOptimal =>
      isIOS ? locationPermission == 'always' : locationPermission == 'granted';

  bool get locationGrantedAny =>
      locationPermission == 'always' ||
      locationPermission == 'when_in_use' ||
      locationPermission == 'granted';

  bool get backgroundReady {
    if (isIOS) {
      if (includeLocation) {
        return backgroundRefresh == 'available' && locationPermission == 'always';
      }
      return backgroundRefresh == 'available';
    }
    if (isAndroid) {
      if (includeLocation) {
        return batteryUnrestricted && locationGrantedAny;
      }
      return batteryUnrestricted;
    }
    return true;
  }

  factory BackgroundMonitorStatus.fromMap(Map<String, dynamic> map) {
    return BackgroundMonitorStatus(
      platform: (map['platform'] as String?) ??
          (Platform.isIOS ? 'ios' : (Platform.isAndroid ? 'android' : 'other')),
      monitoringEnabled: map['monitoring_enabled'] == true,
      includeLocation: map['include_location'] == true,
      locationPermission: (map['location_permission'] as String?) ?? 'not_determined',
      backgroundRefresh: (map['background_refresh'] as String?) ?? 'available',
      batteryUnrestricted: map['battery_unrestricted'] == true,
      notificationsGranted: map['notifications_granted'] == true,
      batteryPct: (map['battery_pct'] as num?)?.toDouble(),
      charging: map['charging'] == true,
      lastCheckinAt: map['last_checkin_at'] as String?,
      lastCheckinStatus: map['last_checkin_status'] as String?,
      engineSummary: (map['engine_summary'] as String?) ?? '',
    );
  }
}

/// Bridges Flutter to native iOS (BGAppRefresh + CoreLocation Always) and
/// Android (JobScheduler + BootReceiver + Battery/Notification settings)
/// screen-off monitoring engines without third-party plugins.
class BackgroundMonitorService {
  static const MethodChannel _channel =
      MethodChannel('com.fortytwooclock.meerkat/background_monitor');

  bool get isSupported => Platform.isIOS || Platform.isAndroid;

  Future<BackgroundMonitorStatus?> getStatus() async {
    if (!isSupported) return null;
    try {
      final raw = await _channel.invokeMapMethod<String, dynamic>('getStatus');
      if (raw == null) return null;
      return BackgroundMonitorStatus.fromMap(raw);
    } on MissingPluginException {
      return null;
    } catch (_) {
      return null;
    }
  }

  Future<BackgroundMonitorStatus?> configure({
    required bool enabled,
    required bool includeLocation,
    required String hubBaseUrl,
    required String authToken,
    required String nodeId,
    required String clientGroup,
    required String hostname,
  }) async {
    if (!isSupported) return null;
    try {
      final raw = await _channel.invokeMapMethod<String, dynamic>('configure', {
        'enabled': enabled,
        'include_location': includeLocation,
        'hub_base_url': hubBaseUrl,
        'auth_token': authToken,
        'node_id': nodeId,
        'client_group': clientGroup,
        'hostname': hostname,
      });
      if (raw == null) return null;
      return BackgroundMonitorStatus.fromMap(raw);
    } on MissingPluginException {
      return null;
    } catch (_) {
      return null;
    }
  }

  Future<BackgroundMonitorStatus?> requestLocationPermission() async {
    if (!isSupported) return null;
    try {
      final raw = await _channel
          .invokeMapMethod<String, dynamic>('requestLocationPermission');
      if (raw == null) return null;
      return BackgroundMonitorStatus.fromMap(raw);
    } on MissingPluginException {
      return null;
    } catch (_) {
      return null;
    }
  }

  Future<BackgroundMonitorStatus?> requestLocationAlways() async {
    if (!isSupported) return null;
    try {
      final raw = await _channel
          .invokeMapMethod<String, dynamic>('requestLocationAlways');
      if (raw == null) return null;
      return BackgroundMonitorStatus.fromMap(raw);
    } on MissingPluginException {
      return null;
    } catch (_) {
      return null;
    }
  }

  Future<bool> requestNotifications() async {
    if (!isSupported) return false;
    try {
      return (await _channel.invokeMethod<bool>('requestNotifications')) ?? false;
    } on MissingPluginException {
      return false;
    } catch (_) {
      return false;
    }
  }

  Future<void> openBatterySettings() async {
    if (!isSupported) return;
    try {
      await _channel.invokeMethod<bool>('openBatterySettings');
    } catch (_) {}
  }

  Future<void> openAppSettings() async {
    if (!isSupported) return;
    try {
      await _channel.invokeMethod<bool>('openAppSettings');
    } catch (_) {}
  }

  Future<({bool ok, String message})> sendCheckinNow() async {
    if (!isSupported) {
      return (ok: false, message: 'Not supported on this platform');
    }
    try {
      final raw =
          await _channel.invokeMapMethod<String, dynamic>('sendCheckinNow');
      return (
        ok: raw?['ok'] == true,
        message: (raw?['message'] as String?) ?? 'Done',
      );
    } on MissingPluginException {
      return (ok: false, message: 'Native channel unavailable');
    } catch (e) {
      return (ok: false, message: e.toString());
    }
  }

  Future<bool> saveConfigJson(String json) async {
    if (!isSupported) return false;
    try {
      return (await _channel.invokeMethod<bool>('saveConfig', {'json': json})) ??
          false;
    } catch (_) {
      return false;
    }
  }

  Future<String?> loadConfigJson() async {
    if (!isSupported) return null;
    try {
      return await _channel.invokeMethod<String>('loadConfig');
    } catch (_) {
      return null;
    }
  }
}
