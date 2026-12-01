import 'dart:convert';
import 'dart:io';

import 'models.dart';

class HubApiException implements Exception {
  HubApiException(this.statusCode, this.message);

  final int statusCode;
  final String message;

  @override
  String toString() => 'Hub API error ($statusCode): $message';
}

/// Zero-dependency HTTP client for the Meerkat42 Hub REST API.
class HubClient {
  HubClient({required this.config});

  final HubConnectionConfig config;

  Future<Map<String, dynamic>> _request(
    String method,
    String path, {
    Map<String, dynamic>? body,
  }) async {
    final uri = Uri.parse('${config.restBaseUrl}$path');
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 8);
    try {
      final req = await client.openUrl(method, uri);
      req.headers.set(HttpHeaders.acceptHeader, 'application/json');
      req.headers.set(HttpHeaders.contentTypeHeader, 'application/json');
      if (config.operatorToken.isNotEmpty) {
        req.headers.set(
          HttpHeaders.authorizationHeader,
          'Bearer ${config.operatorToken}',
        );
      }
      if (body != null) {
        req.write(jsonEncode(body));
      }
      final resp = await req.close().timeout(const Duration(seconds: 10));
      final raw = await resp.transform(utf8.decoder).join();
      if (resp.statusCode < 200 || resp.statusCode >= 300) {
        String detail = resp.reasonPhrase;
        try {
          final parsed = decodeJsonObject(raw);
          if (parsed['detail'] != null) detail = parsed['detail'].toString();
        } catch (_) {}
        throw HubApiException(resp.statusCode, detail);
      }
      return decodeJsonObject(raw);
    } finally {
      client.close(force: true);
    }
  }

  Future<List<NodeSummary>> listNodes({String? deviceClass}) async {
    final qs = deviceClass != null && deviceClass.isNotEmpty
        ? '?device_class=${Uri.encodeQueryComponent(deviceClass)}'
        : '';
    final json = await _request('GET', '/api/v1/nodes$qs');
    final rawList = (json['nodes'] as List<dynamic>? ?? const []);
    return rawList
        .whereType<Map<String, dynamic>>()
        .map(NodeSummary.fromJson)
        .toList();
  }

  Future<List<AlertItem>> listAlerts() async {
    final json = await _request('GET', '/api/v1/alerts');
    final rawList = (json['alerts'] as List<dynamic>? ?? const []);
    return rawList
        .whereType<Map<String, dynamic>>()
        .map(AlertItem.fromJson)
        .toList();
  }

  Future<void> acknowledgeAlert(String alertId) async {
    await _request('POST', '/api/v1/alerts/${Uri.encodeComponent(alertId)}/ack');
  }

  Future<List<GeofenceZoneSummary>> listGeofences() async {
    try {
      final json = await _request('GET', '/api/v1/geofences');
      final rawList = (json['geofences'] as List<dynamic>? ?? const []);
      return rawList
          .whereType<Map<String, dynamic>>()
          .map(GeofenceZoneSummary.fromJson)
          .where((z) => z.enabled)
          .toList();
    } catch (_) {
      // Geofences require Pro/Enterprise; skip gracefully on Community/Home tiers.
      return const [];
    }
  }

  Future<({String tier, List<EnterpriseFeatureStatus> enterprise})>
      getLicenseFeatures() async {
    final json = await _request('GET', '/api/v1/license/features');
    final tier = json['active_tier'] as String? ?? 'community';
    final rawList = (json['enterprise_features'] as List<dynamic>? ?? const []);
    final features = rawList
        .whereType<Map<String, dynamic>>()
        .map(EnterpriseFeatureStatus.fromJson)
        .toList();
    return (tier: tier, enterprise: features);
  }

  Future<String> registerPushDevice({
    required String platform,
    required String deviceToken,
    String deviceName = 'Meerkat42 App',
  }) async {
    final json = await _request('POST', '/api/v1/push/devices', body: {
      'platform': platform,
      'device_token': deviceToken,
      'device_name': deviceName,
    });
    return json['id'] as String? ?? '';
  }

  Future<({String token, String tenantName, String tenantSlug, String email})>
      loginWithPassword({
    required String email,
    required String password,
  }) async {
    final json = await _request('POST', '/api/v1/auth/login', body: {
      'email': email.trim(),
      'password': password,
    });
    final token = json['token'] as String? ?? '';
    if (token.isEmpty) {
      throw HubApiException(500, 'Hub did not return an auth token');
    }
    final tenant = json['tenant'] as Map<String, dynamic>? ?? const {};
    final user = json['user'] as Map<String, dynamic>? ?? const {};
    return (
      token: token,
      tenantName: tenant['name'] as String? ?? 'OpenMeerkat Workspace',
      tenantSlug: tenant['slug'] as String? ?? 'default',
      email: user['email'] as String? ?? email.trim(),
    );
  }

  Future<List<String>> listGroupSlugs() async {
    final json = await _request('GET', '/api/v1/groups');
    final rawList = (json['groups'] as List<dynamic>? ?? const []);
    return rawList
        .whereType<Map<String, dynamic>>()
        .map((g) => g['slug'] as String? ?? '')
        .where((s) => s.isNotEmpty)
        .toList();
  }

  Future<({String token, String groupSlug})> createAgentEnrollmentToken({
    required String name,
    String preferredGroupSlug = 'default',
  }) async {
    var targetSlug = preferredGroupSlug.trim().isEmpty
        ? 'default'
        : preferredGroupSlug.trim();
    try {
      final slugs = await listGroupSlugs();
      if (slugs.isNotEmpty && !slugs.contains(targetSlug)) {
        targetSlug = slugs.first;
      }
    } catch (_) {
      // Fall back to preferredGroupSlug if group listing is restricted
    }
    final json = await _request('POST', '/api/v1/agent-tokens', body: {
      'name': name,
      'group_slug': targetSlug,
      'expires_in_days': 365,
    });
    final token = json['token'] as String? ?? '';
    if (token.isEmpty) {
      throw HubApiException(500, 'Hub did not return an enrollment token');
    }
    return (token: token, groupSlug: targetSlug);
  }

  Future<({String token, String tenantName, String tenantSlug, String email})>
      registerAccount({
    required String email,
    required String password,
    String? displayName,
    String? workspaceName,
  }) async {
    final json = await _request('POST', '/api/v1/auth/register', body: {
      'email': email.trim(),
      'password': password,
      if (displayName != null && displayName.trim().isNotEmpty)
        'display_name': displayName.trim(),
      if (workspaceName != null && workspaceName.trim().isNotEmpty)
        'workspace_name': workspaceName.trim(),
    });
    final token = json['token'] as String? ?? '';
    if (token.isEmpty) {
      throw HubApiException(500, 'Hub did not return an auth token');
    }
    final tenant = json['tenant'] as Map<String, dynamic>? ?? const {};
    return (
      token: token,
      tenantName: tenant['name'] as String? ?? 'OpenMeerkat Workspace',
      tenantSlug: tenant['slug'] as String? ?? 'default',
      email: json['email'] as String? ?? email.trim(),
    );
  }

  Future<void> deleteAccount({required String password}) async {
    await _request('DELETE', '/api/v1/auth/account', body: {
      'password': password,
    });
  }

  Future<List<StorePlanItem>> getStoreCatalog() async {
    final json = await _request('GET', '/api/v1/billing/store/catalog');
    final rawList = (json['plans'] as List<dynamic>? ?? const []);
    return rawList
        .whereType<Map<String, dynamic>>()
        .map(StorePlanItem.fromJson)
        .toList();
  }

  Future<({String activeTier, int maxNodes})> verifyStorePurchase({
    required String store,
    required String productId,
    String? transactionId,
    String? purchaseToken,
    String? signedTransaction,
  }) async {
    final json = await _request('POST', '/api/v1/billing/store/verify', body: {
      'store': store,
      'product_id': productId,
      if (transactionId != null && transactionId.isNotEmpty)
        'transaction_id': transactionId,
      if (purchaseToken != null && purchaseToken.isNotEmpty)
        'purchase_token': purchaseToken,
      if (signedTransaction != null && signedTransaction.isNotEmpty)
        'signed_transaction': signedTransaction,
    });
    return (
      activeTier: json['active_tier'] as String? ?? 'community',
      maxNodes: (json['max_nodes'] as num?)?.toInt() ?? 3,
    );
  }

  Future<
      ({
        bool googleEnabled,
        bool appleEnabled,
        bool magicLinkEnabled,
        bool passkeysEnabled,
        bool mobileBrowserAuthEnabled,
      })> getAuthProviders() async {
    final json = await _request('GET', '/api/v1/auth/providers');
    return (
      googleEnabled: json['google_enabled'] == true,
      appleEnabled: json['apple_enabled'] == true,
      magicLinkEnabled: json['magic_link_enabled'] != false,
      passkeysEnabled: json['passkeys_enabled'] != false,
      mobileBrowserAuthEnabled: json['mobile_browser_auth_enabled'] != false,
    );
  }

  Future<void> startEmailOtp({required String email}) async {
    await _request('POST', '/api/v1/auth/magic/start', body: {
      'email': email.trim(),
    });
  }

  Future<({String token, String tenantName, String tenantSlug, String email})>
      verifyEmailOtp({
    required String email,
    required String code,
  }) async {
    final json = await _request('POST', '/api/v1/auth/magic/verify', body: {
      'email': email.trim(),
      'code': code.trim(),
    });
    final tenant = json['tenant'] as Map<String, dynamic>? ?? const {};
    return (
      token: json['token'] as String? ?? '',
      tenantName: tenant['name'] as String? ?? 'OpenMeerkat Workspace',
      tenantSlug: tenant['slug'] as String? ?? 'default',
      email: json['email'] as String? ?? email.trim(),
    );
  }

  Future<({String state, String pollToken, String authUrl, String callbackScheme})>
      startMobileBrowserAuth({
    String? deviceName,
    String? platform,
  }) async {
    final json = await _request('POST', '/api/v1/auth/mobile/start', body: {
      if (deviceName != null && deviceName.isNotEmpty) 'device_name': deviceName,
      if (platform != null && platform.isNotEmpty) 'platform': platform,
    });
    final state = json['state'] as String? ?? '';
    final pollToken = json['poll_token'] as String? ?? '';
    final authUrl = json['auth_url'] as String? ?? '';
    if (state.isEmpty || pollToken.isEmpty || authUrl.isEmpty) {
      throw HubApiException(500, 'Hub returned an incomplete mobile sign-in session');
    }
    return (
      state: state,
      pollToken: pollToken,
      authUrl: authUrl,
      callbackScheme: json['callback_scheme'] as String? ?? 'meerkat42',
    );
  }

  Future<
      ({
        bool completed,
        String token,
        String tenantName,
        String tenantSlug,
        String email,
      })> pollMobileBrowserAuth({
    required String state,
    required String pollToken,
  }) async {
    final json = await _request('POST', '/api/v1/auth/mobile/poll', body: {
      'state': state,
      'poll_token': pollToken,
    });
    final status = json['status'] as String? ?? 'pending';
    if (status != 'completed') {
      return (
        completed: false,
        token: '',
        tenantName: '',
        tenantSlug: '',
        email: '',
      );
    }
    final tenant = json['tenant'] as Map<String, dynamic>? ?? const {};
    return (
      completed: true,
      token: json['token'] as String? ?? '',
      tenantName: tenant['name'] as String? ?? 'OpenMeerkat Workspace',
      tenantSlug: tenant['slug'] as String? ?? 'default',
      email: json['email'] as String? ?? '',
    );
  }
}
