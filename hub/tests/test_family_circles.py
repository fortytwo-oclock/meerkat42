"""End-to-end tests for 1-Payer Friends & Family Circles, 6-char invite codes,
free cross-tenant joins, Places geofencing, location breadcrumbs, privacy ghost mode,
mobile Clerk auth handoff (meerkatcircle://), and Stripe/Store Circle billing.
"""
from __future__ import annotations

import asyncio
import secrets
import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from hub.api.v1.billing import get_stripe_gateway
from hub.config import get_settings
from hub.db.session import session_scope
from hub.main import app
from hub.repositories import billing as billing_repo


class _FakeStripeGateway:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def create_checkout_session(self, **kwargs):
        self.calls.append(kwargs)
        return {
            "id": "cs_test_circle_123",
            "url": "https://checkout.stripe.com/c/pay/cs_test_circle_123",
        }


class FamilyCirclesTest(unittest.TestCase):
    def test_one_payer_circle_lifecycle_and_enforcement(self) -> None:
        settings = get_settings()
        saved = (
            settings.background_workers_enabled,
            settings.stripe_secret_key,
            settings.stripe_family_circle_product_id,
            settings.stripe_family_circle_monthly_price_id,
            settings.stripe_family_circle_yearly_price_id,
            settings.stripe_extended_circle_product_id,
            settings.stripe_extended_circle_monthly_price_id,
            settings.stripe_extended_circle_yearly_price_id,
            settings.clerk_issuer,
        )
        settings.background_workers_enabled = False
        settings.stripe_secret_key = "sk_test_circles"
        settings.stripe_family_circle_product_id = "prod_family_circle"
        settings.stripe_family_circle_monthly_price_id = "price_family_month"
        settings.stripe_family_circle_yearly_price_id = "price_family_year"
        settings.stripe_extended_circle_product_id = "prod_extended_circle"
        settings.stripe_extended_circle_monthly_price_id = "price_ext_month"
        settings.stripe_extended_circle_yearly_price_id = "price_ext_year"
        settings.clerk_issuer = "https://clerk.openmeerkat.com"

        fake_stripe = _FakeStripeGateway()
        app.dependency_overrides[get_stripe_gateway] = lambda: fake_stripe

        suffix = secrets.token_hex(4)

        def _register(client: TestClient, prefix: str, name: str) -> tuple[str, str]:
            r = client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"{prefix}-{suffix}@example.com",
                    "password": "SuperSecurePassword123!",
                    "display_name": name,
                    "workspace_name": f"{name} Space",
                },
            )
            self.assertEqual(r.status_code, 201, r.text)
            data = r.json()
            return data["token"], data["tenant"]["id"]

        try:
            with TestClient(app) as client:
                # 1. Public Circle plans verify exact pricing & limits
                plans_res = client.get("/api/v1/circles/plans")
                self.assertEqual(plans_res.status_code, 200, plans_res.text)
                plans_body = plans_res.json()
                self.assertEqual(plans_body["model"], "one_payer_everyone_else_free")
                by_tier = {p["tier"]: p for p in plans_body["plans"]}
                self.assertEqual(by_tier["family_circle"]["monthly_price_usd"], 4.99)
                self.assertEqual(by_tier["family_circle"]["yearly_price_usd"], 49.0)
                self.assertEqual(by_tier["family_circle"]["max_members"], 6)
                self.assertTrue(by_tier["family_circle"]["stripe_available"])
                self.assertEqual(by_tier["extended_circle"]["monthly_price_usd"], 8.99)
                self.assertEqual(by_tier["extended_circle"]["yearly_price_usd"], 89.0)
                self.assertEqual(by_tier["extended_circle"]["max_members"], 15)
                self.assertTrue(by_tier["extended_circle"]["stripe_available"])

                # 2. Store billing catalog filter for Circle app
                store_res = client.get("/api/v1/billing/store/catalog?app=circle")
                self.assertEqual(store_res.status_code, 200)
                store_body = store_res.json()
                self.assertEqual(store_body["bundle_id"], "com.openmeerkat.circle")
                self.assertEqual(len(store_body["plans"]), 2)
                self.assertEqual(
                    {p["tier"] for p in store_body["plans"]},
                    {"family_circle", "extended_circle"},
                )

                # 3. Mobile Clerk browser handoff supports meerkatcircle:// scheme
                start_res = client.post(
                    "/api/v1/auth/mobile/start",
                    json={"device_name": "iPhone 16", "platform": "ios", "app": "circle"},
                )
                self.assertEqual(start_res.status_code, 200, start_res.text)
                start_body = start_res.json()
                self.assertEqual(start_body["callback_scheme"], "meerkatcircle")
                self.assertIn("app=circle", start_body["auth_url"])

                # 4. Payer (Owner) creates a Circle and gets a 6-char invite code
                owner_tok, owner_tenant_id = _register(client, "owner", "Maya Rivera")
                owner_h = {"Authorization": f"Bearer {owner_tok}"}

                create_res = client.post(
                    "/api/v1/circles",
                    headers=owner_h,
                    json={"name": "Rivera Family", "display_name": "Maya Rivera", "platform": "ios"},
                )
                self.assertEqual(create_res.status_code, 201, create_res.text)
                created = create_res.json()
                circle_id = created["circle"]["id"]
                invite_code = created["circle"]["invite_code"]
                self.assertEqual(len(invite_code), 6)
                self.assertTrue(created["checkin_token"].startswith("cpa_"))
                self.assertEqual(created["circle"]["max_members"], 2)
                self.assertTrue(created["circle"]["is_payer"])

                # 5. Public safe invite preview (no PII/location leak)
                preview_res = client.get(f"/api/v1/circles/invite/{invite_code.lower()}")
                self.assertEqual(preview_res.status_code, 200, preview_res.text)
                preview = preview_res.json()
                self.assertEqual(preview["circle_name"], "Rivera Family")
                self.assertEqual(preview["organizer_name"], "Maya")
                self.assertTrue(preview["joins_free"])
                self.assertEqual(preview["seats_remaining"], 1)
                self.assertNotIn("email", preview)

                # 6. Friend B (separate tenant!) joins completely FREE via 6-char code
                member1_tok, _ = _register(client, "alex", "Alex Rivera")
                member1_h = {"Authorization": f"Bearer {member1_tok}"}

                join_res = client.post(
                    "/api/v1/circles/join",
                    headers=member1_h,
                    json={"invite_code": f"{invite_code[:3]}-{invite_code[3:]}", "display_name": "Alex", "platform": "android"},
                )
                self.assertEqual(join_res.status_code, 200, join_res.text)
                joined = join_res.json()
                self.assertTrue(joined["joined"])
                self.assertFalse(joined["already_member"])
                alex_checkin_token = joined["checkin_token"]
                alex_node_id = joined["node_id"]
                alex_group = joined["client_group"]
                alex_member_id = joined["circle"]["my_member_id"]
                self.assertFalse(joined["circle"]["is_payer"])
                self.assertEqual(joined["circle"]["member_count"], 2)

                # Friend B sees the shared circle when calling GET /api/v1/circles
                list_b = client.get("/api/v1/circles", headers=member1_h)
                self.assertEqual(list_b.status_code, 200)
                self.assertEqual(list_b.json()["total"], 1)
                self.assertEqual(list_b.json()["circles"][0]["id"], circle_id)

                # 7. Free preview enforces 2-person cap -> 3rd person blocked until organizer upgrades
                member2_tok, _ = _register(client, "sam", "Sam Rivera")
                member2_h = {"Authorization": f"Bearer {member2_tok}"}
                blocked = client.post(
                    "/api/v1/circles/join",
                    headers=member2_h,
                    json={"invite_code": invite_code, "display_name": "Sam"},
                )
                self.assertEqual(blocked.status_code, 403)
                self.assertIn("Family Circle", blocked.json()["detail"])

                # 8. Owner creates 1 Place geofence (Home), 2nd Place blocked on Free preview
                place1 = client.post(
                    f"/api/v1/circles/{circle_id}/places",
                    headers=owner_h,
                    json={
                        "name": "Home",
                        "lat": 37.7749,
                        "lon": -122.4194,
                        "radius_m": 250,
                        "alert_on_enter": True,
                        "alert_on_exit": True,
                    },
                )
                self.assertEqual(place1.status_code, 201, place1.text)
                place2_blocked = client.post(
                    f"/api/v1/circles/{circle_id}/places",
                    headers=owner_h,
                    json={"name": "School", "lat": 37.7850, "lon": -122.4094, "radius_m": 200},
                )
                self.assertEqual(place2_blocked.status_code, 403)

                # 9. Owner starts Stripe Checkout for Family Circle ($4.99/mo, 14-day trial)
                chk_res = client.post(
                    "/api/v1/circles/billing/checkout",
                    headers=owner_h,
                    json={"plan": "family_circle", "interval": "month", "circle_id": circle_id},
                )
                self.assertEqual(chk_res.status_code, 200, chk_res.text)
                self.assertTrue(chk_res.json()["url"].startswith("https://checkout.stripe.com/"))
                self.assertEqual(fake_stripe.calls[0]["price_id"], "price_family_month")
                self.assertEqual(fake_stripe.calls[0]["trial_period_days"], 14)

                # Simulate active Family Circle subscription for owner's tenant
                async def _activate_plan(product_id: str) -> None:
                    async with session_scope() as session:
                        await billing_repo.upsert_subscription(
                            session,
                            tenant_id=owner_tenant_id,
                            customer_id=f"cus_test_family_{suffix}",
                            subscription_id=f"sub_test_family_{suffix}",
                            product_id=product_id,
                            status="active",
                            customer_email=f"owner-{suffix}@example.com",
                            current_period_end=datetime.now(timezone.utc) + timedelta(days=30),
                            cancel_at_period_end=False,
                            event_created=int(datetime.now(timezone.utc).timestamp()),
                        )

                asyncio.run(_activate_plan("prod_family_circle"))

                # Now seat cap is 6 and unlimited Places work!
                join2 = client.post(
                    "/api/v1/circles/join",
                    headers=member2_h,
                    json={"invite_code": invite_code, "display_name": "Sam"},
                )
                self.assertEqual(join2.status_code, 200, join2.text)
                self.assertEqual(join2.json()["circle"]["max_members"], 6)
                self.assertEqual(join2.json()["circle"]["member_count"], 3)

                place2 = client.post(
                    f"/api/v1/circles/{circle_id}/places",
                    headers=owner_h,
                    json={"name": "School", "lat": 37.7850, "lon": -122.4094, "radius_m": 200},
                )
                self.assertEqual(place2.status_code, 201, place2.text)

                # 10. Alex checks in via screen-off /api/v1/agent/checkin inside "Home"
                bg_res = client.post(
                    "/api/v1/agent/checkin",
                    headers={"Authorization": f"Bearer {alex_checkin_token}"},
                    json={
                        "node_id": alex_node_id,
                        "hostname": "Alex",
                        "platform": "android",
                        "client_group": alex_group,
                        "battery_pct": 84.0,
                        "charging": False,
                        "location": {
                            "lat": 37.77492,
                            "lon": -122.41938,
                            "accuracy_m": 12.0,
                            "speed_mps": 0.0,
                        },
                    },
                )
                self.assertEqual(bg_res.status_code, 200, bg_res.text)
                self.assertEqual(bg_res.json()["zone"], "Home")

                # Second movement point outside Home -> records breadcrumb & place_exit event!
                bg_res2 = client.post(
                    "/api/v1/agent/checkin",
                    headers={"Authorization": f"Bearer {alex_checkin_token}"},
                    json={
                        "node_id": alex_node_id,
                        "hostname": "Alex",
                        "platform": "android",
                        "client_group": alex_group,
                        "battery_pct": 81.0,
                        "charging": False,
                        "location": {
                            "lat": 37.7810,
                            "lon": -122.4120,
                            "accuracy_m": 15.0,
                            "speed_mps": 11.2,
                        },
                    },
                )
                self.assertEqual(bg_res2.status_code, 200, bg_res2.text)
                self.assertIsNone(bg_res2.json()["zone"])

                # Owner sees Alex's live location, battery, breadcrumbs, and place_enter/place_exit feed!
                detail = client.get(f"/api/v1/circles/{circle_id}", headers=owner_h).json()
                alex_view = next(m for m in detail["members"] if m["id"] == alex_member_id)
                self.assertEqual(alex_view["battery_pct"], 81.0)
                self.assertIsNotNone(alex_view["location"])
                event_kinds = [e["kind"] for e in detail["recent_events"]]
                self.assertIn("place_enter", event_kinds)
                self.assertIn("place_exit", event_kinds)

                hist = client.get(
                    f"/api/v1/circles/{circle_id}/members/{alex_member_id}/history?hours=24",
                    headers=owner_h,
                )
                self.assertEqual(hist.status_code, 200)
                self.assertGreaterEqual(hist.json()["total"], 2)

                # 11. Privacy ghost mode: Alex pauses location sharing -> location & trail scrubbed
                pause_res = client.patch(
                    f"/api/v1/circles/{circle_id}/members/me",
                    headers=member1_h,
                    json={"sharing_enabled": False},
                )
                self.assertEqual(pause_res.status_code, 200)
                self.assertIsNone(pause_res.json()["member"]["location"])

                detail_paused = client.get(f"/api/v1/circles/{circle_id}", headers=owner_h).json()
                alex_paused = next(m for m in detail_paused["members"] if m["id"] == alex_member_id)
                self.assertFalse(alex_paused["sharing_enabled"])
                self.assertIsNone(alex_paused["location"])

                bg_paused = client.post(
                    "/api/v1/agent/checkin",
                    headers={"Authorization": f"Bearer {alex_checkin_token}"},
                    json={
                        "node_id": alex_node_id,
                        "platform": "android",
                        "client_group": alex_group,
                        "location": {"lat": 37.79, "lon": -122.40},
                    },
                )
                self.assertEqual(bg_paused.status_code, 200)
                self.assertTrue(bg_paused.json()["sharing_paused"])

                # 12. Rotate invite code -> old code invalid, new 6-char code works
                rot = client.post(f"/api/v1/circles/{circle_id}/invite/rotate", headers=owner_h)
                self.assertEqual(rot.status_code, 200)
                new_code = rot.json()["invite_code"]
                self.assertEqual(len(new_code), 6)
                self.assertNotEqual(new_code, invite_code)
                self.assertEqual(client.get(f"/api/v1/circles/invite/{invite_code}").status_code, 404)
                self.assertEqual(client.get(f"/api/v1/circles/invite/{new_code}").status_code, 200)

                # 13. Upgrade to Extended Circle raises cap to 15 people
                asyncio.run(_activate_plan("prod_extended_circle"))
                ext_detail = client.get(f"/api/v1/circles/{circle_id}", headers=owner_h).json()
                self.assertEqual(ext_detail["max_members"], 15)
                self.assertEqual(ext_detail["plan"]["tier"], "extended_circle")
                self.assertEqual(ext_detail["plan"]["history_hours"], 720)

                # 14. Removing/leaving revokes Alex's check-in token immediately
                leave = client.delete(
                    f"/api/v1/circles/{circle_id}/members/{alex_member_id}",
                    headers=member1_h,
                )
                self.assertEqual(leave.status_code, 200)
                revoked_chk = client.post(
                    "/api/v1/agent/checkin",
                    headers={"Authorization": f"Bearer {alex_checkin_token}"},
                    json={"node_id": alex_node_id, "platform": "android", "client_group": alex_group},
                )
                self.assertEqual(revoked_chk.status_code, 401)
        finally:
            app.dependency_overrides.pop(get_stripe_gateway, None)
            (
                settings.background_workers_enabled,
                settings.stripe_secret_key,
                settings.stripe_family_circle_product_id,
                settings.stripe_family_circle_monthly_price_id,
                settings.stripe_family_circle_yearly_price_id,
                settings.stripe_extended_circle_product_id,
                settings.stripe_extended_circle_monthly_price_id,
                settings.stripe_extended_circle_yearly_price_id,
                settings.clerk_issuer,
            ) = saved


if __name__ == "__main__":
    unittest.main()
