"""Tests for Phase 8: Action1 REST API v3.0 patch management client, Hub routes, RBAC, and MCP tools."""
from __future__ import annotations

import asyncio
import json
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from hub.config import get_settings
from hub.integrations.action1 import Action1Client, Action1Error
from hub.main import app


def _make_mock_action1_transport(recorded: list[dict]) -> httpx.MockTransport:
    """Build a deterministic httpx.MockTransport simulating Action1 API v3.0."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode()) if request.content else None
        recorded.append(
            {
                "method": request.method,
                "url": str(request.url),
                "path": request.url.path,
                "query": str(request.url.query),
                "auth": request.headers.get("authorization"),
                "body": body,
            }
        )

        path = request.url.path
        if request.method == "POST" and path.endswith("/oauth2/token"):
            if body and body.get("client_id") == "bad-id":
                return httpx.Response(401, json={"error": "invalid_client"})
            return httpx.Response(200, json={"access_token": "a1_test_jwt_token", "expires_in": 1800})

        if request.headers.get("authorization") != "Bearer a1_test_jwt_token":
            return httpx.Response(401, json={"error": "unauthorized"})

        if request.method == "GET" and path.endswith("/organizations"):
            return httpx.Response(200, json={"items": [{"id": "org-001", "name": "Acme Fleet"}]})

        if request.method == "GET" and "/endpoints/managed/" in path:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "ep-win-01",
                            "name": "WORKSTATION-01",
                            "status": "Connected",
                            "OS": "Windows 11 Pro",
                            "missing_critical_updates": 2,
                            "reboot_required": "No",
                        }
                    ]
                },
            )

        if request.method == "GET" and "/updates/" in path:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "upd-kb5044285",
                            "name": "2026-11 Cumulative Update for Windows 11",
                            "severity": "Critical",
                            "endpoints_missing": 2,
                        }
                    ]
                },
            )

        if request.method == "GET" and "/vulnerabilities/" in path:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "cve_id": "CVE-2026-12345",
                            "cvss_score": 9.8,
                            "severity": "Critical",
                            "affected_endpoints": 1,
                        }
                    ]
                },
            )

        if request.method == "GET" and "/endpoint_results" in path:
            return httpx.Response(
                200,
                json={"items": [{"endpoint_id": "ep-win-01", "status": "Succeeded"}]},
            )

        if request.method == "GET" and "/policies/instances/" in path:
            return httpx.Response(
                200,
                json={"items": [{"id": "pol-001", "name": "Weekly Patch Push", "status": "Completed"}]},
            )

        if request.method == "POST" and "/policies/instances/" in path:
            return httpx.Response(
                201,
                json={
                    "id": "pol-live-99",
                    "name": (body or {}).get("name"),
                    "status": "Scheduled",
                },
            )

        return httpx.Response(404, json={"error": f"unhandled route {request.method} {path}"})

    return httpx.MockTransport(handler)


class Action1ClientUnitTest(unittest.TestCase):
    def test_region_resolution_and_invalid_region(self) -> None:
        eu = Action1Client(client_id="id", client_secret="sec", region="Europe")
        self.assertEqual(eu.base_url, "https://app.eu.action1.com/api/3.0")

        na2 = Action1Client(client_id="id", client_secret="sec", region="NA-2")
        self.assertEqual(na2.base_url, "https://app.na-2.action1.com/api/3.0")

        with self.assertRaises(Action1Error) as ctx:
            Action1Client(client_id="id", client_secret="sec", region="Mars")
        self.assertEqual(ctx.exception.status_code, 400)

    def test_oauth_token_caching_and_queries(self) -> None:
        recorded: list[dict] = []
        client = Action1Client(
            client_id="api-client-1",
            client_secret="api-secret-1",
            region="NorthAmerica",
            transport=_make_mock_action1_transport(recorded),
        )

        async def _run() -> None:
            endpoints = await client.list_endpoints()
            updates = await client.list_missing_updates()
            vulns = await client.list_vulnerabilities(score="Critical")
            self.assertEqual(endpoints["org_id"], "org-001")
            self.assertEqual(endpoints["total"], 1)
            self.assertEqual(updates["items"][0]["id"], "upd-kb5044285")
            self.assertEqual(vulns["items"][0]["cve_id"], "CVE-2026-12345")

        asyncio.run(_run())

        oauth_calls = [r for r in recorded if r["path"].endswith("/oauth2/token")]
        self.assertEqual(len(oauth_calls), 1, "OAuth2 token should be cached across API requests")

    def test_deploy_updates_payload_structure(self) -> None:
        recorded: list[dict] = []
        client = Action1Client(
            client_id="api-client-1",
            client_secret="api-secret-1",
            region="NorthAmerica",
            default_org_id="org-default",
            transport=_make_mock_action1_transport(recorded),
        )

        async def _run() -> None:
            # 1. Default ALL targets, auto_reboot False
            res_all = await client.deploy_updates(name="Patch All Safety Check")
            self.assertEqual(res_all["org_id"], "org-default")
            self.assertEqual(res_all["scope"], "All")
            self.assertFalse(res_all["auto_reboot"])
            self.assertEqual(res_all["targets"], [{"id": "ALL", "type": "EndpointGroup"}])
            self.assertEqual(res_all["deployment"]["id"], "pol-live-99")

            # 2. Specific endpoints + group + auto_reboot True + specified packages
            res_spec = await client.deploy_updates(
                name="Urgent Patch Window",
                endpoint_ids=["ep-win-01"],
                group_ids=["grp-prod"],
                packages=[{"name": "Google Chrome"}],
                auto_reboot=True,
                reboot_timeout=300,
            )
            self.assertEqual(res_spec["scope"], "Specified")
            self.assertTrue(res_spec["auto_reboot"])

        asyncio.run(_run())

        posts = [r for r in recorded if r["method"] == "POST" and "/policies/instances/" in r["path"]]
        self.assertEqual(len(posts), 2)

        first_body = posts[0]["body"]
        self.assertEqual(first_body["actions"][0]["template_id"], "deploy_update")
        self.assertEqual(first_body["actions"][0]["params"]["reboot_options"]["auto_reboot"], "no")
        self.assertEqual(first_body["actions"][0]["params"]["scope"], "All")

        second_body = posts[1]["body"]
        self.assertEqual(
            second_body["endpoints"],
            [
                {"id": "ep-win-01", "type": "Endpoint"},
                {"id": "grp-prod", "type": "EndpointGroup"},
            ],
        )
        self.assertEqual(second_body["actions"][0]["params"]["reboot_options"]["auto_reboot"], "yes")
        self.assertEqual(second_body["actions"][0]["params"]["reboot_options"]["timeout"], 300)
        self.assertEqual(second_body["actions"][0]["params"]["packages"], [{"name": "Google Chrome"}])


class Action1ApiAndMcpTest(unittest.TestCase):
    def _mcp(self, client: TestClient, method: str, params: dict | None, headers: dict, req_id: int = 1):
        body: dict = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            body["params"] = params
        return client.post("/api/v1/mcp", json=body, headers=headers)

    def test_action1_rest_routes_rbac_audit_and_mcp_tools(self) -> None:
        settings = get_settings()
        saved = (
            settings.admin_token,
            settings.background_workers_enabled,
            settings.action1_client_id,
            settings.action1_client_secret,
            settings.action1_region,
            settings.action1_org_id,
        )
        settings.admin_token = "owner-secret-phase8"
        settings.background_workers_enabled = False
        settings.action1_client_id = ""
        settings.action1_client_secret = ""
        settings.action1_region = "NorthAmerica"
        settings.action1_org_id = ""
        owner_headers = {"Authorization": "Bearer owner-secret-phase8"}

        recorded: list[dict] = []
        mock_a1_client = Action1Client(
            client_id="api-client-1",
            client_secret="api-secret-1",
            region="NorthAmerica",
            default_org_id="org-001",
            transport=_make_mock_action1_transport(recorded),
        )
        token_id = None

        try:
            with TestClient(app) as client:
                # 1. Unconfigured status reports configured=False
                st_unconf = client.get("/api/v1/integrations/action1/status", headers=owner_headers)
                self.assertEqual(st_unconf.status_code, 200, st_unconf.text)
                self.assertFalse(st_unconf.json()["configured"])
                self.assertIn("NorthAmerica", st_unconf.json()["supported_regions"])

                # 2. Configure credentials & patch client factory with MockTransport-backed client
                settings.action1_client_id = "api-client-1"
                settings.action1_client_secret = "api-secret-1"
                settings.action1_org_id = "org-001"

                st_conf = client.get("/api/v1/integrations/action1/status", headers=owner_headers)
                self.assertEqual(st_conf.status_code, 200)
                self.assertTrue(st_conf.json()["configured"])
                self.assertEqual(st_conf.json()["default_org_id"], "org-001")

                # Create a viewer token to verify RBAC on both REST and MCP
                tok_res = client.post(
                    "/api/v1/tokens",
                    json={"name": "action1-viewer-p8", "role": "viewer"},
                    headers=owner_headers,
                )
                self.assertIn(tok_res.status_code, (200, 201), tok_res.text)
                token_id = tok_res.json().get("id")
                viewer_headers = {"Authorization": f"Bearer {tok_res.json()['token']}"}

                from hub.api.v1.action1 import get_action1_client

                app.dependency_overrides[get_action1_client] = lambda: mock_a1_client
                with patch("hub.api.v1.action1.get_action1_client", return_value=mock_a1_client):
                    # Read endpoints allowed for viewer & owner
                    ep_res = client.get("/api/v1/integrations/action1/endpoints", headers=viewer_headers)
                    self.assertEqual(ep_res.status_code, 200, ep_res.text)
                    self.assertEqual(ep_res.json()["total"], 1)

                    upd_res = client.get("/api/v1/integrations/action1/updates", headers=viewer_headers)
                    self.assertEqual(upd_res.status_code, 200, upd_res.text)
                    self.assertEqual(upd_res.json()["items"][0]["id"], "upd-kb5044285")

                    vuln_res = client.get(
                        "/api/v1/integrations/action1/vulnerabilities?score=Critical",
                        headers=viewer_headers,
                    )
                    self.assertEqual(vuln_res.status_code, 200, vuln_res.text)
                    self.assertEqual(vuln_res.json()["items"][0]["cve_id"], "CVE-2026-12345")

                    dep_list = client.get("/api/v1/integrations/action1/deployments", headers=viewer_headers)
                    self.assertEqual(dep_list.status_code, 200, dep_list.text)
                    self.assertEqual(dep_list.json()["items"][0]["id"], "pol-001")

                    dep_results = client.get(
                        "/api/v1/integrations/action1/deployments/pol-001/results",
                        headers=viewer_headers,
                    )
                    self.assertEqual(dep_results.status_code, 200, dep_results.text)
                    self.assertEqual(dep_results.json()["items"][0]["status"], "Succeeded")

                    # Viewer blocked from pushing updates via REST
                    viewer_push = client.post(
                        "/api/v1/integrations/action1/deploy-updates",
                        json={"name": "Unauthorized Push"},
                        headers=viewer_headers,
                    )
                    self.assertEqual(viewer_push.status_code, 403)

                    # Admin / Owner can push updates & creates an AuditEvent
                    owner_push = client.post(
                        "/api/v1/integrations/action1/deploy-updates",
                        json={
                            "name": "Phase 8 REST Update Push",
                            "endpoint_ids": ["ep-win-01"],
                            "auto_reboot": False,
                        },
                        headers=owner_headers,
                    )
                    self.assertEqual(owner_push.status_code, 202, owner_push.text)
                    self.assertTrue(owner_push.json()["ok"])
                    self.assertEqual(owner_push.json()["deployment"]["id"], "pol-live-99")

                    # MCP manifest + tools/list include all 3 Action1 tools
                    manifest = client.get("/api/v1/mcp/manifest")
                    self.assertEqual(manifest.status_code, 200)
                    for tool_name in (
                        "action1_list_updates",
                        "action1_list_vulnerabilities",
                        "action1_deploy_updates",
                    ):
                        self.assertIn(tool_name, manifest.json()["tools"])

                    tools_res = self._mcp(client, "tools/list", None, owner_headers)
                    tool_names = {t["name"] for t in tools_res.json()["result"]["tools"]}
                    self.assertIn("action1_list_updates", tool_names)
                    self.assertIn("action1_list_vulnerabilities", tool_names)
                    self.assertIn("action1_deploy_updates", tool_names)

                    # Viewer can call read-only MCP Action1 tools
                    mcp_upd = self._mcp(
                        client,
                        "tools/call",
                        {"name": "action1_list_updates", "arguments": {"limit": 20}},
                        viewer_headers,
                    )
                    self.assertFalse(mcp_upd.json()["result"]["isError"])
                    upd_payload = json.loads(mcp_upd.json()["result"]["content"][0]["text"])
                    self.assertEqual(upd_payload["updates"]["total"], 1)
                    self.assertEqual(upd_payload["endpoints"]["total"], 1)

                    mcp_vuln = self._mcp(
                        client,
                        "tools/call",
                        {"name": "action1_list_vulnerabilities", "arguments": {"score": "Critical"}},
                        viewer_headers,
                    )
                    self.assertFalse(mcp_vuln.json()["result"]["isError"])

                    # Viewer blocked from MCP action1_deploy_updates
                    mcp_viewer_push = self._mcp(
                        client,
                        "tools/call",
                        {"name": "action1_deploy_updates", "arguments": {"name": "Blocked AI Push"}},
                        viewer_headers,
                    )
                    self.assertTrue(mcp_viewer_push.json()["result"]["isError"])
                    self.assertIn("Forbidden", mcp_viewer_push.json()["result"]["content"][0]["text"])

                    # Owner succeeds via MCP action1_deploy_updates
                    mcp_owner_push = self._mcp(
                        client,
                        "tools/call",
                        {
                            "name": "action1_deploy_updates",
                            "arguments": {
                                "name": "Phase 8 AI Update Push",
                                "endpoint_ids": ["ep-win-01"],
                                "auto_reboot": False,
                            },
                        },
                        owner_headers,
                    )
                    self.assertFalse(mcp_owner_push.json()["result"]["isError"])
                    push_payload = json.loads(mcp_owner_push.json()["result"]["content"][0]["text"])
                    self.assertEqual(push_payload["deployment"]["id"], "pol-live-99")

                    # Audit log captured both REST and MCP Action1 deployments
                    audit_res = client.get("/api/v1/audit-events?limit=25", headers=owner_headers)
                    self.assertEqual(audit_res.status_code, 200, audit_res.text)
                    audit_rows = audit_res.json()
                    if isinstance(audit_rows, dict):
                        audit_rows = audit_rows.get("items") or audit_rows.get("events") or []
                    audit_actions = {row["action"] for row in audit_rows}
                    self.assertIn("action1.deploy_updates", audit_actions)
                    self.assertIn("mcp.action1.deploy_updates", audit_actions)

                    # Status exposes Action1's 200 free endpoints + signup URL
                    st_res = client.get("/api/v1/integrations/action1/status", headers=owner_headers)
                    self.assertEqual(st_res.status_code, 200, st_res.text)
                    st_data = st_res.json()
                    self.assertEqual(st_data["free_endpoints_included"], 200)
                    self.assertTrue(st_data["signup_url"].startswith("https://"))

                    # Generate ready-to-paste Action1 PowerShell script (mints scoped enrollment token)
                    script_res = client.post(
                        "/api/v1/integrations/action1/meerkat-script",
                        headers=owner_headers,
                        json={
                            "group_slug": "default",
                            "platform": "Windows",
                            "device_class": "workstation",
                            "token_expires_days": 14,
                            "include_meshagent": False,
                        },
                    )
                    self.assertEqual(script_res.status_code, 200, script_res.text)
                    sc = script_res.json()
                    self.assertEqual(sc["platform"], "Windows")
                    self.assertEqual(sc["language"], "PowerShell")
                    self.assertFalse(sc["includes_meshagent"])
                    self.assertIn("OpenMeerkatAgent", sc["script"])
                    self.assertIn("HKLM:\\SOFTWARE\\OpenMeerkat\\Agent", sc["script"])
                    self.assertIn("cpa_", sc["script"])

                    # Push OpenMeerkat Edge Agent via Action1 run_script API
                    push_agent_res = client.post(
                        "/api/v1/integrations/action1/deploy-meerkat-agent",
                        headers=owner_headers,
                        json={
                            "name": "Rollout Meerkat Client",
                            "group_slug": "default",
                            "platform": "Windows",
                            "device_class": "workstation",
                            "endpoint_ids": ["ep-win-01"],
                            "include_meshagent": False,
                        },
                    )
                    self.assertEqual(push_agent_res.status_code, 202, push_agent_res.text)
                    pa = push_agent_res.json()
                    self.assertTrue(pa["ok"])
                    self.assertEqual(pa["deployment"]["id"], "pol-live-99")
                    self.assertEqual(pa["platform"], "Windows")
                    self.assertEqual(pa["language"], "PowerShell")
                    self.assertEqual(pa["targets"], [{"id": "ep-win-01", "type": "Endpoint"}])

                    # Verify Action1 API received run_script policy payload
                    run_script_posts = [
                        r
                        for r in recorded
                        if r["method"] == "POST"
                        and "/policies/instances/" in r["path"]
                        and (r["body"] or {}).get("actions", [{}])[0].get("template_id") == "run_script"
                    ]
                    self.assertEqual(len(run_script_posts), 1)
                    action_params = run_script_posts[0]["body"]["actions"][0]["params"]
                    self.assertEqual(action_params["run_script_language"], "PowerShell")
                    self.assertEqual(action_params["platform"], "Windows")
                    self.assertIn("OpenMeerkatAgent", action_params["run_script_text"])

                    # Viewer is blocked from generating/pushing agent rollout scripts
                    viewer_script = client.post(
                        "/api/v1/integrations/action1/meerkat-script",
                        headers=viewer_headers,
                        json={"platform": "Windows"},
                    )
                    self.assertEqual(viewer_script.status_code, 403)

                if token_id:
                    client.delete(f"/api/v1/tokens/{token_id}", headers=owner_headers)
        finally:
            from hub.api.v1.action1 import get_action1_client

            app.dependency_overrides.pop(get_action1_client, None)
            (
                settings.admin_token,
                settings.background_workers_enabled,
                settings.action1_client_id,
                settings.action1_client_secret,
                settings.action1_region,
                settings.action1_org_id,
            ) = saved

    def test_build_meerkat_deploy_script_all_platforms(self) -> None:
        from hub.integrations.action1 import build_meerkat_deploy_script

        plat, lang, win = build_meerkat_deploy_script(
            platform="Windows",
            hub_ws_url="wss://app.openmeerkat.com/api/v1/agent/stream",
            enrollment_token="cpa_test_tok_123",
            group_slug="prod",
            device_class="server",
            mesh_public_url="https://remote.openmeerkat.com",
            mesh_group_hex="a" * 64,
        )
        self.assertEqual((plat, lang), ("Windows", "PowerShell"))
        self.assertIn("$HubUrl = 'wss://app.openmeerkat.com/api/v1/agent/stream'", win)
        self.assertIn("$AuthToken = 'cpa_test_tok_123'", win)
        self.assertIn("$MeshGroupHex = '" + ("a" * 64) + "'", win)
        self.assertIn("-fullinstall", win)
        self.assertIn("--meshServiceName=openmeerkat-mesh", win)
        self.assertIn("--companyName=OpenMeerkat", win)

        plat_l, lang_l, lin = build_meerkat_deploy_script(
            platform="Linux",
            hub_ws_url="wss://app.openmeerkat.com/api/v1/agent/stream",
            enrollment_token="cpa_linux_tok",
            group_slug="servers",
            device_class="server",
        )
        self.assertEqual((plat_l, lang_l), ("Linux", "Bash"))
        self.assertIn("https://meerkatnode.com/agent.sh", lin)
        self.assertIn("meerkat-agent service install", lin)
        self.assertNotIn("meshinstall.sh", lin)

        plat_m, lang_m, mac = build_meerkat_deploy_script(
            platform="macOS",
            hub_ws_url="wss://app.openmeerkat.com/api/v1/agent/stream",
            enrollment_token="cpa_mac_tok",
            group_slug="laptops",
        )
        self.assertEqual((plat_m, lang_m), ("macOS", "Bash"))
        self.assertIn("meerkat-agent-darwin-${BIN_ARCH}", mac)


if __name__ == "__main__":
    unittest.main()
