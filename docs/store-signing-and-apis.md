# Private App Store Signing, API Deployment & In-App Subscriptions Guide

- **Private staging & build repo:** `https://github.com/fortytwo-oclock/meerkat42-private`
- **Unified permanent App / Bundle ID (Android, iOS, macOS):** `com.openmeerkat.app`
- **Publisher (Google Play & Microsoft Partner Center):** `42 O'Clock Studios`

Nothing is pushed to the public repository (`fortytwo-oclock/meerkat42`) until you explicitly decide to publish.

---

## 1. Unified In-App Subscription SKUs (Apple App Store & Google Play)

Create these exact auto-renewing subscription product IDs in **App Store Connect** and **Google Play Console** (under `com.openmeerkat.app`) so purchases made on iPhone, Mac, or Android automatically unlock the exact same plan on `https://app.openmeerkat.com`:

| Plan Tier | Monthly SKU | Yearly SKU | Devices | Suggested Price |
| :--- | :--- | :--- | :--- | :--- |
| **Home Cloud** (`home`) | `openmeerkat_home_monthly` | `openmeerkat_home_yearly` | Up to 10 | \$5/mo · \$50/yr |
| **Power User** (`power`) | `openmeerkat_power_monthly` | `openmeerkat_power_yearly` | Up to 30 | \$12/mo · \$120/yr |
| **Team / MSP** (`team`) | `openmeerkat_team_monthly` | `openmeerkat_team_yearly` | Up to 100 | \$29/mo · \$290/yr |
| **Enterprise** (`enterprise`) | `openmeerkat_enterprise_monthly` | `openmeerkat_enterprise_yearly` | Unlimited | \$99/mo · \$990/yr |

### Server-to-Server Renewal & Cancellation Webhooks
- **Apple App Store Server Notifications v2 URL:** `https://app.openmeerkat.com/api/v1/billing/webhooks/apple`
- **Google Play RTDN (Cloud Pub/Sub Push) URL:** `https://app.openmeerkat.com/api/v1/billing/webhooks/google`

### Hub Environment Variables (for Live Server Receipt Verification on `app.openmeerkat.com`)
Add these to `/opt/openmeerkat/cloud.env` when ready for live StoreKit 2 / Play Billing verification:
- `APPLE_BUNDLE_ID=com.openmeerkat.app`
- `APPLE_APP_STORE_ISSUER_ID=<issuer-uuid>`
- `APPLE_APP_STORE_KEY_ID=<key-id>`
- `APPLE_APP_STORE_PRIVATE_KEY=<base64 of AuthKey_XXXX.p8>`
- `GOOGLE_PLAY_PACKAGE_NAME=com.openmeerkat.app`
- `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON=<base64 of service-account.json>`

---

## 2. Google Play Console (`42 O'Clock Studios` · `com.openmeerkat.app`)

### GitHub Actions Secrets (`fortytwo-oclock/meerkat42-private`)
| Secret Name | Value |
| :--- | :--- |
| `ANDROID_KEYSTORE_BASE64` | Base64 of `upload-keystore.jks` (`base64 -w0 upload-keystore.jks`) |
| `ANDROID_KEYSTORE_PASSWORD` | Keystore password |
| `ANDROID_KEY_ALIAS` | Key alias (e.g. `openmeerkat`) |
| `ANDROID_KEY_PASSWORD` | Key password |
| `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON` | Full JSON contents of your Google Cloud Service Account key |

### One-Time Portal Steps
1. **Google Cloud Console:** Enable **Google Play Android Developer API** → Service Accounts → Create key (JSON).
2. **Google Play Console (`42 O'Clock Studios`):** Users and permissions → Invite the service account email → grant **Release Manager** access.
3. **First-time AAB bootstrap:** Upload the first signed `openmeerkat-android.aab` once manually in Play Console → **Internal testing** to register `com.openmeerkat.app`; every release after is 100% automated via API.

---

## 3. Apple App Store Connect / TestFlight (`com.openmeerkat.app`)

### GitHub Actions Secrets (`fortytwo-oclock/meerkat42-private`)
| Secret Name | Value |
| :--- | :--- |
| `APPLE_TEAM_ID` | Your 10-character Apple Developer Team ID |
| `APP_STORE_CONNECT_API_KEY_ID` | Key ID (**App Manager** role in App Store Connect → Integrations → App Store Connect API) |
| `APP_STORE_CONNECT_ISSUER_ID` | Issuer UUID at top of the API Keys page |
| `APP_STORE_CONNECT_PRIVATE_KEY_BASE64` | Base64 of `AuthKey_XXXX.p8` (`base64 -w0 AuthKey_XXXX.p8`) |
| `IOS_BUNDLE_ID` *(optional)* | Defaults to `com.openmeerkat.app` |

### One-Time Portal Steps
1. **Apple Developer Portal:** Register App ID `com.openmeerkat.app` with **In-App Purchase** capability enabled.
2. **App Store Connect:** Create New App with Bundle ID `com.openmeerkat.app`.
3. **App Store Connect API:** Generate Key (**App Manager** role) and download `AuthKey_XXXX.p8`.
4. Set Server Notification v2 URL to `https://app.openmeerkat.com/api/v1/billing/webhooks/apple`.

---

## 4. Microsoft Partner Center (`42 O'Clock Studios`)

### GitHub Actions Secrets (`fortytwo-oclock/meerkat42-private`)
| Secret Name | Value |
| :--- | :--- |
| `MS_STORE_TENANT_ID` | Microsoft Entra ID Tenant ID |
| `MS_STORE_CLIENT_ID` | Entra ID App Registration Client ID |
| `MS_STORE_CLIENT_SECRET` | Entra ID Client Secret |
| `MS_STORE_APP_ID` | Partner Center Store App ID (`9NBLGGH...`) |
| `MS_STORE_PACKAGE_NAME` | Exact `Package/Identity/Name` from Partner Center → Product Identity |
| `MS_STORE_PUBLISHER` | Exact `CN=...` Publisher string from Partner Center → Product Identity |
| `MS_STORE_PUBLISHER_DISPLAY` | `42 O'Clock Studios` (exact Publisher Display Name in Partner Center) |
| `MS_STORE_FLIGHT_ID` *(optional)* | Package Flight UUID for private Microsoft Store testing |

---

## Triggering a Signed Store Test Build

```bash
gh workflow run release-stores.yml \
  --repo fortytwo-oclock/meerkat42-private \
  --ref main \
  -f deploy_play_store=true \
  -f play_track=internal \
  -f deploy_testflight=true \
  -f deploy_ms_store=true
```
