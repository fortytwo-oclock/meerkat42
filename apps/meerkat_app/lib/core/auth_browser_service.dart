import 'dart:io';

import 'package:flutter/services.dart';

enum BrowserAuthLaunchOutcome {
  /// iOS ASWebAuthenticationSession received the callback URL and closed cleanly.
  callbackReceived,

  /// System browser launched asynchronously (Android / Windows / macOS / Linux);
  /// caller should continue polling the Hub until the user finishes sign-in.
  openedInBrowser,

  /// User explicitly dismissed the auth sheet without finishing.
  cancelled,
}

/// Launches first-party browser sign-in using the best native mechanism per platform:
/// - iOS: `ASWebAuthenticationSession` (shares Safari/Passkey/Apple Sign-In cookies & auto-closes)
/// - Android: System browser Intent (`meerkat42://auth` returns to app)
/// - macOS / Windows / Linux: Default OS browser with automatic Hub poll completion
class AuthBrowserService {
  static const MethodChannel _channel =
      MethodChannel('com.fortytwooclock.meerkat/auth_browser');

  static String _validateBrowserUrl(String raw) {
    final trimmed = raw.trim();
    final uri = Uri.tryParse(trimmed);
    if (uri == null || uri.host.isEmpty) {
      throw ArgumentError('Invalid sign-in URL');
    }
    final scheme = uri.scheme.toLowerCase();
    final isLocal =
        scheme == 'http' && (uri.host == 'localhost' || uri.host == '127.0.0.1');
    if (scheme != 'https' && !isLocal) {
      throw ArgumentError('Sign-in URL must use HTTPS');
    }
    if (trimmed.contains('\n') || trimmed.contains('\r')) {
      throw ArgumentError('Invalid control character in sign-in URL');
    }
    return uri.toString();
  }

  static Future<BrowserAuthLaunchOutcome> openAuthSession({
    required String url,
    String callbackScheme = 'meerkat42',
  }) async {
    final safeUrl = _validateBrowserUrl(url);

    if (Platform.isIOS) {
      final res = await _channel.invokeMapMethod<String, dynamic>(
        'openAuthSession',
        {
          'url': safeUrl,
          'callback_scheme': callbackScheme,
        },
      );
      if (res != null && res['cancelled'] == true) {
        return BrowserAuthLaunchOutcome.cancelled;
      }
      if (res != null && res['completed'] == true) {
        return BrowserAuthLaunchOutcome.callbackReceived;
      }
      return BrowserAuthLaunchOutcome.openedInBrowser;
    }

    if (Platform.isAndroid) {
      await _channel.invokeMethod('openAuthSession', {
        'url': safeUrl,
        'callback_scheme': callbackScheme,
      });
      return BrowserAuthLaunchOutcome.openedInBrowser;
    }

    if (Platform.isMacOS) {
      await Process.start('open', [safeUrl]);
      return BrowserAuthLaunchOutcome.openedInBrowser;
    }

    if (Platform.isWindows) {
      await Process.start(
        'rundll32',
        ['url.dll,FileProtocolHandler', safeUrl],
        runInShell: false,
      );
      return BrowserAuthLaunchOutcome.openedInBrowser;
    }

    if (Platform.isLinux) {
      await Process.start('xdg-open', [safeUrl]);
      return BrowserAuthLaunchOutcome.openedInBrowser;
    }

    throw UnsupportedError('Browser sign-in is not supported on this platform.');
  }
}
