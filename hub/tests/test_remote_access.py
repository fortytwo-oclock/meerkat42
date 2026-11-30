"""Tests for multi-tenant MeshCentral Remote Access isolation, AES-GCM SSO, and add-on entitlement."""
from __future__ import annotations

import secrets
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from hub.config import get_settings
from hub.main import create_app
from hub.services.meshcentral import (
    build_install_commands,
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
        # Include MeshCentral's modified-base64 '@' and '$' characters to guarantee
        # they are NOT percent-encoded (%40 / %24), which MeshCentral's client-side
        # parseUriArgs() / isSafeString2() rejects by deleting gotonode.
        suffix = "TestNode@Suffix$12345"
        url = build_session_url(
            mesh_username="omk_abc123",
            mesh_node_id=f"node//{suffix}",
            mode="terminal",
            settings=settings,
        )
        self.assertTrue(url.startswith("https://remote.openmeerkat.com/?"))
        self.assertIn(f"node={suffix}", url)
        self.assertIn(f"gotonode={suffix}", url)
        self.assertNotIn("%40", url)
        self.assertNotIn("%24", url)
        self.assertIn("viewmode=12", url)
        self.assertIn("hide=29", url)

    def test_session_url_converts_96_char_hex_node_id(self) -> None:
        settings = get_settings().model_copy(
            update={
                "meshcentral_public_url": "https://remote.openmeerkat.com",
                "meshcentral_login_cookie_key": secrets.token_hex(80),
            }
        )
        raw_bytes = bytes([0xFB, 0xFB, 0xFF, 0xFF] + list(range(44)))
        hex_96 = raw_bytes.hex()
        url = build_session_url(
            mesh_username="omk_abc123",
            mesh_node_id=f"node//{hex_96}",
            mode="desktop",
            settings=settings,
        )
        self.assertNotIn(hex_96, url)
        self.assertIn("node=@$v$", url)
        self.assertIn("gotonode=@$v$", url)
        self.assertIn("viewmode=11", url)
        self.assertNotIn("%40", url)
        self.assertNotIn("%24", url)

    def test_install_commands_use_side_by_side_service_identity(self) -> None:
        settings = get_settings().model_copy(
            update={"meshcentral_public_url": "https://remote.openmeerkat.com"}
        )
        cmds = build_install_commands("a" * 64, settings)
        self.assertIn("--meshServiceName=openmeerkat-mesh", cmds["windows_ps1"])
        self.assertIn("--companyName=OpenMeerkat", cmds["windows_ps1"])
        self.assertIn("openmeerkat-mesh.exe", cmds["windows_ps1"])
        self.assertIn("unzip", cmds["macos_sh"])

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

                # 4. Seed a device in Tenant A with a legacy 96-char hex mesh_node_id label
                import asyncio
                from hub.db.session import session_scope
                from hub.repositories import nodes as nodes_repo
                from hub.services.meshcentral import normalize_mesh_node_suffix

                raw_node_bytes = bytes([0xFB, 0xFB, 0xFF, 0xFF] + list(range(44)))
                hex_node_id = raw_node_bytes.hex()
                canon_suffix = normalize_mesh_node_suffix(hex_node_id)
                canon_full_id = f"node//{canon_suffix}"
                test_node_id = f"win-box-{secrets.token_hex(4)}"

                async def _seed_node() -> None:
                    async with session_scope() as session:
                        n = await nodes_repo.upsert_handshake(
                            session,
                            tenant_id=tid_a,
                            node_id=test_node_id,
                            hostname="WORKSTATION-01",
                            arch="amd64",
                            client_group="default",
                            agent_version="2.1.0",
                            remote_ip="127.0.0.1",
                            device_class="workstation",
                            platform="windows",
                        )
                        n.labels = {"mesh_node_id": f"node//{hex_node_id}"}

                asyncio.run(_seed_node())

                # Verify desktop / terminal / files all reconcile hex -> canonical base64,
                # pass both node= and gotonode= without %40/%24 encoding, and report online.
                for mode, expected_vm in (("desktop", 11), ("terminal", 12), ("files", 13)):
                    fake_nodes_ws = AsyncMock(
                        return_value={
                            "list_nodes": {
                                "nodes": {
                                    f"mesh//{mesh_hex}": [
                                        {
                                            "_id": canon_full_id,
                                            "name": "WORKSTATION-01",
                                            "conn": 1,
                                        }
                                    ]
                                }
                            }
                        }
                    )
                    with patch("hub.services.meshcentral._mesh_ws_exchange", fake_nodes_ws):
                        sess_res = client.post(
                            f"/api/v1/remote-access/nodes/{test_node_id}/session",
                            headers=headers_a,
                            json={"mode": mode},
                        )
                    self.assertEqual(sess_res.status_code, 200, sess_res.text)
                    sbody = sess_res.json()
                    self.assertEqual(sbody["mesh_node_id"], canon_full_id)
                    self.assertTrue(sbody["online"])
                    self.assertIn(f"node={canon_suffix}", sbody["url"])
                    self.assertIn(f"gotonode={canon_suffix}", sbody["url"])
                    self.assertIn(f"viewmode={expected_vm}", sbody["url"])
                    self.assertNotIn("%40", sbody["url"])
                    self.assertNotIn("%24", sbody["url"])
                    self.assertIn("hide=5", sbody["popout_url"])

                # If the device is NOT in this tenant's MeshCentral group, return 409 instead of a black iframe
                fake_empty_ws = AsyncMock(
                    return_value={"list_nodes": {"nodes": {f"mesh//{mesh_hex}": []}}}
                )
                with patch("hub.services.meshcentral._mesh_ws_exchange", fake_empty_ws):
                    missing_res = client.post(
                        f"/api/v1/remote-access/nodes/{test_node_id}/session",
                        headers=headers_a,
                        json={"mode": "desktop"},
                    )
                self.assertEqual(missing_res.status_code, 409, missing_res.text)


if __name__ == "__main__":
    unittest.main()
