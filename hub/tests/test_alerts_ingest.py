"""Tests for POST /api/v1/alerts/ingest (Email-to-Alert & external appliance webhooks)."""
from __future__ import annotations

import asyncio
import unittest

from fastapi.testclient import TestClient

from hub.config import get_settings
from hub.db.session import session_scope
from hub.main import app
from hub.models import Node
from hub.repositories import nodes as nodes_repo


class ExternalAlertsIngestTest(unittest.TestCase):
    def test_ingest_dedupe_resolve_and_validation(self) -> None:
        settings = get_settings()
        saved = (settings.admin_token, settings.background_workers_enabled)
        settings.admin_token = "test-alerts-ingest-secret"
        settings.background_workers_enabled = False
        headers = {"Authorization": "Bearer test-alerts-ingest-secret"}

        try:
            with TestClient(app) as client:
                # 1. Unauthenticated request must be rejected
                unauth = client.post(
                    "/api/v1/alerts/ingest",
                    json={"subject": "UPS On Battery", "message": "Main power lost"},
                )
                self.assertEqual(unauth.status_code, 401)

                # 2. Invalid severity rejected
                bad = client.post(
                    "/api/v1/alerts/ingest",
                    headers=headers,
                    json={
                        "subject": "Bad severity",
                        "severity": "APOCALYPSE",
                        "message": "Nope",
                    },
                )
                self.assertEqual(bad.status_code, 422)

                # 3. Fire a CRITICAL UPS email alert
                resp = client.post(
                    "/api/v1/alerts/ingest",
                    headers=headers,
                    json={
                        "source": "email",
                        "type": "ups_power",
                        "subject": "APC Smart-UPS 1500 On Battery",
                        "severity": "CRITICAL",
                        "message": "Utility power failed on Rack 1.",
                        "sender": "ups@lab.local",
                    },
                )
                self.assertEqual(resp.status_code, 201, resp.text)
                body = resp.json()
                self.assertEqual(body["severity"], "CRITICAL")
                self.assertEqual(body["state"], "FIRING")
                self.assertEqual(body["node_id"], "external-email-default")
                alert_id = body["id"]

                # 4. Duplicate alert with same (node, type, subject) updates in place
                dup = client.post(
                    "/api/v1/alerts/ingest",
                    headers=headers,
                    json={
                        "source": "email",
                        "type": "ups_power",
                        "subject": "APC Smart-UPS 1500 On Battery",
                        "severity": "CRITICAL",
                        "message": "Battery at 65%.",
                        "sender": "ups@lab.local",
                    },
                )
                self.assertEqual(dup.status_code, 201)
                self.assertEqual(dup.json()["id"], alert_id)

                # 5. Active alerts list includes the ingested alert
                active = client.get("/api/v1/alerts", headers=headers)
                self.assertEqual(active.status_code, 200)
                matching = [a for a in active.json()["alerts"] if a["id"] == alert_id]
                self.assertEqual(len(matching), 1)
                self.assertIn("[From: ups@lab.local]", matching[0]["message"])

                # 6. Resolve the alert when recovery email arrives
                resolved = client.post(
                    "/api/v1/alerts/ingest",
                    headers=headers,
                    json={
                        "source": "email",
                        "type": "ups_power",
                        "subject": "APC Smart-UPS 1500 On Battery",
                        "severity": "INFO",
                        "message": "Utility power restored.",
                        "resolve": True,
                    },
                )
                self.assertEqual(resolved.status_code, 201)
                self.assertTrue(resolved.json()["resolved"])

                # 7. Resolved alert no longer appears in active alerts
                after = client.get("/api/v1/alerts", headers=headers)
                still_open = [a for a in after.json()["alerts"] if a["id"] == alert_id]
                self.assertEqual(still_open, [])
        finally:
            async def _cleanup() -> None:
                async with session_scope() as session:
                    node = await session.get(Node, "external-email-default")
                    if node is not None:
                        await nodes_repo.delete(session, node)

            asyncio.run(_cleanup())
            settings.admin_token, settings.background_workers_enabled = saved


if __name__ == "__main__":
    unittest.main()
