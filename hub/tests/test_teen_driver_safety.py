"""End-to-end tests for Teen Driver Safety: School/Neighborhood Slow Zones,
OSM posted road speed limit checks, hard max speed cap, GPS glitch filtering,
cooldown dedup, and 7-day Driver Safety Score summaries.
"""
from __future__ import annotations

import secrets
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from hub.config import get_settings
from hub.main import app
from hub.services.driving_safety import RoadSpeedInfo, parse_osm_maxspeed_mph


class TeenDriverSafetyTest(unittest.TestCase):
    def test_parse_osm_maxspeed_units(self) -> None:
        self.assertEqual(parse_osm_maxspeed_mph("35 mph"), 35.0)
        self.assertEqual(parse_osm_maxspeed_mph("25 MPH"), 25.0)
        # Bare OSM numbers are km/h -> mph
        self.assertAlmostEqual(parse_osm_maxspeed_mph("50") or 0.0, 31.1, delta=0.2)
        self.assertIsNone(parse_osm_maxspeed_mph("none"))
        self.assertIsNone(parse_osm_maxspeed_mph(""))

    def test_slow_zone_osm_road_limit_hard_cap_and_safety_score(self) -> None:
        settings = get_settings()
        saved_bg = settings.background_workers_enabled
        settings.background_workers_enabled = False
        suffix = secrets.token_hex(4)

        def _register(client: TestClient, prefix: str, name: str) -> str:
            r = client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"{prefix}-{suffix}@example.com",
                    "password": "SuperSecurePassword123!",
                    "display_name": name,
                },
            )
            self.assertEqual(r.status_code, 201, r.text)
            return r.json()["token"]

        try:
            with TestClient(app) as client:
                parent_h = {"Authorization": f"Bearer {_register(client, 'parent', 'Mom Rivera')}"}
                teen_h = {"Authorization": f"Bearer {_register(client, 'teen', 'Liam Rivera')}"}

                # 1. Parent creates circle & teen joins free
                c_res = client.post(
                    "/api/v1/circles",
                    headers=parent_h,
                    json={"name": "Rivera Family", "display_name": "Mom"},
                )
                self.assertEqual(c_res.status_code, 201, c_res.text)
                circle_id = c_res.json()["circle"]["id"]
                invite_code = c_res.json()["circle"]["invite_code"]

                j_res = client.post(
                    "/api/v1/circles/join",
                    headers=teen_h,
                    json={"invite_code": invite_code, "display_name": "Liam"},
                )
                self.assertEqual(j_res.status_code, 200, j_res.text)
                teen_member_id = j_res.json()["circle"]["my_member_id"]
                teen_token = j_res.json()["checkin_token"]
                teen_node_id = j_res.json()["node_id"]
                teen_group = j_res.json()["client_group"]

                # 2. Teen cannot disable/modify their own Teen Driver Safety settings
                denied = client.patch(
                    f"/api/v1/circles/{circle_id}/members/{teen_member_id}/driver-safety",
                    headers=teen_h,
                    json={"teen_driver_enabled": False},
                )
                self.assertEqual(denied.status_code, 403)

                # 3. Parent enables Teen Driver Safety (70 mph hard cap, +10 mph road buffer)
                cfg = client.patch(
                    f"/api/v1/circles/{circle_id}/members/{teen_member_id}/driver-safety",
                    headers=parent_h,
                    json={
                        "teen_driver_enabled": True,
                        "max_speed_mph": 70,
                        "speed_over_limit_mph": 10,
                    },
                )
                self.assertEqual(cfg.status_code, 200, cfg.text)
                self.assertTrue(cfg.json()["member"]["teen_driver_enabled"])
                self.assertEqual(cfg.json()["member"]["max_speed_mph"], 70.0)

                # 4. Parent creates a School Slow Zone (20 mph limit)
                pl = client.post(
                    f"/api/v1/circles/{circle_id}/places",
                    headers=parent_h,
                    json={
                        "name": "Oakridge High School",
                        "lat": 37.7749,
                        "lon": -122.4194,
                        "radius_m": 300,
                        "max_speed_mph": 20,
                    },
                )
                self.assertEqual(pl.status_code, 201, pl.text)
                self.assertEqual(pl.json()["max_speed_mph"], 20.0)

                # 5. Teen drives 34 mph inside 20 mph School Slow Zone (+14 >= +10 buffer) -> ALERT!
                # 34 mph = 15.20 m/s
                bg1 = client.post(
                    "/api/v1/agent/checkin",
                    headers={"Authorization": f"Bearer {teen_token}"},
                    json={
                        "node_id": teen_node_id,
                        "hostname": "Liam",
                        "platform": "ios",
                        "client_group": teen_group,
                        "location": {
                            "lat": 37.77495,
                            "lon": -122.41935,
                            "accuracy_m": 10.0,
                            "speed_mps": 15.2,
                        },
                    },
                )
                self.assertEqual(bg1.status_code, 200, bg1.text)
                alert1 = bg1.json()["driving_alert"]
                self.assertIsNotNone(alert1)
                self.assertEqual(alert1["source"], "slow_zone")
                self.assertEqual(alert1["limit_mph"], 20.0)

                # 6. Outside Slow Zone, mock OSM road speed lookup = Main St (35 mph)
                # Teen drives 50 mph (22.35 m/s) -> +15 mph over 35 mph road limit -> ALERT!
                fake_road = RoadSpeedInfo(
                    road_name="Main St",
                    limit_mph=35.0,
                    source="osm_maxspeed",
                )
                with patch(
                    "hub.services.driving_safety.lookup_osm_road_speed",
                    new=AsyncMock(return_value=fake_road),
                ):
                    bg2 = client.post(
                        "/api/v1/agent/checkin",
                        headers={"Authorization": f"Bearer {teen_token}"},
                        json={
                            "node_id": teen_node_id,
                            "hostname": "Liam",
                            "platform": "ios",
                            "client_group": teen_group,
                            "location": {
                                "lat": 37.7900,
                                "lon": -122.4000,
                                "accuracy_m": 12.0,
                                "speed_mps": 22.35,
                            },
                        },
                    )
                    self.assertEqual(bg2.status_code, 200, bg2.text)
                    alert2 = bg2.json()["driving_alert"]
                    self.assertIsNotNone(alert2)
                    self.assertEqual(alert2["source"], "osm_maxspeed")
                    self.assertIn("Main St", alert2["road_or_zone"])

                    # Repeat ping on same road within cooldown -> suppressed (no spam)
                    bg_dup = client.post(
                        "/api/v1/agent/checkin",
                        headers={"Authorization": f"Bearer {teen_token}"},
                        json={
                            "node_id": teen_node_id,
                            "hostname": "Liam",
                            "platform": "ios",
                            "client_group": teen_group,
                            "location": {
                                "lat": 37.7902,
                                "lon": -122.4001,
                                "accuracy_m": 12.0,
                                "speed_mps": 22.8,
                            },
                        },
                    )
                    self.assertIsNone(bg_dup.json()["driving_alert"])

                # 7. Hard cap check when OSM returns None: 78 mph (34.87 m/s) > 70 mph cap -> ALERT!
                with patch(
                    "hub.services.driving_safety.lookup_osm_road_speed",
                    new=AsyncMock(return_value=None),
                ):
                    bg3 = client.post(
                        "/api/v1/agent/checkin",
                        headers={"Authorization": f"Bearer {teen_token}"},
                        json={
                            "node_id": teen_node_id,
                            "hostname": "Liam",
                            "platform": "ios",
                            "client_group": teen_group,
                            "location": {
                                "lat": 37.8100,
                                "lon": -122.3800,
                                "accuracy_m": 15.0,
                                "speed_mps": 34.87,
                            },
                        },
                    )
                    self.assertEqual(bg3.status_code, 200, bg3.text)
                    alert3 = bg3.json()["driving_alert"]
                    self.assertIsNotNone(alert3)
                    self.assertEqual(alert3["source"], "hard_cap")

                    # Noisy GPS fix (accuracy 120m) is safely ignored
                    bg_noisy = client.post(
                        "/api/v1/agent/checkin",
                        headers={"Authorization": f"Bearer {teen_token}"},
                        json={
                            "node_id": teen_node_id,
                            "hostname": "Liam",
                            "platform": "ios",
                            "client_group": teen_group,
                            "location": {
                                "lat": 37.8200,
                                "lon": -122.3700,
                                "accuracy_m": 120.0,
                                "speed_mps": 40.0,
                            },
                        },
                    )
                    self.assertIsNone(bg_noisy.json()["driving_alert"])

                # 8. Both parent and teen can view 7-day Driver Safety Score & incident list
                rep = client.get(
                    f"/api/v1/circles/{circle_id}/members/{teen_member_id}/driving?days=7",
                    headers=teen_h,
                )
                self.assertEqual(rep.status_code, 200, rep.text)
                summary = rep.json()
                self.assertEqual(summary["speeding_count"], 3)
                self.assertEqual(summary["safety_score"], 76)  # 100 - 3*8
                self.assertGreaterEqual(summary["top_speed_mph"], 77.0)
                self.assertEqual(len(summary["incidents"]), 3)
        finally:
            settings.background_workers_enabled = saved_bg


if __name__ == "__main__":
    unittest.main()
