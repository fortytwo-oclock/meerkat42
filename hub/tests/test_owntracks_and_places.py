"""Tests OwnTracks iOS background GPS ingest, 1-tap .otrc setup, Place alerts, and breadcrumb trails."""
from __future__ import annotations

import asyncio
import base64
import unittest
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select

from hub.config import get_settings
from hub.db.session import session_scope
from hub.main import app
from hub.models import GeofenceZone, Node
from hub.repositories import nodes as nodes_repo


class OwnTracksAndPlacesTest(unittest.TestCase):
    def test_owntracks_setup_ingest_places_and_breadcrumbs(self) -> None:
        settings = get_settings()
        saved = (settings.admin_token, settings.background_workers_enabled)
        settings.admin_token = "root-owner-owntracks-test"
        settings.background_workers_enabled = False
        headers = {"Authorization": "Bearer root-owner-owntracks-test"}
        created_node_id: str | None = None

        try:
            with TestClient(app) as client:
                # 1. Reject unauthenticated / bogus OwnTracks requests
                r_unauth = client.post(
                    "/api/v1/location/owntracks",
                    json={"_type": "location", "lat": 37.7749, "lon": -122.4194},
                )
                self.assertEqual(r_unauth.status_code, 401)

                r_bad = client.post(
                    "/api/v1/location/owntracks?token=cpa_bogus_invalid_token",
                    json={"_type": "location", "lat": 37.7749, "lon": -122.4194},
                )
                self.assertEqual(r_bad.status_code, 401)

                # 2. Provision a person/iPhone tracker (1-tap .otrc setup)
                setup_res = client.post(
                    "/api/v1/location/setup",
                    headers=headers,
                    json={
                        "name": "Sarah's iPhone",
                        "circle": "Family",
                        "create_circle": True,
                        "tracker_id": "SI",
                        "platform": "ios",
                    },
                )
                self.assertEqual(setup_res.status_code, 200, setup_res.text)
                setup = setup_res.json()
                created_node_id = setup["node_id"]
                self.assertEqual(setup["hostname"], "Sarah's iPhone")
                self.assertEqual(setup["circle"], "family")
                self.assertEqual(setup["tracker_id"], "SI")
                self.assertEqual(setup["otrc_config"]["_type"], "configuration")
                self.assertEqual(setup["otrc_config"]["mode"], 3)
                self.assertIn(setup["token"], setup["owntracks_url"])

                # 3. Create a "Home" Place geofence directly in DB so arrival/departure alerts run
                async def _seed_place() -> None:
                    async with session_scope() as session:
                        from hub.repositories import tenants as tenants_repo

                        t = await tenants_repo.get_default_tenant(session)
                        session.add(
                            GeofenceZone(
                                tenant_id=t.id,
                                name="Home",
                                lat=37.7749,
                                lon=-122.4194,
                                radius_m=200.0,
                                alert_on_enter=True,
                                alert_on_exit=True,
                                severity="INFO",
                                enabled=True,
                            )
                        )
                        await session.commit()

                asyncio.run(_seed_place())

                # 4. Ingest OwnTracks location INSIDE "Home" via query token URL
                now_ts = int(datetime.now(timezone.utc).timestamp())
                r_in = client.post(
                    f"/api/v1/location/owntracks?token={setup['token']}&node_id={created_node_id}&platform=ios",
                    json={
                        "_type": "location",
                        "lat": 37.77492,
                        "lon": -122.41942,
                        "acc": 12,
                        "alt": 18,
                        "vel": 0,
                        "batt": 84,
                        "bs": 2,
                        "tid": "SI",
                        "tst": now_ts - 600,
                    },
                )
                self.assertEqual(r_in.status_code, 200)
                self.assertEqual(r_in.json(), [])

                # Verify custom hostname preserved, Place detected as "Home", battery & charging saved
                nodes = client.get("/api/v1/nodes", headers=headers).json()["nodes"]
                match = [n for n in nodes if n["node_id"] == created_node_id]
                self.assertEqual(len(match), 1)
                self.assertEqual(match[0]["hostname"], "Sarah's iPhone")
                self.assertEqual(match[0]["client_group"], "family")
                self.assertEqual(match[0]["battery_pct"], 84.0)
                self.assertTrue(match[0]["battery_charging"])
                self.assertEqual(match[0]["tracker_id"], "SI")
                self.assertEqual(match[0]["last_location"]["zone"], "Home")

                # 5. Ingest a second OwnTracks point OUTSIDE "Home" via HTTP Basic Auth (moving at 54 km/h = 15 m/s)
                basic = base64.b64encode(f"sarah:{setup['token']}".encode()).decode()
                r_out = client.post(
                    f"/api/v1/location/owntracks?node_id={created_node_id}&platform=ios",
                    headers={"Authorization": f"Basic {basic}"},
                    json={
                        "_type": "location",
                        "lat": 37.7890,
                        "lon": -122.4010,
                        "acc": 8,
                        "vel": 54,
                        "batt": 79,
                        "bs": 1,
                        "tid": "SI",
                        "tst": now_ts,
                    },
                )
                self.assertEqual(r_out.status_code, 200)
                self.assertEqual(r_out.json(), [])

                # 6. Check breadcrumb location history returns both ordered points
                hist_res = client.get(
                    f"/api/v1/location/history/{created_node_id}?hours=24",
                    headers=headers,
                )
                self.assertEqual(hist_res.status_code, 200)
                hist = hist_res.json()
                self.assertEqual(hist["total"], 2)
                self.assertEqual(hist["points"][0]["zone"], "Home")
                self.assertAlmostEqual(hist["points"][1]["speed_mps"], 15.0, places=1)
                self.assertEqual(hist["points"][1]["battery_pct"], 79.0)

                # 7. Verify GEOFENCE_EXIT alert fired when leaving Home
                alerts = client.get("/api/v1/alerts", headers=headers).json()["alerts"]
                exits = [
                    a
                    for a in alerts
                    if a["node_id"] == created_node_id and a["type"] == "GEOFENCE_EXIT"
                ]
                self.assertGreaterEqual(len(exits), 1)
        finally:
            async def _cleanup() -> None:
                async with session_scope() as session:
                    if created_node_id:
                        node = await session.get(Node, created_node_id)
                        if node is not None:
                            await nodes_repo.delete(session, node)
                    zones = (
                        await session.execute(
                            select(GeofenceZone).where(GeofenceZone.name == "Home")
                        )
                    ).scalars()
                    for z in zones:
                        await session.delete(z)
                    await session.commit()

            asyncio.run(_cleanup())
            settings.admin_token, settings.background_workers_enabled = saved

    def test_mobile_agent_checkin_heartbeat_and_location(self) -> None:
        settings = get_settings()
        saved = (settings.admin_token, settings.background_workers_enabled)
        settings.admin_token = "root-owner-checkin-test"
        settings.background_workers_enabled = False
        headers = {"Authorization": "Bearer root-owner-checkin-test"}
        created_node_id = "ios-bg-test-phone"
        try:
            with TestClient(app) as client:
                # Unauthorized check-in is rejected
                r_unauth = client.post(
                    "/api/v1/agent/checkin",
                    json={"node_id": created_node_id, "platform": "ios"},
                )
                self.assertEqual(r_unauth.status_code, 401)

                # Mint an agent enrollment token
                tok_res = client.post(
                    "/api/v1/agent-tokens",
                    headers=headers,
                    json={"name": "mobile-bg-test", "group_slug": "default"},
                )
                self.assertIn(tok_res.status_code, (200, 201), tok_res.text)
                enroll_token = tok_res.json()["token"]

                # 1. Battery-only screen-off heartbeat (no GPS)
                r_hb = client.post(
                    "/api/v1/agent/checkin",
                    headers={"Authorization": f"Bearer {enroll_token}"},
                    json={
                        "node_id": created_node_id,
                        "hostname": "Test iPhone",
                        "platform": "ios",
                        "device_class": "mobile",
                        "battery_pct": 84.0,
                        "charging": False,
                        "background_source": "ios-bg-refresh",
                    },
                )
                self.assertEqual(r_hb.status_code, 200, r_hb.text)
                self.assertTrue(r_hb.json()["ok"])

                # 2. Screen-off GPS + battery check-in
                r_loc = client.post(
                    "/api/v1/agent/checkin",
                    headers={"X-Auth-Token": enroll_token},
                    json={
                        "node_id": created_node_id,
                        "hostname": "Test iPhone",
                        "platform": "ios",
                        "device_class": "mobile",
                        "battery_pct": 83.0,
                        "charging": True,
                        "background_source": "ios-corelocation-bg",
                        "location": {
                            "lat": 37.7749,
                            "lon": -122.4194,
                            "accuracy_m": 12.0,
                            "source": "ios-corelocation-bg",
                        },
                    },
                )
                self.assertEqual(r_loc.status_code, 200, r_loc.text)

                nodes = client.get("/api/v1/nodes", headers=headers).json()["nodes"]
                match = [n for n in nodes if n["node_id"] == created_node_id]
                self.assertEqual(len(match), 1)
                self.assertEqual(match[0]["status"], "ONLINE")
                self.assertEqual(match[0]["battery_pct"], 83.0)
                self.assertTrue(match[0]["battery_charging"])
                self.assertAlmostEqual(match[0]["last_location"]["lat"], 37.7749, places=4)
        finally:
            async def _cleanup() -> None:
                async with session_scope() as session:
                    node = await session.get(Node, created_node_id)
                    if node is not None:
                        await nodes_repo.delete(session, node)
                    await session.commit()

            asyncio.run(_cleanup())
            settings.admin_token, settings.background_workers_enabled = saved


if __name__ == "__main__":
    unittest.main()

