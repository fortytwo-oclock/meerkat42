import 'dart:convert';
import 'dart:io';

import 'circle_models.dart';

class CircleApiException implements Exception {
  CircleApiException(this.statusCode, this.message);

  final int statusCode;
  final String message;

  @override
  String toString() => 'Circle API error ($statusCode): $message';
}

/// Zero-dependency HTTP client for the OpenMeerkat Hub 1-Payer Circles API,
/// first-party mobile browser auth handoff, Email OTP, and `/api/v1/agent/checkin`.
class CircleHubClient {
  CircleHubClient({required this.config});

  final CircleConnectionConfig config;

  Future<Map<String, dynamic>> _request(
    String method,
    String path, {
    Map<String, dynamic>? body,
    String? bearerOverride,
    bool authenticated = true,
  }) async {
    final uri = Uri.parse('${config.restBaseUrl}$path');
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 10);
    try {
      final req = await client.openUrl(method, uri);
      req.headers.set(HttpHeaders.acceptHeader, 'application/json');
      req.headers.set(HttpHeaders.contentTypeHeader, 'application/json');
      final tok = bearerOverride ?? (authenticated ? config.hubToken : '');
      if (tok.isNotEmpty) {
        req.headers.set(HttpHeaders.authorizationHeader, 'Bearer $tok');
      }
      if (body != null) {
        req.write(jsonEncode(body));
      }
      final resp = await req.close().timeout(const Duration(seconds: 12));
      final raw = await resp.transform(utf8.decoder).join();
      if (resp.statusCode < 200 || resp.statusCode >= 300) {
        var detail = resp.reasonPhrase;
        try {
          final parsed = decodeJsonObject(raw);
          if (parsed['detail'] != null) detail = parsed['detail'].toString();
        } catch (_) {}
        throw CircleApiException(resp.statusCode, detail);
      }
      return decodeJsonObject(raw);
    } finally {
      client.close(force: true);
    }
  }

  // -- First-Party Mobile Browser Auth Handoff (/api/v1/auth/mobile/{start,poll}) --

  Future<
      ({
        bool googleEnabled,
        bool appleEnabled,
        bool magicLinkEnabled,
        bool passkeysEnabled,
        bool mobileBrowserAuthEnabled,
      })> getAuthProviders() async {
    final json = await _request('GET', '/api/v1/auth/providers', authenticated: false);
    return (
      googleEnabled: json['google_enabled'] == true,
      appleEnabled: json['apple_enabled'] == true,
      magicLinkEnabled: json['magic_link_enabled'] != false,
      passkeysEnabled: json['passkeys_enabled'] != false,
      mobileBrowserAuthEnabled: json['mobile_browser_auth_enabled'] != false,
    );
  }

  Future<void> startEmailOtp({required String email}) async {
    await _request(
      'POST',
      '/api/v1/auth/magic/start',
      authenticated: false,
      body: {'email': email.trim()},
    );
  }

  Future<({String token, String email, String displayName})> verifyEmailOtp({
    required String email,
    required String code,
  }) async {
    final json = await _request(
      'POST',
      '/api/v1/auth/magic/verify',
      authenticated: false,
      body: {'email': email.trim(), 'code': code.trim()},
    );
    return (
      token: (json['token'] as String?) ?? '',
      email: (json['email'] as String?) ?? email.trim(),
      displayName: (json['display_name'] as String?) ?? '',
    );
  }

  Future<({String state, String pollToken, String authUrl, String callbackScheme})>
      startMobileBrowserAuth({String? deviceName, String? platform}) async {
    final json = await _request(
      'POST',
      '/api/v1/auth/mobile/start',
      authenticated: false,
      body: {
        'app': 'circle',
        'callback_scheme': 'meerkatcircle',
        if (deviceName != null && deviceName.isNotEmpty) 'device_name': deviceName,
        if (platform != null && platform.isNotEmpty) 'platform': platform,
      },
    );
    return (
      state: (json['state'] as String?) ?? '',
      pollToken: (json['poll_token'] as String?) ?? '',
      authUrl: (json['auth_url'] as String?) ?? '',
      callbackScheme: (json['callback_scheme'] as String?) ?? 'meerkatcircle',
    );
  }

  Future<({bool completed, String token, String email, String displayName})>
      pollMobileBrowserAuth({
    required String state,
    required String pollToken,
  }) async {
    final json = await _request(
      'POST',
      '/api/v1/auth/mobile/poll',
      authenticated: false,
      body: {'state': state, 'poll_token': pollToken},
    );
    if ((json['status'] as String?) != 'completed') {
      return (completed: false, token: '', email: '', displayName: '');
    }
    return (
      completed: true,
      token: (json['token'] as String?) ?? '',
      email: (json['email'] as String?) ?? '',
      displayName: (json['display_name'] as String?) ?? '',
    );
  }

  Future<({String token, String email, String displayName})> loginWithPassword({
    required String email,
    required String password,
  }) async {
    final json = await _request(
      'POST',
      '/api/v1/auth/login',
      authenticated: false,
      body: {'email': email.trim(), 'password': password},
    );
    return (
      token: (json['token'] as String?) ?? '',
      email: (json['email'] as String?) ?? email.trim(),
      displayName: (json['display_name'] as String?) ?? '',
    );
  }

  Future<({String token, String email, String displayName})> registerWithPassword({
    required String email,
    required String password,
    String? displayName,
  }) async {
    final json = await _request(
      'POST',
      '/api/v1/auth/register',
      authenticated: false,
      body: {
        'email': email.trim(),
        'password': password,
        if (displayName != null && displayName.trim().isNotEmpty)
          'display_name': displayName.trim(),
      },
    );
    return (
      token: (json['token'] as String?) ?? '',
      email: (json['email'] as String?) ?? email.trim(),
      displayName: (json['display_name'] as String?) ?? '',
    );
  }

  // -- 1-Payer Circles API (/api/v1/circles/*) -------------------------------

  Future<InvitePreviewInfo> previewInvite(String code) async {
    final clean = code.replaceAll(RegExp(r'[^A-Za-z0-9]'), '').toUpperCase();
    final json = await _request(
      'GET',
      '/api/v1/circles/invite/${Uri.encodeComponent(clean)}',
      authenticated: false,
    );
    return InvitePreviewInfo.fromJson(json);
  }

  Future<List<CircleDetail>> listCircles() async {
    final json = await _request('GET', '/api/v1/circles');
    final list = json['circles'] as List<dynamic>? ?? const [];
    return list
        .whereType<Map<String, dynamic>>()
        .map(CircleDetail.fromJson)
        .toList();
  }

  Future<({CircleDetail circle, String checkinToken, String nodeId, String clientGroup})>
      createCircle({
    required String name,
    String? displayName,
    String platform = 'ios',
  }) async {
    final json = await _request('POST', '/api/v1/circles', body: {
      'name': name.trim(),
      if (displayName != null && displayName.trim().isNotEmpty)
        'display_name': displayName.trim(),
      'platform': platform,
    });
    return (
      circle: CircleDetail.fromJson(json['circle'] as Map<String, dynamic>),
      checkinToken: (json['checkin_token'] as String?) ?? '',
      nodeId: (json['node_id'] as String?) ?? '',
      clientGroup: (json['client_group'] as String?) ?? '',
    );
  }

  Future<({CircleDetail circle, String checkinToken, String nodeId, String clientGroup})>
      joinCircle({
    required String inviteCode,
    String? displayName,
    String platform = 'ios',
  }) async {
    final json = await _request('POST', '/api/v1/circles/join', body: {
      'invite_code': inviteCode.trim().toUpperCase(),
      if (displayName != null && displayName.trim().isNotEmpty)
        'display_name': displayName.trim(),
      'platform': platform,
    });
    return (
      circle: CircleDetail.fromJson(json['circle'] as Map<String, dynamic>),
      checkinToken: (json['checkin_token'] as String?) ?? '',
      nodeId: (json['node_id'] as String?) ?? '',
      clientGroup: (json['client_group'] as String?) ?? '',
    );
  }

  Future<({String checkinToken, String nodeId, String clientGroup})>
      refreshDeviceCheckinToken(String circleId) async {
    final json = await _request(
      'POST',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/device-token',
    );
    return (
      checkinToken: (json['checkin_token'] as String?) ?? '',
      nodeId: (json['node_id'] as String?) ?? '',
      clientGroup: (json['client_group'] as String?) ?? '',
    );
  }

  Future<String> rotateInviteCode(String circleId) async {
    final json = await _request(
      'POST',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/invite/rotate',
    );
    return (json['invite_code'] as String?) ?? '';
  }

  Future<void> setSharingEnabled(String circleId, bool enabled) async {
    await _request(
      'PATCH',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/members/me',
      body: {'sharing_enabled': enabled},
    );
  }

  Future<String?> checkin({
    required String circleId,
    required double lat,
    required double lon,
    double? accuracyM,
    double? batteryPct,
    bool? charging,
    String kind = 'checkin',
    String? note,
  }) async {
    final json = await _request(
      'POST',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/checkin',
      body: {
        'lat': lat,
        'lon': lon,
        'accuracy_m': ?accuracyM,
        'battery_pct': ?batteryPct,
        'charging': ?charging,
        'kind': kind,
        if (note != null && note.isNotEmpty) 'note': note,
        'source': 'circle-mobile',
      },
    );
    return json['zone'] as String?;
  }

  Future<void> updateDriverSafety({
    required String circleId,
    required String memberId,
    bool? teenDriverEnabled,
    double? maxSpeedMph,
    double? speedOverLimitMph,
    bool? curfewEnabled,
    String? curfewStart,
    String? curfewEnd,
  }) async {
    await _request(
      'PATCH',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/members/${Uri.encodeComponent(memberId)}/driver-safety',
      body: {
        'teen_driver_enabled': ?teenDriverEnabled,
        'max_speed_mph': ?maxSpeedMph,
        'speed_over_limit_mph': ?speedOverLimitMph,
        'curfew_enabled': ?curfewEnabled,
        'curfew_start': ?curfewStart,
        'curfew_end': ?curfewEnd,
      },
    );
  }

  Future<DrivingSummary> getDrivingSummary(
    String circleId,
    String memberId, {
    int days = 7,
  }) async {
    final json = await _request(
      'GET',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/members/${Uri.encodeComponent(memberId)}/driving?days=$days',
    );
    return DrivingSummary.fromJson(json);
  }

  Future<void> updateCareSafety({
    required String circleId,
    required String memberId,
    bool? lowBatteryAlertEnabled,
    int? lowBatteryThreshold,
    bool? nightWanderEnabled,
    String? nightWanderStart,
    String? nightWanderEnd,
    bool? wellnessCheckinEnabled,
    String? wellnessCutoffTime,
    String? expectedPlaceName,
    String? expectedByTime,
  }) async {
    await _request(
      'PATCH',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/members/${Uri.encodeComponent(memberId)}/care-safety',
      body: {
        'low_battery_alert_enabled': ?lowBatteryAlertEnabled,
        'low_battery_threshold': ?lowBatteryThreshold,
        'night_wander_enabled': ?nightWanderEnabled,
        'night_wander_start': ?nightWanderStart,
        'night_wander_end': ?nightWanderEnd,
        'wellness_checkin_enabled': ?wellnessCheckinEnabled,
        'wellness_cutoff_time': ?wellnessCutoffTime,
        'expected_place_name': ?expectedPlaceName,
        'expected_by_time': ?expectedByTime,
      },
    );
  }

  Future<void> updateIceCard({
    required String circleId,
    required String memberId,
    String? bloodType,
    String? allergies,
    String? medications,
    String? doctorPhone,
    String? notes,
  }) async {
    await _request(
      'PATCH',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/members/${Uri.encodeComponent(memberId)}/ice',
      body: {
        'blood_type': ?bloodType,
        'allergies': ?allergies,
        'medications': ?medications,
        'doctor_phone': ?doctorPhone,
        'notes': ?notes,
      },
    );
  }

  Future<WatchPairCodeInfo> createWatchPairCode({
    required String circleId,
    required String memberId,
    String platform = 'watchos',
    String? label,
  }) async {
    final json = await _request(
      'POST',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/members/${Uri.encodeComponent(memberId)}/watches/pair-code',
      body: {
        'platform': platform,
        if (label != null && label.trim().isNotEmpty) 'label': label.trim(),
      },
    );
    return WatchPairCodeInfo.fromJson(json);
  }

  Future<void> unpairWatch(String circleId, String watchId) async {
    await _request(
      'DELETE',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/watches/${Uri.encodeComponent(watchId)}',
    );
  }

  Future<void> submitWellnessOk(String circleId, {String? note}) async {
    await _request(
      'POST',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/wellness-ok',
      body: {if (note != null && note.trim().isNotEmpty) 'note': note.trim()},
    );
  }

  Future<void> createPlace({
    required String circleId,
    required String name,
    required double lat,
    required double lon,
    double radiusM = 200.0,
    bool alertOnEnter = true,
    bool alertOnExit = true,
    double? maxSpeedMph,
  }) async {
    await _request(
      'POST',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/places',
      body: {
        'name': name.trim(),
        'lat': lat,
        'lon': lon,
        'radius_m': radiusM,
        'alert_on_enter': alertOnEnter,
        'alert_on_exit': alertOnExit,
        'max_speed_mph': ?maxSpeedMph,
      },
    );
  }

  Future<void> deletePlace(String circleId, String placeId) async {
    await _request(
      'DELETE',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/places/${Uri.encodeComponent(placeId)}',
    );
  }

  Future<List<BreadcrumbPoint>> getMemberHistory(
    String circleId,
    String memberId, {
    int hours = 24,
  }) async {
    final json = await _request(
      'GET',
      '/api/v1/circles/${Uri.encodeComponent(circleId)}/members/${Uri.encodeComponent(memberId)}/history?hours=$hours',
    );
    final raw = json['points'] as List<dynamic>? ?? const [];
    return raw
        .whereType<Map<String, dynamic>>()
        .map(BreadcrumbPoint.fromJson)
        .toList();
  }

  Future<String> startStripeCheckout({
    required String plan,
    required String interval,
    String? circleId,
  }) async {
    final json = await _request(
      'POST',
      '/api/v1/circles/billing/checkout',
      body: {
        'plan': plan,
        'interval': interval,
        if (circleId != null && circleId.isNotEmpty) 'circle_id': circleId,
      },
    );
    return (json['url'] as String?) ?? '';
  }

  Future<void> verifyStorePurchase({
    required String store,
    required String productId,
    String? transactionId,
    String? purchaseToken,
  }) async {
    await _request('POST', '/api/v1/billing/store/verify', body: {
      'store': store,
      'product_id': productId,
      if (transactionId != null && transactionId.isNotEmpty)
        'transaction_id': transactionId,
      if (purchaseToken != null && purchaseToken.isNotEmpty)
        'purchase_token': purchaseToken,
    });
  }
}
