# Meerkat Circle — Standalone 1-Payer Friends & Family Location Sharing App

Meerkat Circle is the standalone Friends & Family location-sharing companion built on top of OpenMeerkat's existing Cloud infrastructure:

- **Shared Live Clerk Production**: `https://clerk.openmeerkat.com` (web `@clerk/nextjs` exchange + native mobile browser handoff via `/api/v1/auth/mobile/{start,complete,poll}` with `meerkatcircle://auth`)
- **OpenFreeMap + MapLibre GL v6**: Unlimited commercial vector maps with **Liberty** (Daylight Street) and **Fiord** (Midnight Dark) styles + bundled `/maplibre-gl-worker.js`
- **Existing OpenMeerkat Hub Backend**: `https://app.openmeerkat.com` — reuses `/api/v1/agent/checkin`, Places geofencing (`GeofenceZone` + `evaluate_geofences`), and GPS location breadcrumbs (`Node.labels["location_history"]`)

## 1-Payer Pricing Model (Only 1 Person Pays, Everyone Else Joins Free)

| Plan | Monthly | Yearly | People Included | Places Geofencing | Breadcrumb History | Store SKUs (Apple / Google) |
| --- | --- | --- | --- | --- | --- | --- |
| **Starter Preview** | Free | Free | Up to 2 people | 1 Place | 24 hours | — |
| **Family Circle** | **$4.99 / mo** | **$49 / yr** | **Up to 6 people** (1 payer + 5 free) | Unlimited Places | 7 days | `openmeerkat_family_circle_monthly`, `openmeerkat_family_circle_yearly` |
| **Extended Circle** | **$8.99 / mo** | **$89 / yr** | **Up to 15 people** (1 payer + 14 free) | Unlimited Places | 30 days | `openmeerkat_extended_circle_monthly`, `openmeerkat_extended_circle_yearly` |

### How 6-Character Circle Invite Codes Work
1. The organizer creates a circle (`POST /api/v1/circles`) and receives an unambiguous 6-character code (e.g. `MK7F4Q`).
2. Invited family members or friends sign in with their own free Clerk / OpenMeerkat account and submit the 6-character code (`POST /api/v1/circles/join` or via `/join?code=MK7F4Q`).
3. The Hub enforces the payer's seat limit (2 on Preview, 6 on Family Circle, 15 on Extended Circle), provisions a dedicated tracked `Node` in the circle's `ClientGroup`, and mints a circle-scoped `AgentEnrollmentToken` (`cpa_...`) for screen-off `/api/v1/agent/checkin` updates.
4. Invited members inherit the circle's full Places geofencing, live map, and breadcrumb trail features at **$0/mo** — and can toggle Ghost Mode (`sharing_enabled: false`) or leave anytime (leaving immediately revokes their check-in token).

## Components in `fortytwo-oclock/meerkat42-private`

- **Hub Backend**:
  - `hub/models/circle.py`, `hub/migrations/versions/0016_family_circles.py`, `0017_teen_driver_safety.py`, & `0018_family_care_and_watches.py`
  - `hub/services/driving_safety.py` (3-layer Teen Driver Safety engine: custom Slow Zones, cached OSM road speed limits, hard highway speed cap, optional night curfew, and 7-day Driver Safety Score)
  - `hub/services/family_care.py` (Low-Battery warnings, Nighttime Wandering / Left-Home Late alerts, Daily Wellness check-ins, Expected-By School/Place schedules, and Crash/Fall emergency alerts)
  - `hub/api/v1/circle_watches.py` (6-letter Watch Code pairing, Watch-authenticated `/circles/watches/{pair,checkin,me}`, Family Care rules, Private ICE Medical Card, and Daily Wellness endpoints)
  - `hub/api/v1/circles.py` (`/api/v1/circles/*`, including `PATCH /members/{id}/driver-safety` and `GET /members/{id}/driving`)
  - `hub/api/v1/location.py` (`/api/v1/agent/checkin` Place transition events, Teen Driver speed evaluation, Family Care alerts & Sharing OFF privacy guard)
  - `hub/api/v1/auth.py` (`/api/v1/auth/mobile/{start,complete,poll}` supporting `app: "circle"` -> `meerkatcircle://auth`)
  - `hub/api/v1/store_billing.py` (`GET /api/v1/billing/store/catalog?app=circle` & StoreKit 2 / Google Play receipt verification)
- **Standalone Web App / PWA**: `apps/meerkat_circle_web/` (Next.js 15 + MapLibre GL v6 + Clerk Production, hosted at `https://circle.openmeerkat.com`, including `/privacy`, `/terms`, Teen Driver Safety, Family Care, Private ICE Card, and Watch Pairing)
- **Standalone Mobile & Desktop App**: `apps/meerkat_circle_app/` (Flutter iOS/Android/macOS/Windows/Linux, bundle ID `com.openmeerkat.circle`, URL scheme `meerkatcircle://`)
- **Standalone Wear OS App (Google Pixel Watch & Samsung Galaxy Watch)**: `apps/meerkat_circle_wear/` (Kotlin + Jetpack Compose for Wear OS, LTE standalone, WorkManager 15-min GPS check-ins, Quick Tile, 6-letter Watch Code keypad)
- **Standalone Apple Watch App (watchOS 10+)**: `apps/meerkat_circle_watchos/` (SwiftUI + WidgetKit Complication + CoreLocation, LTE standalone & Apple Watch For Your Kids compatible)
- **Garmin Connect IQ Companion App**: `apps/meerkat_circle_garmin/` (Monkey C Connect IQ app supporting LTE & Bluetooth-bridged Garmins with GPS, heart rate, battery, `I'm Here ✓`, and 2-step `SOS`)

## Local-Staging Quick Start

### Option 1: Docker Compose (Hub + Circle Web App)
```bash
docker compose -f deploy/docker-compose.circle.yml up --build
# Open http://localhost:3001
```

### Option 2: Direct Dev Processes
```bash
# 1. Start Hub locally (runs Alembic migration 0016 automatically)
.venv/bin/uvicorn hub.main:app --host 127.0.0.1 --port 8080 --reload

# 2. Start standalone Circle Web App pointed at local Hub (or omit HUB_URL to hit https://app.openmeerkat.com)
cd apps/meerkat_circle_web
HUB_URL=http://127.0.0.1:8080 npm run dev
# Open http://localhost:3001
```

### Option 3: Standalone Flutter Mobile App
```bash
cd apps/meerkat_circle_app
flutter pub get
flutter test
flutter run
```
