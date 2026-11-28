#!/usr/bin/env python3
"""Upload a Windows .msix package to Microsoft Partner Center via Store Submission API.

Supports both:
- Package Flights (`--flight-id <uuid>`): ideal for private beta testing via Microsoft Store.
- Standard Store submissions (omit `--flight-id`).

Requires environment variables:
  MS_STORE_TENANT_ID
  MS_STORE_CLIENT_ID
  MS_STORE_CLIENT_SECRET
  MS_STORE_APP_ID
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

API_ROOT = "https://manage.devcenter.microsoft.com/v1.0/my/applications"


def _http_json(method: str, url: str, token: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"MS Store API {method} {url} -> HTTP {exc.code}: {body}") from exc


def _get_oauth_token(tenant_id: str, client_id: str, client_secret: str) -> str:
    token_url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/token"
    form = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "resource": "https://manage.devcenter.microsoft.com",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        token_url,
        data=form,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    tok = data.get("access_token")
    if not tok:
        raise RuntimeError(f"Failed to obtain Microsoft Store OAuth token: {data}")
    return str(tok)


def _upload_zip_to_sas(sas_url: str, zip_path: Path) -> None:
    payload = zip_path.read_bytes()
    req = urllib.request.Request(
        sas_url,
        data=payload,
        method="PUT",
        headers={
            "x-ms-blob-type": "BlockBlob",
            "Content-Type": "application/zip",
            "Content-Length": str(len(payload)),
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            if resp.status not in (200, 201):
                raise RuntimeError(f"Blob upload failed with HTTP {resp.status}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Blob upload HTTP {exc.code}: {body}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Upload MSIX to Microsoft Store Submission API")
    parser.add_argument("--package", required=True, help="Path to .msix or .msixbundle file")
    parser.add_argument("--flight-id", default="", help="Optional Partner Center Package Flight ID")
    parser.add_argument("--commit", action="store_true", help="Commit submission immediately after upload")
    args = parser.parse_args()

    tenant_id = os.environ.get("MS_STORE_TENANT_ID", "").strip()
    client_id = os.environ.get("MS_STORE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("MS_STORE_CLIENT_SECRET", "").strip()
    app_id = os.environ.get("MS_STORE_APP_ID", "").strip()
    flight_id = (args.flight_id or os.environ.get("MS_STORE_FLIGHT_ID", "")).strip()

    if not all([tenant_id, client_id, client_secret, app_id]):
        print("Missing MS_STORE_* credentials — skipping Microsoft Store upload.", file=sys.stderr)
        return 1

    pkg_path = Path(args.package)
    if not pkg_path.exists():
        print(f"Package not found: {pkg_path}", file=sys.stderr)
        return 1

    print("Authenticating with Microsoft Entra ID for Partner Center…")
    token = _get_oauth_token(tenant_id, client_id, client_secret)

    if flight_id:
        base = f"{API_ROOT}/{app_id}/flights/{flight_id}/submissions"
        print(f"Creating Package Flight submission on flight {flight_id}…")
        sub = _http_json("POST", base, token)
    else:
        base = f"{API_ROOT}/{app_id}/submissions"
        app_info = _http_json("GET", f"{API_ROOT}/{app_id}", token)
        pending = app_info.get("pendingApplicationSubmission") or {}
        if pending.get("id"):
            print(f"Inspecting pending Store submission {pending['id']}…")
            existing = _http_json("GET", f"{base}/{pending['id']}", token)
            if existing.get("status") == "CommitFailed":
                print(f"Deleting CommitFailed submission {pending['id']} and creating a fresh one…")
                _http_json("DELETE", f"{base}/{pending['id']}", token)
                sub = _http_json("POST", base, token)
            else:
                print(f"Reusing pending Store submission {pending['id']} (status={existing.get('status')})…")
                sub = existing
        else:
            print(f"Creating Store submission for app {app_id}…")
            sub = _http_json("POST", base, token)

    sub_id = sub["id"]
    sas_url = sub["fileUploadUrl"]
    print(f"Using submission {sub_id}")

    # Mark existing packages for deletion and add new package entry
    pkg_key = "flightPackages" if flight_id else "applicationPackages"
    packages = []
    for p in list(sub.get(pkg_key) or []):
        # Only mark already-uploaded packages PendingDelete; drop un-uploaded drafts
        if p.get("fileStatus") == "Uploaded":
            p["fileStatus"] = "PendingDelete"
            packages.append(p)
    packages.append(
        {
            "fileName": pkg_path.name,
            "fileStatus": "PendingUpload",
            "minimumDirectXVersion": "None",
            "minimumSystemRam": "None",
        }
    )
    sub[pkg_key] = packages

    # Collect any PendingUpload listing images available in windows/store_assets
    assets_dir = Path("windows/store_assets")
    extra_files: list[Path] = []
    for listing in (sub.get("listings") or {}).values():
        base_listing = (listing or {}).get("baseListing") or {}
        for img in base_listing.get("images") or []:
            if img.get("fileStatus") == "PendingUpload":
                cand = assets_dir / str(img.get("fileName", ""))
                if cand.exists() and cand not in extra_files:
                    extra_files.append(cand)

    # Zip the MSIX/MSIXBundle (and any pending screenshots) as required by Partner Center blob upload
    zip_path = pkg_path.with_suffix(".upload.zip")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(pkg_path, arcname=pkg_path.name)
        for ef in extra_files:
            zf.write(ef, arcname=ef.name)

    print(f"Updating submission metadata ({pkg_path.name})…")
    _http_json("PUT", f"{base}/{sub_id}", token, sub)

    print(f"Uploading {zip_path.name} ({zip_path.stat().st_size} bytes) to Azure Blob SAS…")
    _upload_zip_to_sas(sas_url, zip_path)
    zip_path.unlink(missing_ok=True)

    if args.commit:
        print(f"Committing submission {sub_id}…")
        _http_json("POST", f"{base}/{sub_id}/commit", token)
        print(f"Microsoft Store submission {sub_id} committed successfully!")
    else:
        print(f"Microsoft Store submission {sub_id} uploaded in draft state (pass --commit to publish).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
