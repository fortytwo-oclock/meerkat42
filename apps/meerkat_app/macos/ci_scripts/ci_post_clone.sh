#!/bin/bash
set -euo pipefail

# Xcode Cloud post-clone hook for OpenMeerkat (macOS).
# Installs Flutter, generates Xcode/SwiftPM configs, and installs CocoaPods if present.

APP_DIR="$CI_PRIMARY_REPOSITORY_PATH/apps/meerkat_app"
cd "$APP_DIR"

FLUTTER_HOME="$HOME/flutter"
if [ ! -d "$FLUTTER_HOME" ]; then
  git clone https://github.com/flutter/flutter.git --depth 1 -b "${FLUTTER_BRANCH:-stable}" "$FLUTTER_HOME"
fi
export PATH="$FLUTTER_HOME/bin:$PATH"

flutter --version
flutter precache --macos
flutter pub get

# Monotonically increasing build number: pubspec floor + Xcode Cloud CI_BUILD_NUMBER
PUBSPEC_BUILD=$(grep -E '^version:' pubspec.yaml | sed -E 's/.*\+([0-9]+).*/\1/' || echo "1")
BUILD_NUMBER=$((PUBSPEC_BUILD + ${CI_BUILD_NUMBER:-1}))
echo "Using macOS CFBundleVersion=${BUILD_NUMBER} (pubspec=${PUBSPEC_BUILD}, CI_BUILD_NUMBER=${CI_BUILD_NUMBER:-unset})"

flutter build macos --config-only --release --build-number="$BUILD_NUMBER"

if [ -f "macos/Podfile" ]; then
  if ! command -v pod >/dev/null 2>&1; then
    HOMEBREW_NO_AUTO_UPDATE=1 brew install cocoapods
  fi
  (cd macos && pod install)
fi

exit 0
