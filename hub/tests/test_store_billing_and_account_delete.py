"""Tests Apple/Google native Store IAP verification, renewal/cancellation webhooks, and in-app account deletion."""
from __future__ import annotations

import base64
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from hub.config import get_settings
from hub.main import app


def _fake_jws(payload: dict) -> str:
    def _b64(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

    return f"{_b64({'alg': 'ES256'})}.{_b64(payload)}.fakesig"


class StoreBillingAndAccountDeleteTest(unittest.TestCase):
    def test_store_catalog_verify_webhooks_and_account_deletion(self) -> None:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

        priv = Ed25519PrivateKey.generate()
        priv_b64 = base64.b64encode(
            priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
        ).decode()
        pub_b64 = base64.b64encode(
            priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        ).decode()

        settings = get_settings()
        saved = (
            settings.admin_token,
            settings.background_workers_enabled,
            settings.license_signing_private_key,
            settings.ed25519_public_key,
        )
        settings.admin_token = "root-owner-store-billing"
        settings.background_workers_enabled = False
        settings.license_signing_private_key = priv_b64
        settings.ed25519_public_key = pub_b64

        try:
            with TestClient(app) as client:
                # 1. Catalog returns canonical com.openmeerkat.app SKUs
                cat = client.get("/api/v1/billing/store/catalog")
                self.assertEqual(cat.status_code, 200)
                body = cat.json()
                self.assertEqual(body["bundle_id"], "com.openmeerkat.app")
                self.assertEqual(body["package_name"], "com.openmeerkat.app")
                tiers = [p["tier"] for p in body["plans"]]
                self.assertEqual(tiers, ["home", "power", "team", "enterprise"])

                # 2. In-app free account registration
                email = "store-buyer@example.com"
                reg = client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": email,
                        "password": "StrongPassword123!",
                        "display_name": "Store Buyer",
                        "workspace_name": "Buyer Family",
                    },
                )
                self.assertEqual(reg.status_code, 201, reg.text)
                user_tok = reg.json()["token"]
                user_headers = {"Authorization": f"Bearer {user_tok}"}

                # 3. Verify Apple StoreKit 2 purchase -> upgrades tenant to power (30 nodes)
                future_ms = int((datetime.now(timezone.utc) + timedelta(days=30)).timestamp() * 1000)
                apple_tx = {
                    "bundleId": "com.openmeerkat.app",
                    "productId": "openmeerkat_power_monthly",
                    "transactionId": "2000000999888",
                    "originalTransactionId": "2000000111222",
                    "expiresDate": future_ms,
                }
                with patch(
                    "hub.api.v1.store_billing._fetch_apple_transaction",
                    new=AsyncMock(return_value=apple_tx),
                ):
                    r_apple = client.post(
                        "/api/v1/billing/store/verify",
                        headers=user_headers,
                        json={
                            "store": "apple",
                            "product_id": "openmeerkat_power_monthly",
                            "transaction_id": "2000000999888",
                        },
                    )
                self.assertEqual(r_apple.status_code, 200, r_apple.text)
                self.assertEqual(r_apple.json()["active_tier"], "power")
                self.assertEqual(r_apple.json()["max_nodes"], 30)

                # Confirm portal reports active Power tier
                portal = client.get("/api/v1/auth/portal", headers=user_headers).json()
                self.assertEqual(portal["license"]["active_tier"], "power")

                # 4. Apple Server Notification v2 EXPIRED -> downgrades to community
                past_ms = int((datetime.now(timezone.utc) - timedelta(hours=2)).timestamp() * 1000)
                expired_tx = {**apple_tx, "expiresDate": past_ms}
                notif_jws = _fake_jws(
                    {
                        "notificationType": "EXPIRED",
                        "data": {"signedTransactionInfo": _fake_jws(expired_tx)},
                    }
                )
                with patch(
                    "hub.api.v1.store_billing._fetch_apple_transaction",
                    new=AsyncMock(return_value=expired_tx),
                ):
                    r_wh_apple = client.post(
                        "/api/v1/billing/webhooks/apple",
                        json={"signedPayload": notif_jws},
                    )
                self.assertEqual(r_wh_apple.status_code, 200, r_wh_apple.text)
                self.assertEqual(r_wh_apple.json()["active_tier"], "community")

                # 5. Verify Google Play subscription -> upgrades tenant to enterprise (-1 unlimited)
                future_iso = (datetime.now(timezone.utc) + timedelta(days=365)).isoformat()
                google_active = {
                    "subscriptionState": "SUBSCRIPTION_STATE_ACTIVE",
                    "lineItems": [
                        {
                            "productId": "openmeerkat_enterprise_yearly",
                            "expiryTime": future_iso,
                        }
                    ],
                }
                with patch(
                    "hub.api.v1.store_billing._fetch_google_subscription",
                    new=AsyncMock(return_value=google_active),
                ):
                    r_google = client.post(
                        "/api/v1/billing/store/verify",
                        headers=user_headers,
                        json={
                            "store": "google",
                            "product_id": "openmeerkat_enterprise_yearly",
                            "purchase_token": "gp-tok-abc1234567890",
                        },
                    )
                self.assertEqual(r_google.status_code, 200, r_google.text)
                self.assertEqual(r_google.json()["active_tier"], "enterprise")
                self.assertEqual(r_google.json()["max_nodes"], -1)

                # 6. Google Play RTDN webhook expiration -> downgrades to community
                google_expired = {
                    "subscriptionState": "SUBSCRIPTION_STATE_EXPIRED",
                    "lineItems": [
                        {
                            "productId": "openmeerkat_enterprise_yearly",
                            "expiryTime": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
                        }
                    ],
                }
                rtdn_data = base64.b64encode(
                    json.dumps(
                        {
                            "packageName": "com.openmeerkat.app",
                            "subscriptionNotification": {
                                "notificationType": 13,
                                "purchaseToken": "gp-tok-abc1234567890",
                                "subscriptionId": "openmeerkat_enterprise_yearly",
                            },
                        }
                    ).encode()
                ).decode()
                with patch(
                    "hub.api.v1.store_billing._fetch_google_subscription",
                    new=AsyncMock(return_value=google_expired),
                ):
                    r_wh_google = client.post(
                        "/api/v1/billing/webhooks/google",
                        json={"message": {"data": rtdn_data}},
                    )
                self.assertEqual(r_wh_google.status_code, 200, r_wh_google.text)
                self.assertEqual(r_wh_google.json()["active_tier"], "community")

                # 7. In-app account deletion rejects wrong password and succeeds with right password
                r_bad_del = client.request(
                    "DELETE",
                    "/api/v1/auth/account",
                    headers=user_headers,
                    json={"password": "WrongPassword!"},
                )
                self.assertEqual(r_bad_del.status_code, 401)

                r_del = client.request(
                    "DELETE",
                    "/api/v1/auth/account",
                    headers=user_headers,
                    json={"password": "StrongPassword123!"},
                )
                self.assertEqual(r_del.status_code, 200, r_del.text)
                self.assertTrue(r_del.json()["deleted"])

                # Revoked token must immediately fail authentication
                r_after = client.get("/api/v1/auth/me", headers=user_headers)
                self.assertEqual(r_after.status_code, 401)
        finally:
            (
                settings.admin_token,
                settings.background_workers_enabled,
                settings.license_signing_private_key,
                settings.ed25519_public_key,
            ) = saved


if __name__ == "__main__":
    unittest.main()
