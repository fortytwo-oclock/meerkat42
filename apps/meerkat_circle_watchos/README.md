# Meerkat Circle for Apple Watch (watchOS 10+)

Standalone SwiftUI Apple Watch app (`com.openmeerkat.circle.watchkitapp`) + WidgetKit Watch-Face Complication.

## Highlights
- **Works Standalone Over LTE / Wi-Fi (Including Apple Watch For Your Kids):** Set `WKRunsIndependentlyOfCompanionApp = true` — pair with a 6-character Watch Code generated in the Meerkat Circle phone or web app (zero password typing on the watch).
- **1-Tap `I'm Here ✓` & 2-Step `Emergency SOS`:** Big, clear buttons plus a Watch-Face Complication (`CircleComplicationWidget.swift`).
- **Start Live Walk Mode:** Continuous GPS tracking while walking to school or on a walk, plus periodic `WKApplicationRefreshBackgroundTask` check-ins and battery reporting.
- **Family Tab on the Wrist:** View where every family member is right from the watch (`GET /api/v1/circles/watches/me`).

## Build in Xcode
```bash
# Optional: generate .xcodeproj with XcodeGen on macOS
brew install xcodegen
cd apps/meerkat_circle_watchos
xcodegen generate
open MeerkatCircleWatch.xcodeproj
```
