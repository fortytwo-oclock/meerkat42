"""Tests for Phase 9: Customer Accounts (/auth/register, /auth/login, /auth/portal), tenant isolation, and randomized tokens."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from hub.api.v1.auth import hash_password, verify_password
from hub.config import get_settings
from hub.main import app


class PasswordHashUnitTest(unittest.TestCase):
    def test_scrypt_hash_is_salted_and_verified(self) -> None:
        h1 = hash_password("correct-horse-battery-staple")
        h2 = hash_password("correct-horse-battery-staple")
        self.assertTrue(h1.startswith("scrypt$"))
        self.assertNotEqual(h1, h2, "Each password hash must use a unique random salt")
        self.assertTrue(verify_password("correct-horse-battery-staple", h1))
        self.assertFalse(verify_password("wrong-password", h1))
        self.assertFalse(verify_password("anything", "not-a-valid-hash"))


class CustomerPortalAuthTest(unittest.TestCase):
    def test_register_login_tenant_isolation_portal_and_randomized_tokens(self) -> None:
        settings = get_settings()
        saved = (
            settings.admin_token,
            settings.background_workers_enabled,
            settings.billing_email_enabled,
            settings.cloud_base_domain,
        )
        settings.admin_token = "root-owner-phase9"
        settings.background_workers_enabled = False
        settings.billing_email_enabled = False
        settings.cloud_base_domain = "openmeerkat.com"

        try:
            with patch("hub.api.v1.auth.send_transactional_email", return_value=False):
                with TestClient(app) as client:
                    # 1. Register Customer A
                    reg_a = client.post(
                        "/api/v1/auth/register",
                        json={
                            "email": "alice@example.org",
                            "password": "StrongPassword123!",
                            "workspace_name": "Alice Homelab",
                            "display_name": "Alice",
                        },
                    )
                    self.assertEqual(reg_a.status_code, 201, reg_a.text)
                    a_data = reg_a.json()
                    self.assertTrue(a_data["token"].startswith("cpt_"))
                    self.assertEqual(a_data["principal"]["role"], "owner")
                    self.assertEqual(a_data["tenant"]["name"], "Alice Homelab")
                    a_headers = {"Authorization": f"Bearer {a_data['token']}"}

                    # 2. Duplicate email rejected with 409
                    dup = client.post(
                        "/api/v1/auth/register",
                        json={
                            "email": "ALICE@example.org",
                            "password": "AnotherPassword123!",
                        },
                    )
                    self.assertEqual(dup.status_code, 409)

                    # 3. Bad password rejected with 401
                    bad_login = client.post(
                        "/api/v1/auth/login",
                        json={"email": "alice@example.org", "password": "wrong-password"},
                    )
                    self.assertEqual(bad_login.status_code, 401)

                    # 4. Valid login mints a fresh randomized token bound to same tenant
                    login_a = client.post(
                        "/api/v1/auth/login",
                        json={"email": "alice@example.org", "password": "StrongPassword123!"},
                    )
                    self.assertEqual(login_a.status_code, 200, login_a.text)
                    a2_data = login_a.json()
                    self.assertNotEqual(a2_data["token"], a_data["token"])
                    self.assertEqual(a2_data["tenant"]["id"], a_data["tenant"]["id"])
                    a2_headers = {"Authorization": f"Bearer {a2_data['token']}"}

                    # 5. Portal summary reflects isolated tenant & vanity URL
                    portal = client.get("/api/v1/auth/portal", headers=a2_headers)
                    self.assertEqual(portal.status_code, 200, portal.text)
                    pdata = portal.json()
                    self.assertEqual(pdata["tenant"]["id"], a_data["tenant"]["id"])
                    self.assertEqual(pdata["tenant"]["name"], "Alice Homelab")
                    self.assertEqual(pdata["fleet"]["groups_count"], 1)
                    self.assertIn(".openmeerkat.com", pdata["tenant"]["vanity_subdomain_url"] or "")

                    # 6. Auto-mint two randomized enrollment tokens for Alice's default group
                    t1 = client.post(
                        "/api/v1/agent-tokens",
                        json={"name": "linux-1", "group_slug": "default", "expires_in_days": 7},
                        headers=a_headers,
                    )
                    t2 = client.post(
                        "/api/v1/agent-tokens",
                        json={"name": "linux-2", "group_slug": "default", "expires_in_days": 30},
                        headers=a2_headers,
                    )
                    self.assertEqual(t1.status_code, 201, t1.text)
                    self.assertEqual(t2.status_code, 201, t2.text)
                    self.assertNotEqual(t1.json()["token"], t2.json()["token"])

                    # 7. Register Customer B and confirm complete tenant isolation
                    reg_b = client.post(
                        "/api/v1/auth/register",
                        json={
                            "email": "bob@example.org",
                            "password": "BobPassword123!",
                            "workspace_name": "Bob Studio",
                        },
                    )
                    self.assertEqual(reg_b.status_code, 201, reg_b.text)
                    b_data = reg_b.json()
                    self.assertNotEqual(b_data["tenant"]["id"], a_data["tenant"]["id"])
                    b_headers = {"Authorization": f"Bearer {b_data['token']}"}

                    b_portal = client.get("/api/v1/auth/portal", headers=b_headers)
                    self.assertEqual(b_portal.status_code, 200)
                    self.assertEqual(b_portal.json()["tenant"]["id"], b_data["tenant"]["id"])
                    self.assertEqual(b_portal.json()["fleet"]["active_agent_tokens"], 0)
        finally:
            (
                settings.admin_token,
                settings.background_workers_enabled,
                settings.billing_email_enabled,
                settings.cloud_base_domain,
            ) = saved


class BillingUpgradeProrationTest(unittest.TestCase):
    def test_checkout_upgrades_active_subscription_in_place_and_ignores_stale_cancel(self) -> None:
        import asyncio
        import httpx
        from hub.api.v1.billing import get_stripe_gateway
        from hub.billing.gateway import StripeGateway
        from hub.db.session import session_scope
        from hub.repositories import billing as billing_repo

        settings = get_settings()
        saved = (
            settings.admin_token,
            settings.background_workers_enabled,
            settings.stripe_secret_key,
            settings.stripe_product_plans_json,
        )
        settings.admin_token = "root-owner-billing-p9"
        settings.background_workers_enabled = False
        settings.stripe_secret_key = "sk_test_mock"
        settings.stripe_product_plans_json = (
            '{"prod_home":{"price_id":"price_home_m","annual_price_id":"price_home_y","tier":"home","max_nodes":10,"features":["alerts"]},'
            '"prod_team":{"price_id":"price_team_m","annual_price_id":"price_team_y","tier":"team","max_nodes":100,"features":["alerts"]}}'
        )

        recorded: list[tuple[str, str, str]] = []
        current_price = {"id": "price_home_m"}

        def handler(request: httpx.Request) -> httpx.Response:
            body_txt = request.content.decode()
            recorded.append((request.method, request.url.path, body_txt))
            if request.method == "GET" and request.url.path.endswith("/subscriptions/sub_active_1"):
                return httpx.Response(
                    200,
                    json={
                        "id": "sub_active_1",
                        "status": "active",
                        "items": {"data": [{"id": "si_item_1", "price": {"id": current_price["id"]}}]},
                    },
                )
            if request.method == "POST" and request.url.path.endswith("/subscriptions/sub_active_1"):
                if "price_team_y" in body_txt:
                    current_price["id"] = "price_team_y"
                elif "price_home_y" in body_txt:
                    current_price["id"] = "price_home_y"
                return httpx.Response(
                    200,
                    json={"id": "sub_active_1", "status": "active"},
                )
            return httpx.Response(404, json={"error": "unexpected"})

        mock_gw = StripeGateway("sk_test_mock", transport=httpx.MockTransport(handler))
        app.dependency_overrides[get_stripe_gateway] = lambda: mock_gw
        try:
            with patch("hub.api.v1.auth.send_transactional_email", return_value=False):
                with TestClient(app) as client:
                    reg = client.post(
                        "/api/v1/auth/register",
                        json={"email": "upgrade-test@example.org", "password": "StrongPassword123!"},
                    )
                    self.assertEqual(reg.status_code, 201, reg.text)
                    tenant_id = reg.json()["tenant"]["id"]
                    headers = {"Authorization": f"Bearer {reg.json()['token']}"}

                    async def _seed_and_check_stale() -> bool:
                        async with session_scope() as session:
                            await billing_repo.upsert_subscription(
                                session,
                                tenant_id=tenant_id,
                                customer_id="cus_1",
                                subscription_id="sub_active_1",
                                product_id="prod_home",
                                status="active",
                                customer_email="upgrade-test@example.org",
                                current_period_end=None,
                                cancel_at_period_end=False,
                                event_created=100,
                            )
                            _, applied = await billing_repo.upsert_subscription(
                                session,
                                tenant_id=tenant_id,
                                customer_id="cus_1",
                                subscription_id="sub_old_superseded",
                                product_id="prod_home",
                                status="canceled",
                                customer_email="upgrade-test@example.org",
                                current_period_end=None,
                                cancel_at_period_end=False,
                                event_created=200,
                            )
                            return applied

                    self.assertFalse(asyncio.run(_seed_and_check_stale()))

                    # 1. Switch same tier from Monthly -> Yearly in-place
                    up_yr = client.post(
                        "/api/v1/billing/checkout",
                        json={"product_id": "prod_home", "interval": "year"},
                        headers=headers,
                    )
                    self.assertEqual(up_yr.status_code, 200, up_yr.text)
                    self.assertTrue(up_yr.json()["upgraded"])
                    self.assertEqual(up_yr.json()["interval"], "year")

                    # 2. Switch to Team Yearly in-place without duplicate Checkout Session
                    up = client.post(
                        "/api/v1/billing/checkout",
                        json={"product_id": "prod_team", "interval": "year"},
                        headers=headers,
                    )
                    self.assertEqual(up.status_code, 200, up.text)
                    self.assertTrue(up.json()["upgraded"])
                    self.assertIsNone(up.json()["url"])
                    self.assertEqual(up.json()["tier"], "team")
                    self.assertEqual(up.json()["interval"], "year")
                    self.assertFalse(
                        any("checkout/sessions" in path for _, path, _ in recorded),
                        "Must NOT create a duplicate Checkout Session when an active subscription exists",
                    )
                    post_bodies = [body for m, path, body in recorded if m == "POST" and "sub_active_1" in path]
                    self.assertEqual(len(post_bodies), 2)
                    self.assertIn("price_home_y", post_bodies[0])
                    self.assertIn("price_team_y", post_bodies[1])
                    self.assertIn("create_prorations", post_bodies[1])

                    # 3. Re-requesting the exact active Team Yearly returns already_active
                    same = client.post(
                        "/api/v1/billing/checkout",
                        json={"product_id": "prod_team", "interval": "year"},
                        headers=headers,
                    )
                    self.assertEqual(same.status_code, 200)
                    self.assertTrue(same.json()["already_active"])
                    self.assertFalse(same.json()["upgraded"])
        finally:
            app.dependency_overrides.pop(get_stripe_gateway, None)
            (
                settings.admin_token,
                settings.background_workers_enabled,
                settings.stripe_secret_key,
                settings.stripe_product_plans_json,
            ) = saved


if __name__ == "__main__":
    unittest.main()
