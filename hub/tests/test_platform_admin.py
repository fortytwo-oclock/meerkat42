"""Unit tests for the Platform Super-Admin API (/api/v1/platform-admin/*)."""
from __future__ import annotations

import asyncio
import unittest

from fastapi.testclient import TestClient
from sqlalchemy import delete

from hub.config import get_settings
from hub.db.session import session_scope
from hub.main import app
from hub.models import Tenant, UserAccount


class PlatformAdminApiTest(unittest.TestCase):
    def test_access_control_overview_tier_comp_and_suspend(self) -> None:
        settings = get_settings()
        saved = (
            settings.platform_admin_emails,
            settings.background_workers_enabled,
        )
        settings.platform_admin_emails = "boss-admin@example.com"
        settings.background_workers_enabled = False
        created_tenants: list[str] = []

        try:
            with TestClient(app) as client:
                # 1. Register platform admin owner & regular customer owner
                r_admin = client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": "boss-admin@example.com",
                        "password": "SuperSecurePassword123!",
                        "workspace_name": "OpenMeerkat Ops",
                    },
                )
                self.assertEqual(r_admin.status_code, 201, r_admin.text)
                admin_token = r_admin.json()["token"]
                admin_tenant_id = r_admin.json()["tenant"]["id"]
                created_tenants.append(admin_tenant_id)

                r_cust = client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": "regular-customer@example.com",
                        "password": "SuperSecurePassword123!",
                        "workspace_name": "Customer Co",
                    },
                )
                self.assertEqual(r_cust.status_code, 201, r_cust.text)
                cust_token = r_cust.json()["token"]
                cust_tenant_id = r_cust.json()["tenant"]["id"]
                created_tenants.append(cust_tenant_id)

                # 2. Regular customer sees is_platform_admin=False and gets 403
                me_cust = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {cust_token}"},
                )
                self.assertEqual(me_cust.status_code, 200)
                self.assertFalse(me_cust.json()["is_platform_admin"])

                denied = client.get(
                    "/api/v1/platform-admin/overview",
                    headers={"Authorization": f"Bearer {cust_token}"},
                )
                self.assertEqual(denied.status_code, 403)

                # 3. Spoofing reserved token prefix is blocked (422) and plain email label still gets 403
                reserved_spoof = client.post(
                    "/api/v1/tokens",
                    headers={"Authorization": f"Bearer {cust_token}"},
                    json={"name": "portal:boss-admin@example.com", "role": "owner"},
                )
                self.assertEqual(reserved_spoof.status_code, 422, reserved_spoof.text)
                spoof = client.post(
                    "/api/v1/tokens",
                    headers={"Authorization": f"Bearer {cust_token}"},
                    json={"name": "boss-admin@example.com", "role": "owner"},
                )
                self.assertEqual(spoof.status_code, 201, spoof.text)
                spoof_tok = spoof.json()["token"]
                spoof_res = client.get(
                    "/api/v1/platform-admin/overview",
                    headers={"Authorization": f"Bearer {spoof_tok}"},
                )
                self.assertEqual(spoof_res.status_code, 403)

                # 4. Platform admin sees is_platform_admin=True and full cross-tenant overview
                me_admin = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                self.assertEqual(me_admin.status_code, 200)
                self.assertTrue(me_admin.json()["is_platform_admin"])

                ov = client.get(
                    "/api/v1/platform-admin/overview",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                self.assertEqual(ov.status_code, 200, ov.text)
                body = ov.json()
                self.assertGreaterEqual(body["kpis"]["total_tenants"], 2)
                self.assertGreaterEqual(body["kpis"]["total_users"], 2)
                slugs = {t["slug"] for t in body["tenants"]}
                self.assertIn(r_cust.json()["tenant"]["slug"], slugs)

                # 5. Comp customer tenant to Enterprise tier
                comp = client.post(
                    f"/api/v1/platform-admin/tenants/{cust_tenant_id}/tier",
                    headers={"Authorization": f"Bearer {admin_token}"},
                    json={"tier": "enterprise", "duration_days": 365, "reason": "Friend beta"},
                )
                self.assertEqual(comp.status_code, 200, comp.text)
                self.assertEqual(comp.json()["active_tier"], "enterprise")
                self.assertEqual(comp.json()["max_nodes"], -1)

                # 6. Suspend and reactivate customer tenant (cannot suspend own admin workspace)
                self_suspend = client.patch(
                    f"/api/v1/platform-admin/tenants/{admin_tenant_id}/status",
                    headers={"Authorization": f"Bearer {admin_token}"},
                    json={"is_active": False},
                )
                self.assertEqual(self_suspend.status_code, 400)

                susp = client.patch(
                    f"/api/v1/platform-admin/tenants/{cust_tenant_id}/status",
                    headers={"Authorization": f"Bearer {admin_token}"},
                    json={"is_active": False},
                )
                self.assertEqual(susp.status_code, 200)
                self.assertFalse(susp.json()["is_active"])

                react = client.patch(
                    f"/api/v1/platform-admin/tenants/{cust_tenant_id}/status",
                    headers={"Authorization": f"Bearer {admin_token}"},
                    json={"is_active": True},
                )
                self.assertEqual(react.status_code, 200)
                self.assertTrue(react.json()["is_active"])
        finally:
            async def _cleanup() -> None:
                if created_tenants:
                    async with session_scope() as session:
                        await session.execute(
                            delete(UserAccount).where(UserAccount.tenant_id.in_(created_tenants))
                        )
                        await session.execute(
                            delete(Tenant).where(Tenant.id.in_(created_tenants))
                        )
                        await session.commit()

            asyncio.run(_cleanup())
            settings.platform_admin_emails, settings.background_workers_enabled = saved


if __name__ == "__main__":
    unittest.main()
