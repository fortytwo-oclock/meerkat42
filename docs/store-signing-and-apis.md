# Private App Store Signing & API Deployment Guide

All private beta builds and store API uploads run in the **private** staging repository:
`https://github.com/fortytwo-oclock/meerkat42-private`

Nothing is pushed to the public repository until you explicitly decide to publish.

---

## 1. Google Play Console (Android Internal Testing)

Package ID: `com.fortytwooclock.meerkat_app`

### Secrets to add in `fortytwo-oclock/meerkat42-private` → Settings → Secrets → Actions
| Secret Name | Value |
| :--- | :--- |
| `ANDROID_KEYSTORE_BASE64` | Base64 of your `upload-keystore.jks` (`base64 -w0 upload-keystore.jks`) |
| `ANDROID_KEYSTORE_PASSWORD` | Keystore password |
| `ANDROID_KEY_ALIAS` | Key alias (e.g. `openmeerkat`) |
| `ANDROID_KEY_PASSWORD` | Key password |
| `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON` | Full JSON contents of your Google Cloud Service Account key |

### One-Time Portal Steps
1. **Google Cloud Console:** Enable **Google Play Android Developer API** → IAM & Admin → Service Accounts → Create key (JSON).
2. **Google Play Console:** Users and permissions → Invite the service account email → grant **App access → OpenMeerkat → Releases (Testing tracks & Production)**.
3. **First-time AAB bootstrap:** Google Play requires the *very first* `.aab` for a brand-new app to be uploaded once manually in Play Console → **Testing → Internal testing → Create new release**. Download the signed `meerkat42-android-aab` artifact from the first workflow run, upload it once, and every subsequent update is 100% automated via API!

---

## 2. Apple App Store Connect / TestFlight (iOS & macOS)

Default Bundle ID: `com.fortytwooclock.meerkatApp` (override with `IOS_BUNDLE_ID` secret if you registered a different bundle ID in Apple Developer).

### Secrets to add in `fortytwo-oclock/meerkat42-private`
| Secret Name | Value |
| :--- | :--- |
| `APPLE_TEAM_ID` | Your 10-character Apple Developer Team ID (from developer.apple.com → Membership) |
| `APP_STORE_CONNECT_API_KEY_ID` | Key ID from App Store Connect → Users & Access → Integrations → App Store Connect API |
| `APP_STORE_CONNECT_ISSUER_ID` | Issuer ID (UUID shown at top of the API Keys page) |
| `APP_STORE_CONNECT_PRIVATE_KEY_BASE64` | Base64 of `AuthKey_XXXX.p8` (`base64 -w0 AuthKey_XXXX.p8`) |
| `IOS_BUNDLE_ID` *(optional)* | Custom bundle ID if not `com.fortytwooclock.meerkatApp` |
| `APPLE_DIST_CERT_BASE64` *(optional)* | Base64 of Apple Distribution `.p12` cert (only needed if not using Xcode automatic cloud signing) |
| `APPLE_DIST_CERT_PASSWORD` *(optional)* | Password for the `.p12` cert |
| `IOS_PROVISIONING_PROFILE_BASE64` *(optional)* | Base64 of `.mobileprovision` (manual signing only) |
| `IOS_PROVISIONING_PROFILE_NAME` *(optional)* | Exact provisioning profile name (manual signing only) |

### One-Time Portal Steps
1. **Apple Developer Portal:** Certificates, Identifiers & Profiles → Identifiers → Register App ID (`com.fortytwooclock.meerkatApp` or your preferred ID).
2. **App Store Connect:** My Apps → `+` → New App → pick that Bundle ID.
3. **App Store Connect API Key:** Users & Access → Integrations → App Store Connect API → Generate Key (**App Manager** role) → download `AuthKey_XXXX.p8`.
4. Trigger workflow with `deploy_testflight=true` → build appears in **App Store Connect → TestFlight** in ~5–10 minutes!

---

## 3. Microsoft Store / Partner Center (Windows MSIX)

### Secrets to add in `fortytwo-oclock/meerkat42-private`
| Secret Name | Value |
| :--- | :--- |
| `MS_STORE_TENANT_ID` | Microsoft Entra ID Tenant ID |
| `MS_STORE_CLIENT_ID` | Entra ID App Registration Client ID |
| `MS_STORE_CLIENT_SECRET` | Entra ID Client Secret |
| `MS_STORE_APP_ID` | Partner Center Store App ID (e.g. `9NBLGGH...`) |
| `MS_STORE_PACKAGE_NAME` | Package Identity Name from Partner Center → Product management → Product identity |
| `MS_STORE_PUBLISHER` | Publisher string from Product identity (e.g. `CN=XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX`) |
| `MS_STORE_PUBLISHER_DISPLAY` | Your Publisher Display Name |
| `MS_STORE_FLIGHT_ID` *(optional)* | Partner Center Package Flight UUID (for private Store beta testing) |

### One-Time Portal Steps
1. **Microsoft Partner Center:** Reserve app name (`OpenMeerkat`) → note **Product identity** (`Name`, `Publisher`, `App ID`).
2. **Partner Center → Account settings → User management → Microsoft Entra applications:** Add/link an Entra App Registration with **Developer** role and generate a Client Secret.
3. *(Recommended for testing)* Create a **Package Flight** in Partner Center for your test Microsoft accounts and copy the Flight ID into `MS_STORE_FLIGHT_ID`.

---

## Triggering a Signed Store Test Build

From GitHub Actions (or CLI):
```bash
gh workflow run release-stores.yml \
  --repo fortytwo-oclock/meerkat42-private \
  --ref main \
  -f deploy_play_store=true \
  -f play_track=internal \
  -f deploy_testflight=true \
  -f deploy_ms_store=true
```
