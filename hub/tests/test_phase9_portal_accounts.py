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


if __name__ == "__main__":
    unittest.main()
