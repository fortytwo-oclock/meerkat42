import 'dart:io';

import 'package:flutter/services.dart';

import 'models.dart';

/// Fetches native device GPS / network coordinates via platform MethodChannel
/// without adding third-party Gradle/CocoaPods location plugins.
class DeviceLocationService {
  static const MethodChannel _channel =
      MethodChannel('com.fortytwooclock.meerkat/location');

  bool get isSupported =>
      Platform.isAndroid || Platform.isIOS || Platform.isMacOS;

  Future<String?> getPermissionStatus() async {
    if (!Platform.isMacOS) return null;
    try {
      return await _channel.invokeMethod<String>('getPermissionStatus');
    } catch (_) {
      return null;
    }
  }

  Future<String?> requestPermission() async {
    if (!Platform.isMacOS) return null;
    try {
      return await _channel.invokeMethod<String>('requestPermission');
    } catch (_) {
      return null;
    }
  }

  Future<bool> openLocationSettings() async {
    if (!Platform.isMacOS) return false;
    try {
      return (await _channel.invokeMethod<bool>('openLocationSettings')) ?? false;
    } catch (_) {
      return false;
    }
  }

  Future<DeviceLocation?> fetchLocation({bool requestPermission = false}) async {
    if (!isSupported) return null;
    try {
      final raw = await _channel.invokeMapMethod<String, dynamic>(
        'requestAndGetLocation',
        {'request_permission': requestPermission},
      );
      if (raw == null || raw['lat'] == null || raw['lon'] == null) {
        return null;
      }
      return DeviceLocation(
        lat: (raw['lat'] as num).toDouble(),
        lon: (raw['lon'] as num).toDouble(),
        accuracyM: (raw['accuracy_m'] as num?)?.toDouble(),
        source: (raw['source'] as String?) ?? 'mobile-gps',
        updatedAt: DateTime.now().toUtc().toIso8601String(),
      );
    } on MissingPluginException {
      return null;
    } catch (_) {
      return null;
    }
  }
}
