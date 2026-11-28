"""Tests that Owner/Admin mobile app API tokens can stream device telemetry while Viewer/revoked tokens cannot."""
from __future__ import annotations

import asyncio
import unittest
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from hub.config import get_settings
from hub.db.session import session_scope
from hub.main import app
from hub.models import Node
from hub.repositories import nodes as nodes_repo


class MobileApiTokenStreamTest(unittest.TestCase):
    def test_owner_api_token_streams_and_viewer_token_rejected(self) -> None:
        settings = get_settings()
        saved = (settings.admin_token, settings.background_workers_enabled)
        settings.admin_token = "root-owner-mobile-stream"
        settings.background_workers_enabled = False
        owner_headers = {"Authorization": "Bearer root-owner-mobile-stream"}

        try:
            with TestClient(app) as client:
                # Issue an OWNER token (same as /api/v1/auth/login) and a VIEWER token
                owner_tok = client.post(
                    "/api/v1/tokens",
                    headers=owner_headers,
                    json={"name": "android-session", "role": "owner"},
                ).json()["token"]
                viewer_tok = client.post(
                    "/api/v1/tokens",
                    headers=owner_headers,
                    json={"name": "client-viewer", "role": "viewer"},
                ).json()["token"]

                # 1. VIEWER token must be rejected with UNAUTHORIZED
                with client.websocket_connect(
                    "/api/v1/agent/stream",
                    headers={"X-Node-ID": "android-viewer-denied", "X-Auth-Token": viewer_tok},
                ) as ws:
                    err = ws.receive_json()
                    self.assertEqual(err.get("error"), "UNAUTHORIZED")

                # 2. OWNER token must succeed and register the Android device
                with client.websocket_connect(
                    "/api/v1/agent/stream",
                    headers={"X-Node-ID": "android-test-phone", "X-Auth-Token": owner_tok},
                ) as ws:
                    ws.send_json(
                        {
                            "node_id": "android-test-phone",
                            "hostname": "android-test-phone",
                            "platform": "android",
                            "device_class": "mobile",
                            "agent_version": "2.0.0-flutter-store",
                            "client_group": "default",
                        }
                    )
                    ws.send_json(
                        {
                            "node_id": "android-test-phone",
                            "hostname": "android-test-phone",
                            "platform": "android",
                            "device_class": "mobile",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "host_metrics": {"cpu_usage_pct": 12.0, "ram_usage_pct": 40.0},
                        }
                    )
                    import time

                    match = []
                    for _ in range(30):
                        nodes = client.get("/api/v1/nodes", headers=owner_headers).json()["nodes"]
                        match = [n for n in nodes if n["node_id"] == "android-test-phone"]
                        if match:
                            break
                        time.sleep(0.05)

                self.assertEqual(len(match), 1)
                self.assertEqual(match[0]["device_class"], "mobile")
                self.assertEqual(match[0]["platform"], "android")
        finally:
            async def _cleanup() -> None:
                async with session_scope() as session:
                    node = await session.get(Node, "android-test-phone")
                    if node is not None:
                        await nodes_repo.delete(session, node)

            asyncio.run(_cleanup())
            settings.admin_token, settings.background_workers_enabled = saved


if __name__ == "__main__":
    unittest.main()
