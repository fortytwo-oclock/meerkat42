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

/// Launches Clerk browser sign-in using the best native mechanism per platform:
/// - iOS: `ASWebAuthenticationSession` (shares Safari/Apple Sign-In cookies & auto-closes)
/// - Android: System browser Intent (`meerkat42://auth` returns to app)
/// - macOS / Windows / Linux: Default OS browser with automatic Hub poll completion
class AuthBrowserService {
  static const MethodChannel _channel =
      MethodChannel('com.fortytwooclock.meerkat/auth_browser');

  static Future<BrowserAuthLaunchOutcome> openAuthSession({
    required String url,
    String callbackScheme = 'meerkat42',
  }) async {
    if (Platform.isIOS) {
      final res = await _channel.invokeMapMethod<String, dynamic>(
        'openAuthSession',
        {
          'url': url,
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
        'url': url,
        'callback_scheme': callbackScheme,
      });
      return BrowserAuthLaunchOutcome.openedInBrowser;
    }

    if (Platform.isMacOS) {
      await Process.start('open', [url]);
      return BrowserAuthLaunchOutcome.openedInBrowser;
    }

    if (Platform.isWindows) {
      await Process.start('cmd', ['/c', 'start', '', url], runInShell: false);
      return BrowserAuthLaunchOutcome.openedInBrowser;
    }

    if (Platform.isLinux) {
      await Process.start('xdg-open', [url]);
      return BrowserAuthLaunchOutcome.openedInBrowser;
    }

    throw UnsupportedError('Browser sign-in is not supported on this platform.');
  }
}
