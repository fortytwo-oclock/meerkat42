#!/usr/bin/env python3
"""Provision Meerkat Circle Apple Developer resources via App Store Connect API.

Automates everything Apple exposes over REST API:
1. Registers Bundle IDs `com.openmeerkat.circle` (iOS) and
   `com.openmeerkat.circle.watchkitapp` (watchOS companion) if missing.
2. Enables Push Notifications capability on `com.openmeerkat.circle` if missing
   (In-App Purchase is enabled by default on explicit iOS App IDs).
3. Finds the matching Apple Distribution certificate on the team and creates
   (or reuses) an `IOS_APP_STORE` provisioning profile named
   `Meerkat Circle App Store`, writing it to `--output-profile`.
4. Checks whether the App Store Connect App record for `com.openmeerkat.circle`
   exists yet. When it exists, also ensures the `Meerkat Circle Plans`
   subscription group and 4 1-payer IAP subscription SKUs are registered.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import jwt  # PyJWT[crypto]

ASC_BASE = "https://api.appstoreconnect.apple.com/v1"

CIRCLE_SUBSCRIPTIONS = [
    {
        "productId": "openmeerkat_family_circle_monthly",
        "name": "Family Circle Monthly",
        "subscriptionPeriod": "ONE_MONTH",
        "groupLevel": 2,
    },
    {
        "productId": "openmeerkat_family_circle_yearly",
        "name": "Family Circle Yearly",
        "subscriptionPeriod": "ONE_YEAR",
        "groupLevel": 2,
    },
    {
        "productId": "openmeerkat_extended_circle_monthly",
        "name": "Extended Circle Monthly",
        "subscriptionPeriod": "ONE_MONTH",
        "groupLevel": 1,
    },
    {
        "productId": "openmeerkat_extended_circle_yearly",
        "name": "Extended Circle Yearly",
        "subscriptionPeriod": "ONE_YEAR",
        "groupLevel": 1,
    },
]


class ASCClient:
    def __init__(self, key_id: str, issuer_id: str, private_key_pem: str) -> None:
        self.key_id = key_id
        self.issuer_id = issuer_id
        self.private_key_pem = private_key_pem
        self._token = ""
        self._token_exp = 0

    def _bearer(self) -> str:
        now = int(time.time())
        if self._token and now < self._token_exp - 60:
            return self._token
        exp = now + 900
        payload = {
            "iss": self.issuer_id,
            "iat": now,
            "exp": exp,
            "aud": "appstoreconnect-v1",
        }
        token = jwt.encode(
            payload,
            self.private_key_pem,
            algorithm="ES256",
            headers={"kid": self.key_id, "typ": "JWT"},
        )
        self._token = token if isinstance(token, str) else token.decode("utf-8")
        self._token_exp = exp
        return self._token

    def request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        allow_status: tuple[int, ...] = (),
    ) -> tuple[int, dict]:
        url = path if path.startswith("http") else f"{ASC_BASE}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {
            "Authorization": f"Bearer {self._bearer()}",
            "Accept": "application/json",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8") or "{}"
                return resp.status, json.loads(raw)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            if exc.code in allow_status:
                try:
                    return exc.code, json.loads(raw)
                except Exception:
                    return exc.code, {"raw": raw}
            raise RuntimeError(f"ASC {method} {path} failed ({exc.code}): {raw}") from exc


def ensure_bundle_id(
    client: ASCClient,
    identifier: str,
    name: str,
    platform: str = "IOS",
) -> dict:
    q = urllib.parse.urlencode({"filter[identifier]": identifier, "limit": 50})
    _, res = client.request("GET", f"/bundleIds?{q}")
    for item in res.get("data", []):
        if item.get("attributes", {}).get("identifier") == identifier:
            print(f"[ASC] Bundle ID already exists: {identifier} (id={item['id']})")
            return item

    payload = {
        "data": {
            "type": "bundleIds",
            "attributes": {
                "identifier": identifier,
                "name": name,
                "platform": platform,
            },
        }
    }
    _, created = client.request("POST", "/bundleIds", payload)
    item = created["data"]
    print(f"[ASC] Registered new Bundle ID: {identifier} (id={item['id']})")
    return item


def ensure_capability(client: ASCClient, bundle_id_resource_id: str, cap_type: str) -> None:
    _, res = client.request("GET", f"/bundleIds/{bundle_id_resource_id}/bundleIdCapabilities")
    for cap in res.get("data", []):
        if cap.get("attributes", {}).get("capabilityType") == cap_type:
            print(f"[ASC] Capability already enabled: {cap_type}")
            return

    payload = {
        "data": {
            "type": "bundleIdCapabilities",
            "attributes": {"capabilityType": cap_type},
            "relationships": {
                "bundleId": {
                    "data": {"type": "bundleIds", "id": bundle_id_resource_id}
                }
            },
        }
    }
    status, _ = client.request("POST", "/bundleIdCapabilities", payload, allow_status=(409,))
    if status == 409:
        print(f"[ASC] Capability already present (409): {cap_type}")
    else:
        print(f"[ASC] Enabled capability: {cap_type}")


def find_distribution_cert(client: ASCClient, cert_serial_hex: str | None = None) -> dict:
    _, res = client.request(
        "GET",
        "/certificates?filter[certificateType]=DISTRIBUTION,IOS_DISTRIBUTION&limit=50",
    )
    certs = res.get("data", [])
    if not certs:
        raise RuntimeError(
            "No active Apple Distribution (DISTRIBUTION / IOS_DISTRIBUTION) certificate found in App Store Connect."
        )

    want_serial = (cert_serial_hex or "").replace(":", "").strip().upper().lstrip("0")
    if want_serial:
        for cert in certs:
            got = (cert.get("attributes", {}).get("serialNumber") or "").strip().upper().lstrip("0")
            if got == want_serial:
                print(
                    f"[ASC] Matched Apple Distribution cert id={cert['id']} "
                    f"serial={cert['attributes'].get('serialNumber')} "
                    f"name={cert['attributes'].get('name')}"
                )
                return cert

    # Fallback: prefer newest expiration date
    certs.sort(
        key=lambda c: c.get("attributes", {}).get("expirationDate") or "",
        reverse=True,
    )
    chosen = certs[0]
    print(
        f"[ASC] Selected Apple Distribution cert id={chosen['id']} "
        f"serial={chosen['attributes'].get('serialNumber')} "
        f"name={chosen['attributes'].get('name')}"
    )
    return chosen


def ensure_provisioning_profile(
    client: ASCClient,
    bundle_id_resource_id: str,
    cert_id: str,
    profile_name: str,
    profile_type: str = "IOS_APP_STORE",
) -> dict:
    q = urllib.parse.urlencode({"filter[name]": profile_name, "limit": 50})
    _, res = client.request(
        "GET",
        f"/profiles?{q}&include=certificates,bundleId",
    )
    for prof in res.get("data", []):
        attrs = prof.get("attributes", {})
        if attrs.get("name") != profile_name or attrs.get("profileType") != profile_type:
            continue
        state = attrs.get("profileState")
        rel_bundle = (prof.get("relationships", {}).get("bundleId", {}).get("data") or {}).get("id")
        rel_certs = [
            c.get("id")
            for c in (prof.get("relationships", {}).get("certificates", {}).get("data") or [])
        ]
        if state == "ACTIVE" and rel_bundle == bundle_id_resource_id and cert_id in rel_certs:
            print(f"[ASC] Reusing active provisioning profile '{profile_name}' (id={prof['id']})")
            return prof
        print(
            f"[ASC] Replacing stale/mismatched profile '{profile_name}' "
            f"(id={prof['id']}, state={state})"
        )
        client.request("DELETE", f"/profiles/{prof['id']}", allow_status=(404,))

    payload = {
        "data": {
            "type": "profiles",
            "attributes": {
                "name": profile_name,
                "profileType": profile_type,
            },
            "relationships": {
                "bundleId": {
                    "data": {"type": "bundleIds", "id": bundle_id_resource_id}
                },
                "certificates": {
                    "data": [{"type": "certificates", "id": cert_id}]
                },
            },
        }
    }
    _, created = client.request("POST", "/profiles", payload)
    prof = created["data"]
    print(f"[ASC] Created provisioning profile '{profile_name}' (id={prof['id']})")
    return prof


def check_app_and_subscriptions(client: ASCClient, bundle_id: str) -> tuple[bool, str]:
    q = urllib.parse.urlencode({"filter[bundleId]": bundle_id})
    _, res = client.request("GET", f"/apps?{q}")
    apps = res.get("data", [])
    if not apps:
        print(
            f"[ASC] App Store Connect app record for '{bundle_id}' does NOT exist yet. "
            "Bundle ID & provisioning profile are now ready — click '+ -> New App' in "
            "App Store Connect and choose bundle ID 'com.openmeerkat.circle'."
        )
        return False, ""

    app = apps[0]
    app_id = app["id"]
    app_name = app.get("attributes", {}).get("name", "")
    print(f"[ASC] Found App Store Connect app '{app_name}' (id={app_id}, bundleId={bundle_id})")

    # Ensure subscription group & 4 Circle IAP subscriptions exist
    _, grp_res = client.request("GET", f"/apps/{app_id}/subscriptionGroups?limit=50")
    group = None
    for g in grp_res.get("data", []):
        if g.get("attributes", {}).get("referenceName") == "Meerkat Circle Plans":
            group = g
            break
    if group is None:
        _, created = client.request(
            "POST",
            "/subscriptionGroups",
            {
                "data": {
                    "type": "subscriptionGroups",
                    "attributes": {"referenceName": "Meerkat Circle Plans"},
                    "relationships": {"app": {"data": {"type": "apps", "id": app_id}}},
                }
            },
        )
        group = created["data"]
        print(f"[ASC] Created subscription group 'Meerkat Circle Plans' (id={group['id']})")
    else:
        print(f"[ASC] Subscription group 'Meerkat Circle Plans' exists (id={group['id']})")

    _, sub_res = client.request("GET", f"/subscriptionGroups/{group['id']}/subscriptions?limit=50")
    existing_skus = {
        s.get("attributes", {}).get("productId"): s["id"]
        for s in sub_res.get("data", [])
    }
    for sub in CIRCLE_SUBSCRIPTIONS:
        sku = sub["productId"]
        if sku in existing_skus:
            print(f"[ASC] Subscription SKU exists: {sku} (id={existing_skus[sku]})")
            continue
        status, created = client.request(
            "POST",
            "/subscriptions",
            {
                "data": {
                    "type": "subscriptions",
                    "attributes": {
                        "name": sub["name"],
                        "productId": sku,
                        "subscriptionPeriod": sub["subscriptionPeriod"],
                        "groupLevel": sub["groupLevel"],
                        "familySharable": False,
                    },
                    "relationships": {
                        "group": {
                            "data": {"type": "subscriptionGroups", "id": group["id"]}
                        }
                    },
                }
            },
            allow_status=(409,),
        )
        if status == 409:
            print(f"[ASC] Subscription SKU already registered (409): {sku}")
        else:
            print(f"[ASC] Created subscription SKU: {sku} (id={created['data']['id']})")

    return True, app_id


def write_github_output(values: dict[str, str]) -> None:
    out_path = os.environ.get("GITHUB_OUTPUT")
    if not out_path:
        return
    with open(out_path, "a", encoding="utf-8") as fh:
        for k, v in values.items():
            fh.write(f"{k}={v}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision Meerkat Circle Apple Developer resources")
    parser.add_argument("--bundle-id", default="com.openmeerkat.circle")
    parser.add_argument("--watch-bundle-id", default="com.openmeerkat.circle.watchkitapp")
    parser.add_argument("--profile-name", default="Meerkat Circle App Store")
    parser.add_argument("--cert-serial", default="")
    parser.add_argument("--output-profile", default="")
    args = parser.parse_args()

    key_id = os.environ.get("APP_STORE_CONNECT_API_KEY_ID", "").strip()
    issuer_id = os.environ.get("APP_STORE_CONNECT_ISSUER_ID", "").strip()
    key_b64 = os.environ.get("APP_STORE_CONNECT_PRIVATE_KEY_BASE64", "").strip()
    key_path = os.environ.get("APP_STORE_CONNECT_PRIVATE_KEY_PATH", "").strip()

    if not key_id or not issuer_id:
        print("Missing APP_STORE_CONNECT_API_KEY_ID or APP_STORE_CONNECT_ISSUER_ID", file=sys.stderr)
        return 1

    if key_path and Path(key_path).exists():
        private_key_pem = Path(key_path).read_text(encoding="utf-8")
    elif key_b64:
        private_key_pem = base64.b64decode(key_b64).decode("utf-8")
    else:
        print("Missing App Store Connect private key", file=sys.stderr)
        return 1

    client = ASCClient(key_id, issuer_id, private_key_pem)

    # 1. Register iOS + Watch Bundle IDs
    ios_bid = ensure_bundle_id(client, args.bundle_id, "Meerkat Circle", platform="IOS")
    ensure_bundle_id(client, args.watch_bundle_id, "Meerkat Circle Watch", platform="IOS")

    # 2. Ensure Push Notifications capability on iOS Bundle ID
    ensure_capability(client, ios_bid["id"], "PUSH_NOTIFICATIONS")

    # 3. Match Distribution cert & ensure IOS_APP_STORE provisioning profile
    cert = find_distribution_cert(client, args.cert_serial)
    profile = ensure_provisioning_profile(
        client,
        bundle_id_resource_id=ios_bid["id"],
        cert_id=cert["id"],
        profile_name=args.profile_name,
        profile_type="IOS_APP_STORE",
    )

    profile_uuid = profile.get("attributes", {}).get("uuid", "")
    profile_content_b64 = profile.get("attributes", {}).get("profileContent", "")
    if args.output_profile and profile_content_b64:
        out_file = Path(args.output_profile)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_bytes(base64.b64decode(profile_content_b64))
        print(f"[ASC] Saved provisioning profile to {out_file} (UUID={profile_uuid})")

    # 4. Check App Store Connect app record & IAP subscriptions
    app_exists, app_id = check_app_and_subscriptions(client, args.bundle_id)

    write_github_output(
        {
            "bundle_id": args.bundle_id,
            "profile_name": args.profile_name,
            "profile_uuid": profile_uuid,
            "app_exists": "true" if app_exists else "false",
            "app_id": app_id,
        }
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
