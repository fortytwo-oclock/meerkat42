# Meerkat Circle — App Store & Google Play Listing Kit

Use these copy-paste values for the one-time app shell creation in **App Store Connect** and **Google Play Console**. Everything else (Bundle IDs, provisioning profiles, signed `.ipa` / `.aab` / `.apk` builds, TestFlight uploads, and Apple IAP SKUs) is automated by [`.github/workflows/release-circle-stores.yml`](../.github/workflows/release-circle-stores.yml).

---

## Core App Metadata

- **App Name:** `Meerkat Circle`
- **Subtitle (Apple, <=30 chars):** `Private Family Location Map`
- **Short Description (Google Play, <=80 chars):** `Private 1-payer family & friends location sharing, Places alerts, and care tools.`
- **Bundle ID / Package Name:** `com.openmeerkat.circle`
- **SKU (Apple):** `COM_OPENMEERKAT_CIRCLE`
- **Primary Category:** `Navigation` (or `Social Networking`) · **Secondary:** `Lifestyle`
- **Marketing / Website URL:** `https://meerkatcircle.com` (redirects cleanly to `https://meerkatcircle.app`)
- **Privacy Policy URL:** `https://meerkatcircle.app/privacy`
- **Terms of Service URL:** `https://meerkatcircle.app/terms`
- **Support URL:** `https://meerkatcircle.app`
- **Support Email:** `support@openmeerkat.com`

### Full Description

> **Meerkat Circle** is private Friends & Family location sharing without ads, data brokers, or per-person fees.
>
> **Only 1 person pays — everyone else joins completely free** with a simple 6-character invite code.
>
> **Key Features**
> - **Live Day & Night Street Maps:** Clean vector maps showing family members, battery level, and recent routes.
> - **Places Arrival & Departure Alerts:** Get notified automatically when family members arrive at or leave Home, School, or Work.
> - **Teen Driver Safety:** Optional speed alerts using OpenStreetMap road limits, Slow Zones, curfew notifications, and a 7-day Driver Safety Score.
> - **Family Care & Peace of Mind:** Low-battery alerts, nighttime wandering alerts, Daily Wellness "I'm OK" check-ins, Expected-By school schedules, 2-step SOS, and a Private ICE Medical Card.
> - **Watch Support:** Pair Apple Watch, Wear OS, or Garmin watches using a simple 6-letter watch code.
> - **Privacy First:** Toggle location sharing off anytime (Ghost Mode), leave any circle with one tap, and rest easy knowing we never sell or share your location data.

---

## In-App Subscriptions (1-Payer Model)

| Product ID / SKU | Plan Name | Billing Period | Price | Free Trial |
| :--- | :--- | :--- | :--- | :--- |
| `openmeerkat_family_circle_monthly` | Family Circle (6 People) | Monthly | \$4.99 | 14 days |
| `openmeerkat_family_circle_yearly` | Family Circle (6 People) | Yearly | \$49.00 | 14 days |
| `openmeerkat_extended_circle_monthly` | Extended Circle (15 People) | Monthly | \$8.99 | 14 days |
| `openmeerkat_extended_circle_yearly` | Extended Circle (15 People) | Yearly | \$89.00 | 14 days |

*(Apple App Store Connect SKUs are auto-created by `scripts/provision_circle_apple.py` once the App record exists.)*

---

## Background Location Review Notes (Apple & Google Play)

- **Core Purpose:** Meerkat Circle is a dedicated opt-in Friends & Family location-sharing and safety app.
- **Why Background Location is Needed:** Background location updates keep family members' live pins current, trigger Places arrival/departure geofence alerts (e.g., arriving safely at school or home), and power optional Teen Driver Safety and Family Care alerts even when the phone is locked.
- **User Control & Consent:** Every user explicitly opts in by joining a private circle with a 6-character invite code, sees clear sharing status in the app, and can pause sharing (Ghost Mode) or leave the circle at any time. No location data is sold or used for advertising.
