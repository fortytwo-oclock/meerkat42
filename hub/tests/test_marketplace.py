"""Unit tests for the Open-Source Plugin & Collector Marketplace API."""
from __future__ import annotations

import asyncio
import unittest

from fastapi.testclient import TestClient
from sqlalchemy import delete

from hub.config import get_settings
from hub.db.session import session_scope
from hub.main import app
from hub.models import InstalledPlugin, Tenant, UserAccount


class MarketplaceTest(unittest.TestCase):
    def test_marketplace_catalog_install_custom_and_script(self) -> None:
        settings = get_settings()
        saved_bg = settings.background_workers_enabled
        settings.background_workers_enabled = False
        created_tenant_id: str | None = None

        try:
            with TestClient(app) as client:
                reg = client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": "plugins-tester@example.com",
                        "password": "SuperSecurePassword123!",
                        "workspace_name": "Plugin Lab",
                    },
                )
                self.assertEqual(reg.status_code, 201, reg.text)
                token = reg.json()["token"]
                created_tenant_id = reg.json()["tenant"]["id"]
                headers = {"Authorization": f"Bearer {token}"}

                # 1. List full open-source registry
                res = client.get("/api/v1/marketplace/plugins", headers=headers)
                self.assertEqual(res.status_code, 200, res.text)
                body = res.json()
                self.assertGreaterEqual(body["total"], 10)
                self.assertEqual(body["installed_count"], 0)
                self.assertEqual(body["license"], "MIT")

                # 2. Filter by category & search
                res_gpu = client.get(
                    "/api/v1/marketplace/plugins?category=ai-gpu&q=ollama",
                    headers=headers,
                )
                self.assertEqual(res_gpu.status_code, 200)
                self.assertEqual(res_gpu.json()["total"], 1)
                self.assertEqual(res_gpu.json()["plugins"][0]["slug"], "ollama-ai")

                # 3. Install ollama-ai with custom URL
                res_inst = client.post(
                    "/api/v1/marketplace/plugins/ollama-ai/install",
                    headers=headers,
                    json={"config": {"base_url": "http://10.0.0.5:11434"}, "enabled": True},
                )
                self.assertEqual(res_inst.status_code, 200, res_inst.text)
                self.assertTrue(res_inst.json()["installed"])
                self.assertIn("http://10.0.0.5:11434", res_inst.json()["install"]["manifest_json"])

                # 4. Import a custom community plugin
                res_custom = client.post(
                    "/api/v1/marketplace/custom",
                    headers=headers,
                    json={
                        "slug": "my-custom-app",
                        "name": "My Custom App",
                        "tagline": "Health check for internal API",
                        "category": "servers",
                        "collector": {
                            "type": "http_json",
                            "url": "{{url}}/health",
                            "extract": {"queue_depth": "queue.depth"},
                        },
                        "config": {"url": "http://127.0.0.1:9000"},
                    },
                )
                self.assertEqual(res_custom.status_code, 201, res_custom.text)

                # 5. Verify installed_only lists both plugins
                res_only = client.get(
                    "/api/v1/marketplace/plugins?installed_only=true",
                    headers=headers,
                )
                self.assertEqual(res_only.status_code, 200)
                slugs = {p["slug"] for p in res_only.json()["plugins"]}
                self.assertEqual(slugs, {"ollama-ai", "my-custom-app"})

                # 6. Public install script returns valid POSIX shell installer
                res_sh = client.get("/api/v1/marketplace/install-script/nvidia-gpu")
                self.assertEqual(res_sh.status_code, 200)
                self.assertIn("/etc/openmeerkat/plugins.d/nvidia-gpu.json", res_sh.text)

                # 7. Uninstall works cleanly
                res_del = client.delete(
                    "/api/v1/marketplace/plugins/ollama-ai/install",
                    headers=headers,
                )
                self.assertEqual(res_del.status_code, 200)
                self.assertFalse(res_del.json()["installed"])
        finally:
            async def _cleanup() -> None:
                if created_tenant_id:
                    async with session_scope() as session:
                        await session.execute(
                            delete(InstalledPlugin).where(
                                InstalledPlugin.tenant_id == created_tenant_id
                            )
                        )
                        await session.execute(
                            delete(UserAccount).where(UserAccount.tenant_id == created_tenant_id)
                        )
                        await session.execute(
                            delete(Tenant).where(Tenant.id == created_tenant_id)
                        )
                        await session.commit()

            asyncio.run(_cleanup())
            settings.background_workers_enabled = saved_bg


if __name__ == "__main__":
    unittest.main()
