"""Tests for per-tenant Dashboard configuration of White-Label Branding, OIDC SSO, Custom Ingest, and Action1 RMM."""
from __future__ import annotations

import asyncio
import base64
import json
import unittest
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from fastapi.testclient import TestClient

from hub.billing.issuer import issue_license
from hub.config import get_settings
from hub.db.session import session_scope
from hub.main import app
from hub.models import TenantSettings


def _sign_enterprise_token(private: ed25519.Ed25519PrivateKey, subject: str) -> str:
    priv_b64 = base64.b64encode(
        private.private_bytes(
            serialization.Encoding.Raw,
            serialization.PrivateFormat.Raw,
            serialization.NoEncryption(),
        )
    ).decode()
    token, _claims = issue_license(
        priv_b64,
        subject=subject,
        customer_name="Acme MSP",
        plan={
            "tier": "enterprise",
            "max_nodes": 500,
            "features": ["*"],
            "white_label_name": "Claim Brand",
        },
        expires_at=datetime.now(timezone.utc) + timedelta(days=30),
    )
    return token


class TenantEnterpriseConfigTest(unittest.TestCase):
    def test_self_serve_branding_sso_custom_ingest_and_action1_with_env_fallback(self) -> None:
        settings = get_settings()
        saved = (
            settings.admin_token,
            settings.background_workers_enabled,
            settings.ed25519_public_key,
            settings.oidc_issuer_url,
            settings.oidc_client_id,
            settings.oidc_redirect_uri,
            settings.action1_client_id,
            settings.action1_client_secret,
            settings.action1_region,
        )
        private = ed25519.Ed25519PrivateKey.generate()
        settings.admin_token = "test-enterprise-cfg-owner"
        settings.background_workers_enabled = False
        settings.ed25519_public_key = base64.b64encode(
            private.public_key().public_bytes(
                serialization.Encoding.Raw, serialization.PublicFormat.Raw
            )
        ).decode()
        settings.oidc_issuer_url = "https://env-idp.example.com"
        settings.oidc_client_id = "env-client"
        settings.oidc_redirect_uri = "https://env.example.com/callback"
        settings.action1_client_id = "env-a1-id"
        settings.action1_client_secret = "env-a1-secret"
        settings.action1_region = "Europe"
        headers = {"Authorization": "Bearer test-enterprise-cfg-owner"}

        try:
            with TestClient(app) as client:
                # Apply Enterprise license so white_label & sso_oidc are unlocked
                lic = client.post(
                    "/api/v1/license",
                    headers=headers,
                    json={
                        "license_token": _sign_enterprise_token(
                            private, app.state.default_tenant_id
                        )
                    },
                )
                self.assertEqual(lic.status_code, 200, lic.text)

                # 1. Branding starts from license claim fallback, then Dashboard override wins
                b0 = client.get("/api/v1/branding")
                self.assertEqual(b0.status_code, 200)
                self.assertEqual(b0.json()["source"], "license")
                self.assertEqual(b0.json()["product_name"], "Claim Brand")

                b1 = client.put(
                    "/api/v1/branding",
                    headers=headers,
                    json={
                        "product_name": "Acme Monitor",
                        "logo_url": "https://acme.example.com/logo.png",
                        "primary_color": "#0ea5e9",
                    },
                )
                self.assertEqual(b1.status_code, 200, b1.text)
                self.assertEqual(b1.json()["source"], "dashboard")
                self.assertEqual(b1.json()["product_name"], "Acme Monitor")
                self.assertEqual(b1.json()["primary_color"], "#0ea5e9")

                # 2. OIDC SSO falls back to env vars first, then Dashboard override wins (and never leaks secret)
                s0 = client.get("/api/v1/sso/config", headers=headers)
                self.assertEqual(s0.status_code, 200)
                self.assertEqual(s0.json()["source"], "env")
                self.assertEqual(s0.json()["issuer_url"], "https://env-idp.example.com")

                s1 = client.put(
                    "/api/v1/sso/config",
                    headers=headers,
                    json={
                        "enabled": True,
                        "provider_name": "Okta Corp",
                        "issuer_url": "https://acme.okta.com/oauth2/default",
                        "client_id": "okta-cid-123",
                        "client_secret": "super-secret-value",
                        "redirect_uri": "https://app.openmeerkat.com/login",
                        "allowed_domain": "acme.com",
                    },
                )
                self.assertEqual(s1.status_code, 200, s1.text)
                body = s1.json()
                self.assertEqual(body["source"], "dashboard")
                self.assertTrue(body["enabled"])
                self.assertTrue(body["has_client_secret"])
                self.assertNotIn("super-secret-value", s1.text)
                self.assertEqual(body["allowed_domain"], "acme.com")

                # Clearing Dashboard OIDC reverts cleanly back to env vars
                s2 = client.delete("/api/v1/sso/config", headers=headers)
                self.assertEqual(s2.status_code, 200)
                self.assertEqual(s2.json()["source"], "env")

                # 3. Custom Ingest Hostname validation + save + clear
                bad_host = client.put(
                    "/api/v1/custom-ingest",
                    headers=headers,
                    json={"hostname": "sub.openmeerkat.com"},
                )
                self.assertEqual(bad_host.status_code, 422)

                h1 = client.put(
                    "/api/v1/custom-ingest",
                    headers=headers,
                    json={"hostname": "ingest.acme.example"},
                )
                self.assertEqual(h1.status_code, 200, h1.text)
                self.assertEqual(h1.json()["hostname"], "ingest.acme.example")
                self.assertEqual(h1.json()["cname_target"], "ingest.openmeerkat.com")

                h2 = client.delete("/api/v1/custom-ingest", headers=headers)
                self.assertEqual(h2.status_code, 200)
                self.assertIsNone(h2.json()["hostname"])

                # 4. Action1 falls back to env vars, then Dashboard override wins without leaking secret
                a0 = client.get("/api/v1/integrations/action1/status", headers=headers)
                self.assertEqual(a0.status_code, 200)
                self.assertEqual(a0.json()["source"], "env")
                self.assertEqual(a0.json()["region"], "Europe")

                a1 = client.put(
                    "/api/v1/integrations/action1/config",
                    headers=headers,
                    json={
                        "region": "NorthAmerica",
                        "client_id": "dash-a1-id",
                        "client_secret": "dash-a1-secret-xyz",
                        "default_org_id": "org-42",
                    },
                )
                self.assertEqual(a1.status_code, 200, a1.text)
                self.assertEqual(a1.json()["source"], "dashboard")
                self.assertEqual(a1.json()["region"], "NorthAmerica")
                self.assertTrue(a1.json()["has_client_secret"])
                self.assertNotIn("dash-a1-secret-xyz", a1.text)

                a2 = client.delete("/api/v1/integrations/action1/config", headers=headers)
                self.assertEqual(a2.status_code, 200)
                self.assertEqual(a2.json()["source"], "env")
        finally:
            async def _cleanup() -> None:
                async with session_scope() as session:
                    from sqlalchemy import delete
                    from hub.models import LicenseRecord

                    await session.execute(delete(TenantSettings))
                    await session.execute(delete(LicenseRecord))

            asyncio.run(_cleanup())
            (
                settings.admin_token,
                settings.background_workers_enabled,
                settings.ed25519_public_key,
                settings.oidc_issuer_url,
                settings.oidc_client_id,
                settings.oidc_redirect_uri,
                settings.action1_client_id,
                settings.action1_client_secret,
                settings.action1_region,
            ) = saved


if __name__ == "__main__":
    unittest.main()
