# Meerkat Circle for Wear OS (Google Pixel Watch & Samsung Galaxy Watch)

Standalone LTE & Wi-Fi Wear OS 4+ app (`com.openmeerkat.circle`) built with Jetpack Compose for Wear OS, WorkManager background GPS check-ins, and a Wear OS Quick Tile.

## Highlights
- **Works Without a Phone (LTE Standalone):** `com.google.android.wearable.standalone = true` — ideal for kids without a smartphone or aging parents who leave their phone at home.
- **No Password Typing on the Wrist:** In the Meerkat Circle web/phone app, tap **Care & Watch → Generate 6-Letter Watch Code** and enter the 6 characters on the watch.
- **Background Check-Ins (`WearCheckinWorker`):** Automatically sends GPS, speed, and watch battery % every 15 minutes to `POST /api/v1/circles/watches/checkin` (triggering Saved Place alerts, Low-Battery alerts, and Nighttime Wandering alerts).
- **1-Tap `I'm Here ✓` & 2-Step `Emergency SOS`:** Available inside the app and from the Wear OS Quick Tile (`CircleQuickTileService`).
- **Family Locator on the Wrist:** Fetches live locations, Places, and battery levels via `GET /api/v1/circles/watches/me`.

## Build & Run
```bash
# Open apps/meerkat_circle_wear in Android Studio (or run Gradle with Android SDK 35)
./gradlew :app:assembleRelease
```
