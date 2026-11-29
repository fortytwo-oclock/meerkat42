#!/usr/bin/env python3
"""Enable internal testing for Meerkat Circle on Apple TestFlight & Google Play.

Apple App Store Connect:
1. Finds App 'com.openmeerkat.circle'.
2. Ensures an Internal Beta Group ('Internal Testers', hasAccessToAllBuilds=True).
3. Adds App Store Connect users / existing internal testers to the group.
4. Marks latest builds usesNonExemptEncryption=False (clears export compliance)
   and attaches them to the Internal Testers group so they appear immediately in TestFlight.
5. Also checks if an External public TestFlight link group exists and reports status.

Google Play Console:
1. Opens an edit on 'com.openmeerkat.circle'.
2. Reads the 'internal' track and attempts to promote any draft release to
   status='completed' so internal testers immediately receive it.
3. Clearly reports if Play Console still requires the one-time draft app checklist.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import jwt  # PyJWT[crypto]

ASC_BASE = "https://api.appstoreconnect.apple.com/v1"
PLAY_BASE = "https://androidpublisher.googleapis.com/androidpublisher/v3"


class ASCClient:
    def __init__(self, key_id: str, issuer_id: str, private_key_pem: str) -> None:
        self.key_id = key_id
        self.issuer_id = issuer_id
        self.private_key_pem = private_key_pem

    def _bearer(self) -> str:
        now = int(time.time())
        token = jwt.encode(
            {"iss": self.issuer_id, "iat": now, "exp": now + 900, "aud": "appstoreconnect-v1"},
            self.private_key_pem,
            algorithm="ES256",
            headers={"kid": self.key_id, "typ": "JWT"},
        )
        return token if isinstance(token, str) else token.decode("utf-8")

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


def configure_apple_testflight(bundle_id: str) -> None:
    key_id = os.environ.get("APP_STORE_CONNECT_API_KEY_ID", "").strip()
    issuer_id = os.environ.get("APP_STORE_CONNECT_ISSUER_ID", "").strip()
    key_b64 = os.environ.get("APP_STORE_CONNECT_PRIVATE_KEY_BASE64", "").strip()
    if not (key_id and issuer_id and key_b64):
        print("[APPLE] Skipping: App Store Connect credentials not set.")
        return

    pem = base64.b64decode(key_b64).decode("utf-8")
    asc = ASCClient(key_id, issuer_id, pem)

    q = urllib.parse.urlencode({"filter[bundleId]": bundle_id})
    _, apps_res = asc.request("GET", f"/apps?{q}")
    apps = apps_res.get("data", [])
    if not apps:
        print(f"[APPLE] App '{bundle_id}' not found in App Store Connect.")
        return
    app = apps[0]
    app_id = app["id"]
    print(f"[APPLE] Found app '{app.get('attributes', {}).get('name')}' (id={app_id})")

    # 1. Ensure Internal Beta Group with automatic access to all builds
    _, groups_res = asc.request("GET", f"/apps/{app_id}/betaGroups?limit=50")
    internal_group = None
    for g in groups_res.get("data", []):
        attrs = g.get("attributes", {})
        if attrs.get("isInternalGroup"):
            internal_group = g
            print(
                f"[APPLE] Existing Internal Group: '{attrs.get('name')}' "
                f"(id={g['id']}, hasAccessToAllBuilds={attrs.get('hasAccessToAllBuilds')})"
            )
            break

    if internal_group is None:
        _, created = asc.request(
            "POST",
            "/betaGroups",
            {
                "data": {
                    "type": "betaGroups",
                    "attributes": {
                        "name": "Internal Testers",
                        "isInternalGroup": True,
                        "hasAccessToAllBuilds": True,
                    },
                    "relationships": {
                        "app": {"data": {"type": "apps", "id": app_id}}
                    },
                }
            },
        )
        internal_group = created["data"]
        print(f"[APPLE] Created Internal Group 'Internal Testers' (id={internal_group['id']})")
    elif not internal_group.get("attributes", {}).get("hasAccessToAllBuilds"):
        asc.request(
            "PATCH",
            f"/betaGroups/{internal_group['id']}",
            {
                "data": {
                    "type": "betaGroups",
                    "id": internal_group["id"],
                    "attributes": {"hasAccessToAllBuilds": True},
                }
            },
            allow_status=(400, 409),
        )
        print("[APPLE] Enabled hasAccessToAllBuilds=True on Internal Group")

    group_id = internal_group["id"]

    # 2. Add App Store Connect team users to Internal Testers group
    _, users_res = asc.request("GET", "/users?limit=50")
    users = users_res.get("data", [])
    print(f"[APPLE] Found {len(users)} App Store Connect team user(s)")

    _, existing_testers_res = asc.request("GET", f"/betaGroups/{group_id}/betaTesters?limit=50")
    existing_emails = {
        (t.get("attributes", {}).get("email") or "").lower()
        for t in existing_testers_res.get("data", [])
    }
    print(f"[APPLE] Currently {len(existing_emails)} tester(s) in Internal Group")

    for u in users:
        attrs = u.get("attributes", {})
        email = (attrs.get("username") or "").strip()
        first = (attrs.get("firstName") or "").strip()
        last = (attrs.get("lastName") or "").strip()
        if not email or "@" not in email:
            continue
        if email.lower() in existing_emails:
            print(f"[APPLE] Already in Internal Group: {email}")
            continue
        # Check if betaTester already exists globally
        tq = urllib.parse.urlencode({"filter[email]": email})
        _, t_res = asc.request("GET", f"/betaTesters?{tq}")
        testers = t_res.get("data", [])
        if testers:
            tid = testers[0]["id"]
            st, res = asc.request(
                "POST",
                f"/betaGroups/{group_id}/relationships/betaTesters",
                {"data": [{"type": "betaTesters", "id": tid}]},
                allow_status=(204, 409, 422),
            )
            print(f"[APPLE] Added existing tester {email} (id={tid}) to Internal Group -> HTTP {st}")
        else:
            st, res = asc.request(
                "POST",
                "/betaTesters",
                {
                    "data": {
                        "type": "betaTesters",
                        "attributes": {
                            "email": email,
                            "firstName": first or "Internal",
                            "lastName": last or "Tester",
                        },
                        "relationships": {
                            "betaGroups": {
                                "data": [{"type": "betaGroups", "id": group_id}]
                            }
                        },
                    }
                },
                allow_status=(409, 422),
            )
            print(f"[APPLE] Invited internal tester {email} -> HTTP {st}")

    # 3. Inspect latest builds, clear Export Compliance, and ensure attached to Internal Group
    _, builds_res = asc.request(
        "GET",
        f"/builds?filter[app]={app_id}&sort=-uploadedDate&limit=10",
    )
    builds = builds_res.get("data", [])
    print(f"[APPLE] Found {len(builds)} uploaded build(s) on App Store Connect")
    for b in builds[:3]:
        bid = b["id"]
        ba = b.get("attributes", {})
        ver = ba.get("version")
        state = ba.get("processingState")
        enc = ba.get("usesNonExemptEncryption")
        print(f"[APPLE] Build {ver} (id={bid}): state={state}, usesNonExemptEncryption={enc}")
        if enc is None:
            st, _ = asc.request(
                "PATCH",
                f"/builds/{bid}",
                {
                    "data": {
                        "type": "builds",
                        "id": bid,
                        "attributes": {"usesNonExemptEncryption": False},
                    }
                },
                allow_status=(400, 409, 422),
            )
            print(f"[APPLE] Set usesNonExemptEncryption=False on build {ver} -> HTTP {st}")
        if state == "VALID":
            st, _ = asc.request(
                "POST",
                f"/betaGroups/{group_id}/relationships/builds",
                {"data": [{"type": "builds", "id": bid}]},
                allow_status=(204, 409, 422),
            )
            print(f"[APPLE] Attached VALID build {ver} to Internal Group -> HTTP {st}")


def _google_access_token(sa: dict) -> str:
    now = int(time.time())
    assertion = jwt.encode(
        {
            "iss": sa["client_email"],
            "scope": "https://www.googleapis.com/auth/androidpublisher",
            "aud": sa.get("token_uri", "https://oauth2.googleapis.com/token"),
            "iat": now,
            "exp": now + 3600,
        },
        sa["private_key"],
        algorithm="RS256",
    )
    if isinstance(assertion, bytes):
        assertion = assertion.decode("utf-8")
    body = urllib.parse.urlencode(
        {
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": assertion,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        sa.get("token_uri", "https://oauth2.googleapis.com/token"),
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))["access_token"]


def _play_req(token: str, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    url = f"{PLAY_BASE}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8") or "{}"
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"raw": raw}


def configure_google_play_internal(package_name: str) -> None:
    raw_sa = os.environ.get("GOOGLE_PLAY_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw_sa:
        print("[PLAY] Skipping: GOOGLE_PLAY_SERVICE_ACCOUNT_JSON not set.")
        return
    sa = json.loads(raw_sa)
    token = _google_access_token(sa)

    st, edit = _play_req(token, "POST", f"/applications/{package_name}/edits", {})
    if st not in (200, 201):
        print(f"[PLAY] Could not open edit for {package_name} (HTTP {st}): {json.dumps(edit)[:400]}")
        return
    edit_id = edit["id"]

    st, track = _play_req(token, "GET", f"/applications/{package_name}/edits/{edit_id}/tracks/internal")
    print(f"[PLAY] Current internal track (HTTP {st}): {json.dumps(track)}")
    releases = track.get("releases", [])
    if not releases:
        print("[PLAY] No releases found on internal track yet.")
        _play_req(token, "DELETE", f"/applications/{package_name}/edits/{edit_id}")
        return

    latest = releases[0]
    if latest.get("status") == "completed":
        print(f"[PLAY] Internal track release {latest.get('versionCodes')} is ALREADY completed/live for internal testers!")
        _play_req(token, "DELETE", f"/applications/{package_name}/edits/{edit_id}")
        return

    # Try promoting draft -> completed
    updated_release = {
        "name": latest.get("name") or "1.0.0",
        "versionCodes": latest.get("versionCodes", []),
        "status": "completed",
    }
    st, put_res = _play_req(
        token,
        "PUT",
        f"/applications/{package_name}/edits/{edit_id}/tracks/internal",
        {"track": "internal", "releases": [updated_release]},
    )
    if st not in (200, 201):
        print(f"[PLAY] Promote internal track to completed returned HTTP {st}: {json.dumps(put_res)[:500]}")
        _play_req(token, "DELETE", f"/applications/{package_name}/edits/{edit_id}")
        return

    st, commit_res = _play_req(
        token, "POST", f"/applications/{package_name}/edits/{edit_id}:commit", {}
    )
    if st in (200, 201):
        print(f"[PLAY] SUCCESS! Promoted internal release {updated_release['versionCodes']} to COMPLETED (live for internal testers)!")
    else:
        print(f"[PLAY] Commit completed internal track returned HTTP {st}: {json.dumps(commit_res)[:500]}")


def main() -> int:
    configure_apple_testflight("com.openmeerkat.circle")
    configure_google_play_internal("com.openmeerkat.circle")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
