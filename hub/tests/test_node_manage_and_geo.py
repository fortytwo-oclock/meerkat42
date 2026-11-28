"""Tests for PATCH /api/v1/nodes/{node_id}: rename, move room/group, sticky reconnect preservation, and geo pinning."""
from __future__ import annotations

import asyncio
import unittest

from fastapi.testclient import TestClient

from hub.config import get_settings
from hub.db.session import session_scope
from hub.main import app
from hub.models import ClientGroup, Node
from hub.repositories import nodes as nodes_repo


class NodeManageAndGeoTest(unittest.TestCase):
    def test_rename_move_group_sticky_handshake_and_geo_pin(self) -> None:
        settings = get_settings()
        saved = (settings.admin_token, settings.background_workers_enabled)
        settings.admin_token = "root-owner-node-manage"
        settings.background_workers_enabled = False
        headers = {"Authorization": "Bearer root-owner-node-manage"}

        try:
            with TestClient(app) as client:
                # Simulate initial Android connect showing up as "localhost" in "default"
                async def _seed() -> None:
                    async with session_scope() as session:
                        await nodes_repo.upsert_handshake(
                            session,
                            tenant_id=app.state.default_tenant_id,
                            node_id="android-localhost-test",
                            hostname="localhost",
                            arch="arm64",
                            client_group="default",
                            agent_version="2.0.0-flutter-store",
                            remote_ip="127.0.0.1",
                            device_class="mobile",
                            platform="android",
                        )

                asyncio.run(_seed())

                # 1. Rename + move to a brand-new room "Mobile Phones" + pin GPS coordinates
                patched = client.patch(
                    "/api/v1/nodes/android-localhost-test",
                    headers=headers,
                    json={
                        "hostname": "Kyle's Pixel 9",
                        "client_group": "Mobile Phones",
                        "create_group": True,
                        "location": {
                            "lat": 37.7749,
                            "lon": -122.4194,
                            "zone": "Home Office",
                            "source": "manual",
                        },
                    },
                )
                self.assertEqual(patched.status_code, 200, patched.text)
                body = patched.json()
                self.assertEqual(body["hostname"], "Kyle's Pixel 9")
                self.assertEqual(body["client_group"], "mobile-phones")
                self.assertAlmostEqual(body["last_location"]["lat"], 37.7749, places=4)
                self.assertEqual(body["last_location"]["zone"], "Home Office")

                # 2. Simulate agent reconnecting and still reporting hostname="localhost" & group="field"
                async def _reconnect() -> None:
                    async with session_scope() as session:
                        await nodes_repo.upsert_handshake(
                            session,
                            tenant_id=app.state.default_tenant_id,
                            node_id="android-localhost-test",
                            hostname="localhost",
                            arch="arm64",
                            client_group="field",
                            agent_version="2.0.0-flutter-store",
                            remote_ip="127.0.0.1",
                            device_class="mobile",
                            platform="android",
                        )

                asyncio.run(_reconnect())

                # Custom name & room must be preserved!
                fetched = client.get("/api/v1/nodes/android-localhost-test", headers=headers)
                self.assertEqual(fetched.status_code, 200)
                self.assertEqual(fetched.json()["hostname"], "Kyle's Pixel 9")
                self.assertEqual(fetched.json()["client_group"], "mobile-phones")

                # 3. Clear geo pin
                cleared = client.patch(
                    "/api/v1/nodes/android-localhost-test",
                    headers=headers,
                    json={"clear_location": True},
                )
                self.assertEqual(cleared.status_code, 200)
                self.assertIsNone(cleared.json()["last_location"])
        finally:
            async def _cleanup() -> None:
                async with session_scope() as session:
                    from sqlalchemy import delete

                    node = await session.get(Node, "android-localhost-test")
                    if node is not None:
                        await nodes_repo.delete(session, node)
                    await session.execute(
                        delete(ClientGroup).where(ClientGroup.slug.in_(["mobile-phones", "field"]))
                    )

            asyncio.run(_cleanup())
            settings.admin_token, settings.background_workers_enabled = saved


if __name__ == "__main__":
    unittest.main()
