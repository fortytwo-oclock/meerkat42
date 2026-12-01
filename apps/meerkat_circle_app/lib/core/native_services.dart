import 'dart:async';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:in_app_purchase/in_app_purchase.dart';

import 'circle_models.dart';

enum BrowserAuthOutcome { callbackReceived, openedInBrowser, cancelled }

class NativeAuthBrowser {
  static const MethodChannel _channel =
      MethodChannel('com.openmeerkat.circle/auth_browser');

  static String _validateBrowserUrl(String raw) {
    final trimmed = raw.trim();
    final uri = Uri.tryParse(trimmed);
    if (uri == null || uri.host.isEmpty) {
      throw ArgumentError('Invalid URL');
    }
    final scheme = uri.scheme.toLowerCase();
    final isLocal =
        scheme == 'http' && (uri.host == 'localhost' || uri.host == '127.0.0.1');
    if (scheme != 'https' && !isLocal) {
      throw ArgumentError('Browser URL must use HTTPS');
    }
    if (trimmed.contains('\n') || trimmed.contains('\r')) {
      throw ArgumentError('Invalid control character in URL');
    }
    return uri.toString();
  }

  static Future<BrowserAuthOutcome> openUrl({
    required String url,
    String callbackScheme = 'meerkatcircle',
  }) async {
    final safeUrl = _validateBrowserUrl(url);
    if (Platform.isIOS) {
      final res = await _channel.invokeMapMethod<String, dynamic>(
        'openAuthSession',
        {'url': safeUrl, 'callback_scheme': callbackScheme},
      );
      if (res != null && res['cancelled'] == true) {
        return BrowserAuthOutcome.cancelled;
      }
      if (res != null && res['completed'] == true) {
        return BrowserAuthOutcome.callbackReceived;
      }
      return BrowserAuthOutcome.openedInBrowser;
    }
    if (Platform.isAndroid) {
      await _channel.invokeMethod('openAuthSession', {
        'url': safeUrl,
        'callback_scheme': callbackScheme,
      });
      return BrowserAuthOutcome.openedInBrowser;
    }
    if (Platform.isMacOS) {
      await Process.start('open', [safeUrl]);
      return BrowserAuthOutcome.openedInBrowser;
    }
    if (Platform.isWindows) {
      await Process.start(
        'rundll32',
        ['url.dll,FileProtocolHandler', safeUrl],
        runInShell: false,
      );
      return BrowserAuthOutcome.openedInBrowser;
    }
    if (Platform.isLinux) {
      await Process.start('xdg-open', [safeUrl]);
      return BrowserAuthOutcome.openedInBrowser;
    }
    throw UnsupportedError('Browser sign-in is unsupported on this platform');
  }
}

class NativeLocationStatus {
  const NativeLocationStatus({
    required this.monitoringEnabled,
    required this.locationPermission,
    required this.backgroundRefresh,
    required this.batteryUnrestricted,
    this.batteryPct,
    this.charging = false,
    this.lastCheckinAt,
    this.lastCheckinStatus,
  });

  final bool monitoringEnabled;
  final String locationPermission;
  final String backgroundRefresh;
  final bool batteryUnrestricted;
  final double? batteryPct;
  final bool charging;
  final String? lastCheckinAt;
  final String? lastCheckinStatus;

  factory NativeLocationStatus.fromMap(Map<String, dynamic> map) {
    return NativeLocationStatus(
      monitoringEnabled: map['monitoring_enabled'] == true,
      locationPermission:
          (map['location_permission'] as String?) ?? 'not_determined',
      backgroundRefresh: (map['background_refresh'] as String?) ?? 'available',
      batteryUnrestricted: map['battery_unrestricted'] == true,
      batteryPct: (map['battery_pct'] as num?)?.toDouble(),
      charging: map['charging'] == true,
      lastCheckinAt: map['last_checkin_at'] as String?,
      lastCheckinStatus: map['last_checkin_status'] as String?,
    );
  }
}

/// Bridges Flutter to native iOS (BGAppRefresh + CoreLocation Always) and
/// Android (JobScheduler + BootReceiver) background `/api/v1/agent/checkin`.
class NativeBackgroundLocationService {
  static const MethodChannel _bgChannel =
      MethodChannel('com.openmeerkat.circle/background_monitor');
  static const MethodChannel _locChannel =
      MethodChannel('com.openmeerkat.circle/location');

  bool get isMobile => Platform.isIOS || Platform.isAndroid;
  bool get supportsLocation =>
      Platform.isIOS || Platform.isAndroid || Platform.isMacOS;

  Future<NativeLocationStatus?> getStatus() async {
    if (Platform.isMacOS) {
      try {
        final perm =
            await _locChannel.invokeMethod<String>('getPermissionStatus');
        final mapped = perm == 'authorized' ? 'granted' : (perm ?? 'not_determined');
        return NativeLocationStatus(
          monitoringEnabled: mapped == 'granted',
          locationPermission: mapped,
          backgroundRefresh: 'available',
          batteryUnrestricted: true,
        );
      } catch (_) {
        return null;
      }
    }
    if (!isMobile) return null;
    try {
      final raw = await _bgChannel.invokeMapMethod<String, dynamic>('getStatus');
      return raw != null ? NativeLocationStatus.fromMap(raw) : null;
    } catch (_) {
      return null;
    }
  }

  Future<NativeLocationStatus?> configureCheckin({
    required bool enabled,
    required String hubBaseUrl,
    required String checkinToken,
    required String nodeId,
    required String clientGroup,
    required String displayName,
  }) async {
    if (!isMobile) return null;
    try {
      final raw = await _bgChannel.invokeMapMethod<String, dynamic>('configure', {
        'enabled': enabled,
        'include_location': true,
        'hub_base_url': hubBaseUrl,
        'auth_token': checkinToken,
        'node_id': nodeId,
        'client_group': clientGroup,
        'hostname': displayName,
      });
      return raw != null ? NativeLocationStatus.fromMap(raw) : null;
    } catch (_) {
      return null;
    }
  }

  Future<void> requestLocationAlways() async {
    if (Platform.isMacOS) {
      try {
        final res =
            await _locChannel.invokeMethod<String>('requestPermission');
        if (res == 'denied' ||
            res == 'restricted' ||
            res == 'services_disabled') {
          await _locChannel.invokeMethod('openLocationSettings');
        }
      } catch (_) {}
      return;
    }
    if (!isMobile) return;
    try {
      await _bgChannel.invokeMethod('requestLocationAlways');
    } catch (_) {}
  }

  Future<void> openBatterySettings() async {
    if (Platform.isMacOS) {
      try {
        await _locChannel.invokeMethod('openLocationSettings');
      } catch (_) {}
      return;
    }
    if (!isMobile) return;
    try {
      await _bgChannel.invokeMethod('openBatterySettings');
    } catch (_) {}
  }

  Future<({bool ok, String message})> sendBackgroundCheckinNow() async {
    if (!isMobile) {
      return (ok: false, message: 'Background check-in requires iOS or Android.');
    }
    try {
      final raw =
          await _bgChannel.invokeMapMethod<String, dynamic>('sendCheckinNow');
      return (
        ok: raw?['ok'] == true,
        message: (raw?['message'] as String?) ?? 'Checked in',
      );
    } catch (e) {
      return (ok: false, message: e.toString());
    }
  }

  Future<({double lat, double lon, double? accuracyM})?> fetchCurrentGps({
    bool requestPermission = true,
  }) async {
    if (!supportsLocation) return null;
    try {
      final raw = await _locChannel.invokeMapMethod<String, dynamic>(
        'requestAndGetLocation',
        {'request_permission': requestPermission},
      );
      if (raw == null || raw['lat'] == null || raw['lon'] == null) return null;
      return (
        lat: (raw['lat'] as num).toDouble(),
        lon: (raw['lon'] as num).toDouble(),
        accuracyM: (raw['accuracy_m'] as num?)?.toDouble(),
      );
    } catch (_) {
      return null;
    }
  }

  Future<void> saveConfigJson(String json) async {
    if (!isMobile) return;
    try {
      await _bgChannel.invokeMethod('saveConfig', {'json': json});
    } catch (_) {}
  }

  Future<String?> loadConfigJson() async {
    if (!isMobile) return null;
    try {
      return await _bgChannel.invokeMethod<String>('loadConfig');
    } catch (_) {
      return null;
    }
  }
}

/// Native Apple StoreKit 2 & Google Play Billing wrapper for Family Circle & Extended Circle SKUs.
class CircleStoreBilling {
  CircleStoreBilling({required this.onPurchaseUpdated});

  final void Function(List<PurchaseDetails> purchases) onPurchaseUpdated;
  final InAppPurchase _iap = InAppPurchase.instance;
  StreamSubscription<List<PurchaseDetails>>? _sub;

  bool get isSupported => Platform.isIOS || Platform.isAndroid || Platform.isMacOS;

  Future<bool> initialize() async {
    if (!isSupported) return false;
    final available = await _iap.isAvailable();
    if (!available) return false;
    _sub?.cancel();
    _sub = _iap.purchaseStream.listen(onPurchaseUpdated);
    return true;
  }

  Future<Map<String, ProductDetails>> queryCircleProducts() async {
    if (!isSupported) return {};
    final ids = <String>{
      for (final p in kCirclePlans) ...[p.monthlySku, p.yearlySku],
    };
    final resp = await _iap.queryProductDetails(ids);
    return {for (final d in resp.productDetails) d.id: d};
  }

  Future<bool> buySubscription(ProductDetails product) {
    return _iap.buyNonConsumable(
      purchaseParam: PurchaseParam(productDetails: product),
    );
  }

  Future<void> completePurchase(PurchaseDetails purchase) async {
    if (purchase.pendingCompletePurchase) {
      await _iap.completePurchase(purchase);
    }
  }

  void dispose() {
    _sub?.cancel();
  }
}
