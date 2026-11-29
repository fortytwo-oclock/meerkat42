"""Tests for multi-tenant MeshCentral Remote Access isolation, AES-GCM SSO, and add-on entitlement."""
from __future__ import annotations

import secrets
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from hub.config import get_settings
from hub.main import create_app
from hub.services.meshcentral import (
    build_session_url,
    decode_login_token,
    encode_login_token,
    mesh_id_to_hex,
)


class MeshCentralRemoteAccessTest(unittest.TestCase):
    def test_aes256_gcm_login_token_roundtrip(self) -> None:
        key_hex = secrets.token_hex(80)  # 80 bytes = 160 hex chars (exact MeshCentral requirement)
        tok = encode_login_token("omk_tenant123", key_hex)
        self.assertNotIn("+", tok)
        self.assertNotIn("/", tok)
        decoded = decode_login_token(tok, key_hex)
        self.assertEqual(decoded["u"], "user//omk_tenant123")
        self.assertEqual(decoded["a"], 3)
        self.assertIsInstance(decoded["time"], int)

    def test_mesh_id_to_hex(self) -> None:
        sample_hex = "A1" * 32
        self.assertEqual(mesh_id_to_hex(f"mesh//{sample_hex}"), sample_hex)

    def test_session_url_uses_scoped_non_admin_user(self) -> None:
        settings = get_settings().model_copy(
            update={
                "meshcentral_public_url": "https://remote.openmeerkat.com",
                "meshcentral_login_cookie_key": secrets.token_hex(80),
            }
        )
        url = build_session_url(
            mesh_username="omk_abc123",
            mesh_node_id="node//TestNodeSuffix12345",
            mode="terminal",
            settings=settings,
        )
        self.assertTrue(url.startswith("https://remote.openmeerkat.com/?"))
        self.assertIn("gotonode=TestNodeSuffix12345", url)
        self.assertIn("viewmode=12", url)
        self.assertIn("hide=31", url)

    def test_tenant_isolation_and_addon_entitlement_enforcement(self) -> None:
        key_hex = secrets.token_hex(80)
        app = create_app()
        with TestClient(app) as client:
            # Register Tenant A (Community — NOT entitled) and Tenant B (Community — NOT entitled)
            reg_a = client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"tenant-a-{secrets.token_hex(4)}@example.com",
                    "password": "StrongPassword123!",
                    "workspace_name": "Tenant A",
                },
            )
            self.assertEqual(reg_a.status_code, 201, reg_a.text)
            tok_a = reg_a.json()["token"]
            tid_a = reg_a.json()["tenant"]["id"]

            reg_b = client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"tenant-b-{secrets.token_hex(4)}@example.com",
                    "password": "StrongPassword123!",
                    "workspace_name": "Tenant B",
                },
            )
            self.assertEqual(reg_b.status_code, 201, reg_b.text)
            tok_b = reg_b.json()["token"]

            headers_a = {"Authorization": f"Bearer {tok_a}"}
            headers_b = {"Authorization": f"Bearer {tok_b}"}
            admin_headers = {"Authorization": "Bearer test-root-admin-token"}

            patched_settings = get_settings().model_copy(
                update={
                    "admin_token": "test-root-admin-token",
                    "meshcentral_public_url": "https://remote.openmeerkat.com",
                    "meshcentral_internal_url": "http://meshcentral:4430",
                    "meshcentral_login_cookie_key": key_hex,
                    "meshcentral_admin_user": "omk_system",
                    "meshcentral_admin_pass": "test-pass",
                }
            )

            with (
                patch("hub.api.v1.remote_access.get_settings", return_value=patched_settings),
                patch("hub.deps.get_settings", return_value=patched_settings),
            ):
                # 1. Tenant A starts without entitlement -> status shows entitled=False, provision returns 402
                st = client.get("/api/v1/remote-access/status", headers=headers_a)
                self.assertEqual(st.status_code, 200, st.text)
                self.assertFalse(st.json()["entitled"])
                self.assertEqual(st.json()["addon"]["monthly_usd"], 15.0)

                denied = client.post("/api/v1/remote-access/provision", headers=headers_a)
                self.assertEqual(denied.status_code, 402)

                # 2. Platform admin enables Remote Access add-on for Tenant A ONLY
                grant = client.post(
                    f"/api/v1/platform-admin/tenants/{tid_a}/remote-access",
                    headers=admin_headers,
                    json={"enabled": True, "reason": "test addon"},
                )
                self.assertEqual(grant.status_code, 200, grant.text)
                self.assertTrue(grant.json()["remote_access_enabled"])

                # Tenant A is now entitled (source="addon"), Tenant B is STILL denied (402)
                st_a = client.get("/api/v1/remote-access/status", headers=headers_a)
                self.assertTrue(st_a.json()["entitled"])
                self.assertEqual(st_a.json()["source"], "addon")

                st_b = client.get("/api/v1/remote-access/status", headers=headers_b)
                self.assertFalse(st_b.json()["entitled"])

                # 3. Provisioning creates an isolated MeshCentral group + non-admin user strictly for Tenant A
                mesh_hex = "B2" * 32
                fake_ws = AsyncMock(
                    side_effect=[
                        {"list_meshes": {"meshes": []}},
                        {"create_mesh": {"meshid": f"mesh//{mesh_hex}"}},
                        {"add_user": {"result": "ok"}},
                        {"bind_user": {"result": "ok"}},
                    ]
                )
                with patch("hub.services.meshcentral._mesh_ws_exchange", fake_ws):
                    prov = client.post("/api/v1/remote-access/provision", headers=headers_a)
                self.assertEqual(prov.status_code, 200, prov.text)
                body = prov.json()
                self.assertEqual(body["mesh_group_id"], f"mesh//{mesh_hex}")
                self.assertEqual(body["mesh_group_hex"], mesh_hex)
                self.assertTrue(body["mesh_username"].startswith("omk_"))
                # Verify siteadmin=0 was enforced on adduser
                adduser_call = fake_ws.call_args_list[2].args[1][0]
                self.assertEqual(adduser_call["action"], "adduser")
                self.assertEqual(adduser_call["siteadmin"], 0)

                # Full integrated MeshCentral console SSO session mints tenant-scoped URL
                con_res = client.post(
                    "/api/v1/remote-access/console-session",
                    headers=headers_a,
                    json={"compact": True},
                )
                self.assertEqual(con_res.status_code, 200, con_res.text)
                con_body = con_res.json()
                self.assertIn("login=", con_body["url"])
                self.assertIn("hide=5", con_body["url"])
                self.assertNotIn("hide=", con_body["popout_url"])
                self.assertEqual(con_body["mesh_username"], body["mesh_username"])


if __name__ == "__main__":
    unittest.main()
