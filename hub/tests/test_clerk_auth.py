"""Unit tests for dual-mode Clerk RS256 JWT verification and /api/v1/auth/clerk/exchange."""
from __future__ import annotations

import asyncio
import base64
import json
import time
import unittest

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient
from sqlalchemy import delete

from hub.config import get_settings
from hub.db.session import session_scope
from hub.main import app
from hub.models import Tenant, UserAccount


def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _sign_rs256(private_key: rsa.RSAPrivateKey, claims: dict, kid: str = "test-kid") -> str:
    header = {"alg": "RS256", "typ": "JWT", "kid": kid}
    h = _b64u(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p = _b64u(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    sig = private_key.sign(
        f"{h}.{p}".encode("ascii"),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    return f"{h}.{p}.{_b64u(sig)}"


class ClerkAuthExchangeTest(unittest.TestCase):
    def test_clerk_exchange_provisions_and_links_accounts(self) -> None:
        priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pub_pem = priv.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("utf-8")

        settings = get_settings()
        saved = (
            settings.clerk_jwt_key,
            settings.clerk_issuer,
            settings.clerk_publishable_key,
            settings.background_workers_enabled,
        )
        settings.clerk_jwt_key = pub_pem
        settings.clerk_issuer = "https://clerk.openmeerkat.com"
        settings.clerk_publishable_key = "pk_live_Y2xlcmsub3Blbm1lZXJrYXQuY29tJA"
        settings.background_workers_enabled = False

        created_tenant_ids: list[str] = []
        now = int(time.time())
        try:
            with TestClient(app) as client:
                # 1. Public discovery reports Clerk enabled
                prov = client.get("/api/v1/auth/providers")
                self.assertEqual(prov.status_code, 200)
                self.assertTrue(prov.json()["clerk_enabled"])
                self.assertEqual(prov.json()["clerk_issuer"], "https://clerk.openmeerkat.com")

                # 2. Expired token is rejected
                expired_jwt = _sign_rs256(
                    priv,
                    {
                        "sub": "user_expired",
                        "iss": "https://clerk.openmeerkat.com",
                        "exp": now - 600,
                        "email": "expired@example.com",
                        "email_verified": True,
                    },
                )
                r_exp = client.post(
                    "/api/v1/auth/clerk/exchange",
                    headers={"Authorization": f"Bearer {expired_jwt}"},
                )
                self.assertEqual(r_exp.status_code, 401)

                # 3. Wrong issuer is rejected
                bad_iss = _sign_rs256(
                    priv,
                    {
                        "sub": "user_wrong_iss",
                        "iss": "https://evil.example.com",
                        "exp": now + 300,
                        "email": "evil@example.com",
                        "email_verified": True,
                    },
                )
                r_iss = client.post(
                    "/api/v1/auth/clerk/exchange",
                    headers={"Authorization": f"Bearer {bad_iss}"},
                )
                self.assertEqual(r_iss.status_code, 401)

                # 4. Brand-new Clerk user auto-provisions an isolated tenant & working Hub token
                new_jwt = _sign_rs256(
                    priv,
                    {
                        "sub": "user_clerk_new_001",
                        "iss": "https://clerk.openmeerkat.com",
                        "exp": now + 300,
                        "email": "alice-clerk@example.com",
                        "name": "Alice Clerk",
                        "email_verified": True,
                    },
                )
                r_new = client.post(
                    "/api/v1/auth/clerk/exchange",
                    headers={"Authorization": f"Bearer {new_jwt}"},
                )
                self.assertEqual(r_new.status_code, 200, r_new.text)
                body_new = r_new.json()
                self.assertTrue(body_new["is_new_user"])
                self.assertEqual(body_new["email"], "alice-clerk@example.com")
                self.assertEqual(body_new["clerk_user_id"], "user_clerk_new_001")
                created_tenant_ids.append(body_new["tenant"]["id"])

                # Issued Hub token works against /api/v1/auth/me
                me_res = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {body_new['token']}"},
                )
                self.assertEqual(me_res.status_code, 200)
                self.assertEqual(me_res.json()["tenant_id"], body_new["tenant"]["id"])

                # 5. Existing email/password user links seamlessly by verified email
                reg = client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": "legacy-link@example.com",
                        "password": "SuperSecurePassword123!",
                        "workspace_name": "Legacy Fleet",
                    },
                )
                self.assertEqual(reg.status_code, 201, reg.text)
                legacy_tenant_id = reg.json()["tenant"]["id"]
                created_tenant_ids.append(legacy_tenant_id)

                # Unverified email cannot hijack existing account
                unverified_jwt = _sign_rs256(
                    priv,
                    {
                        "sub": "user_clerk_unverified",
                        "iss": "https://clerk.openmeerkat.com",
                        "exp": now + 300,
                        "email": "legacy-link@example.com",
                        "email_verified": False,
                    },
                )
                r_unver = client.post(
                    "/api/v1/auth/clerk/exchange",
                    headers={"Authorization": f"Bearer {unverified_jwt}"},
                )
                self.assertEqual(r_unver.status_code, 403)

                # Verified email links seamlessly and preserves exact legacy tenant
                verified_jwt = _sign_rs256(
                    priv,
                    {
                        "sub": "user_clerk_legacy_002",
                        "iss": "https://clerk.openmeerkat.com",
                        "exp": now + 300,
                        "email": "legacy-link@example.com",
                        "email_verified": True,
                    },
                )
                r_link = client.post(
                    "/api/v1/auth/clerk/exchange",
                    headers={"Authorization": f"Bearer {verified_jwt}"},
                )
                self.assertEqual(r_link.status_code, 200, r_link.text)
                self.assertFalse(r_link.json()["is_new_user"])
                self.assertEqual(r_link.json()["tenant"]["id"], legacy_tenant_id)

                # 6. Mobile browser handoff: start -> pending -> complete -> poll -> one-time burn
                r_start = client.post(
                    "/api/v1/auth/mobile/start",
                    json={"platform": "ios", "device_name": "Kyle iPhone"},
                )
                self.assertEqual(r_start.status_code, 200, r_start.text)
                m_start = r_start.json()
                self.assertIn("/auth/mobile?state=", m_start["auth_url"])
                self.assertEqual(m_start["callback_scheme"], "meerkat42")

                r_pend = client.post(
                    "/api/v1/auth/mobile/poll",
                    json={"state": m_start["state"], "poll_token": m_start["poll_token"]},
                )
                self.assertEqual(r_pend.status_code, 200)
                self.assertEqual(r_pend.json()["status"], "pending")

                # Wrong poll_token is rejected
                r_bad_poll = client.post(
                    "/api/v1/auth/mobile/poll",
                    json={"state": m_start["state"], "poll_token": "wrong-secret-token-123456"},
                )
                self.assertEqual(r_bad_poll.status_code, 401)

                # Browser completes handoff with Clerk JWT
                r_comp = client.post(
                    "/api/v1/auth/mobile/complete",
                    headers={"Authorization": f"Bearer {verified_jwt}"},
                    json={"state": m_start["state"]},
                )
                self.assertEqual(r_comp.status_code, 200, r_comp.text)
                self.assertEqual(
                    r_comp.json()["redirect_url"],
                    f"meerkat42://auth?state={m_start['state']}",
                )

                # Mobile app redeems Hub token once
                r_done = client.post(
                    "/api/v1/auth/mobile/poll",
                    json={"state": m_start["state"], "poll_token": m_start["poll_token"]},
                )
                self.assertEqual(r_done.status_code, 200, r_done.text)
                done_body = r_done.json()
                self.assertEqual(done_body["status"], "completed")
                self.assertEqual(done_body["email"], "legacy-link@example.com")
                self.assertEqual(done_body["tenant"]["id"], legacy_tenant_id)
                self.assertTrue(done_body["token"])

                # Issued mobile token works immediately on /api/v1/auth/me
                r_mobile_me = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {done_body['token']}"},
                )
                self.assertEqual(r_mobile_me.status_code, 200)
                self.assertEqual(r_mobile_me.json()["tenant_id"], legacy_tenant_id)

                # Second poll fails because session is burned after redemption
                r_replay = client.post(
                    "/api/v1/auth/mobile/poll",
                    json={"state": m_start["state"], "poll_token": m_start["poll_token"]},
                )
                self.assertEqual(r_replay.status_code, 404)
        finally:
            async def _cleanup() -> None:
                async with session_scope() as session:
                    if created_tenant_ids:
                        await session.execute(
                            delete(UserAccount).where(UserAccount.tenant_id.in_(created_tenant_ids))
                        )
                        await session.execute(
                            delete(Tenant).where(Tenant.id.in_(created_tenant_ids))
                        )
                        await session.commit()

            asyncio.run(_cleanup())
            (
                settings.clerk_jwt_key,
                settings.clerk_issuer,
                settings.clerk_publishable_key,
                settings.background_workers_enabled,
            ) = saved


if __name__ == "__main__":
    unittest.main()
