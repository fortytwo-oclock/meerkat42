"""End-to-end tests for Family Care (Low Battery, Night Wandering, Wellness, ICE Card) and Smartwatch Pairing."""
from __future__ import annotations

import secrets
import unittest

from fastapi.testclient import TestClient

from hub.main import create_app


class FamilyCareAndWatchesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app()
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)

    def _register(self, prefix: str, name: str) -> dict:
        suffix = secrets.token_hex(4)
        res = self.client.post(
            "/api/v1/auth/register",
            json={
                "email": f"{prefix}.{suffix}@example.com",
                "password": "Password123!",
                "display_name": name,
            },
        )
        self.assertEqual(res.status_code, 201, res.text)
        return res.json()

    def test_watch_pairing_checkin_family_care_and_ice(self) -> None:
        mom = self._register("momcare", "Sarah Mom")
        mom_hdr = {"Authorization": f"Bearer {mom['token']}"}

        grandma = self._register("grandma", "Grandma Rose")
        grandma_hdr = {"Authorization": f"Bearer {grandma['token']}"}

        # 1. Create Circle & have Grandma join free
        c_res = self.client.post(
            "/api/v1/circles",
            headers=mom_hdr,
            json={"name": "Rose Family", "display_name": "Sarah Mom"},
        )
        self.assertEqual(c_res.status_code, 201, c_res.text)
        circle = c_res.json()["circle"]
        circle_id = circle["id"]

        j_res = self.client.post(
            "/api/v1/circles/join",
            headers=grandma_hdr,
            json={"invite_code": circle["invite_code"], "display_name": "Grandma Rose"},
        )
        self.assertEqual(j_res.status_code, 200, j_res.text)
        grandma_member_id = j_res.json()["circle"]["my_member_id"]

        # 2. Configure Family Care Safety Rules + Private ICE Medical Card for Grandma
        care_res = self.client.patch(
            f"/api/v1/circles/{circle_id}/members/{grandma_member_id}/care-safety",
            headers=mom_hdr,
            json={
                "low_battery_alert_enabled": True,
                "low_battery_threshold": 20,
                "night_wander_enabled": True,
                "night_wander_start": "00:00",
                "night_wander_end": "23:59",
                "wellness_checkin_enabled": True,
                "wellness_cutoff_time": "00:01",
                "expected_place_name": "Home",
                "expected_by_time": "00:01",
            },
        )
        self.assertEqual(care_res.status_code, 200, care_res.text)
        self.assertTrue(care_res.json()["member"]["night_wander_enabled"])
        self.assertEqual(care_res.json()["member"]["low_battery_threshold"], 20)

        ice_res = self.client.patch(
            f"/api/v1/circles/{circle_id}/members/{grandma_member_id}/ice",
            headers=mom_hdr,
            json={
                "blood_type": "O+",
                "allergies": "Penicillin",
                "medications": "Lisinopril 10mg",
                "doctor_phone": "555-0199",
                "notes": "Wears Apple Watch on left wrist",
            },
        )
        self.assertEqual(ice_res.status_code, 200, ice_res.text)
        self.assertTrue(ice_res.json()["member"]["ice"]["has_info"])
        self.assertEqual(ice_res.json()["member"]["ice"]["blood_type"], "O+")

        # 3. Evaluate missed wellness + schedule before Grandma checks in
        chk = self.client.post(f"/api/v1/circles/{circle_id}/care/check", headers=mom_hdr)
        self.assertEqual(chk.status_code, 200, chk.text)
        kinds = {a["kind"] for a in chk.json()["alerts"]}
        self.assertIn("wellness_missed", kinds)
        self.assertIn("schedule_missed", kinds)

        # 4. Pair Grandma's Apple Watch with a 6-character Watch Code (no password!)
        code_res = self.client.post(
            f"/api/v1/circles/{circle_id}/members/{grandma_member_id}/watches/pair-code",
            headers=mom_hdr,
            json={"platform": "watchos", "label": "Grandma's Apple Watch"},
        )
        self.assertEqual(code_res.status_code, 200, code_res.text)
        watch_code = code_res.json()["code"]
        self.assertEqual(len(watch_code), 6)

        pair_res = self.client.post(
            "/api/v1/circles/watches/pair",
            json={"code": watch_code, "platform": "watchos"},
        )
        self.assertEqual(pair_res.status_code, 201, pair_res.text)
        watch_token = pair_res.json()["checkin_token"]
        watch_id = pair_res.json()["watch_id"]
        watch_hdr = {"Authorization": f"Bearer {watch_token}"}

        # 5. Create Home Place, then watch checks in at Home with low battery (12%) & HR 74
        p_res = self.client.post(
            f"/api/v1/circles/{circle_id}/places",
            headers=mom_hdr,
            json={"name": "Home", "lat": 37.7749, "lon": -122.4194, "radius_m": 150},
        )
        self.assertEqual(p_res.status_code, 201, p_res.text)

        wc1 = self.client.post(
            "/api/v1/circles/watches/checkin",
            headers=watch_hdr,
            json={
                "lat": 37.7749,
                "lon": -122.4194,
                "battery_pct": 12,
                "charging": False,
                "heart_rate_bpm": 74,
                "kind": "wellness_ok",
                "note": "Up and having tea!",
            },
        )
        self.assertEqual(wc1.status_code, 200, wc1.text)
        self.assertEqual(wc1.json()["zone"], "Home")
        self.assertIsNotNone(wc1.json()["battery_alert"])
        self.assertEqual(wc1.json()["battery_alert"]["battery_pct"], 12)

        # 6. Watch leaves Home during night window -> triggers night_wander alert
        wc2 = self.client.post(
            "/api/v1/circles/watches/checkin",
            headers=watch_hdr,
            json={
                "lat": 37.7850,
                "lon": -122.4300,
                "battery_pct": 11,
                "charging": False,
                "heart_rate_bpm": 92,
                "kind": "fall_alert",
                "note": "Hard fall detected on Apple Watch",
            },
        )
        self.assertEqual(wc2.status_code, 200, wc2.text)
        self.assertIsNotNone(wc2.json()["wander_alert"])
        self.assertIn("FALL DETECTED", wc2.json()["emergency_message"])

        # 7. Watch fetches family snapshot on the wrist (GET /circles/watches/me)
        me_res = self.client.get("/api/v1/circles/watches/me", headers=watch_hdr)
        self.assertEqual(me_res.status_code, 200, me_res.text)
        self.assertEqual(me_res.json()["circle"]["name"], "Rose Family")
        self.assertTrue(me_res.json()["me"]["wellness_checked_in_today"])
        self.assertEqual(len(me_res.json()["members"]), 2)

        # 8. Unpair watch revokes token immediately
        del_res = self.client.delete(
            f"/api/v1/circles/{circle_id}/watches/{watch_id}",
            headers=mom_hdr,
        )
        self.assertEqual(del_res.status_code, 200, del_res.text)
        revoked = self.client.get("/api/v1/circles/watches/me", headers=watch_hdr)
        self.assertEqual(revoked.status_code, 401)
