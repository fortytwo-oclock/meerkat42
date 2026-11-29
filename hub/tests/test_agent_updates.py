"""Tests for Over-the-Air (OTA) Agent Update Push system & SHA-256 policy verification."""
from __future__ import annotations

import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from hub.config import get_settings
from hub.db.session import SessionFactory
from hub.main import app
from hub.models import Node
from hub.remote.policy import CommandPolicyError, validate_command
from hub.repositories import groups as groups_repo
from hub.services.agent_updates import (
    ReleaseManifest,
    clear_manifest_cache,
    is_go_agent_eligible,
    is_version_outdated,
    normalize_target,
    parse_sha256sums,
)


class AgentUpdatesTest(unittest.TestCase):
    def test_policy_allowlist_and_strict_validation(self) -> None:
        good_sha = "a" * 64
        policy, norm = validate_command(
            "agent_update",
            {
                "version": "v2.2.0",
                "download_url": "https://github.com/fortytwo-oclock/meerkat42/releases/download/v2.2.0/meerkat-agent-linux-amd64",
                "sha256": good_sha.upper(),
            },
        )
        self.assertFalse(policy.destructive)
        self.assertEqual(norm["sha256"], good_sha)
        self.assertTrue(norm["restart"])

        with self.assertRaises(CommandPolicyError):
            validate_command(
                "agent_update",
                {
                    "version": "v2.2.0",
                    "download_url": "http://untrusted.example.com/agent",
                    "sha256": good_sha,
                },
            )
        with self.assertRaises(CommandPolicyError):
            validate_command(
                "agent_update",
                {
                    "version": "v2.2.0",
                    "download_url": "https://github.com/fortytwo-oclock/meerkat42/releases/download/v2.2.0/agent",
                    "sha256": "not-a-sha",
                },
            )

    def test_target_normalization_and_version_comparison(self) -> None:
        self.assertEqual(normalize_target("linux", "x86_64"), ("linux", "amd64"))
        self.assertEqual(normalize_target("Windows", "aarch64"), ("windows", "arm64"))
        self.assertEqual(normalize_target("darwin", "arm64"), ("darwin", "arm64"))
        self.assertIsNone(normalize_target("android", "arm64"))
        self.assertFalse(is_go_agent_eligible("linux", "amd64", "meerkat-circle"))
        self.assertTrue(is_go_agent_eligible("linux", "amd64", "2.0.0-open-core"))

        self.assertTrue(is_version_outdated("2.0.0-open-core", "v2.1.0"))
        self.assertFalse(is_version_outdated("v2.1.0", "v2.1.0"))
        self.assertFalse(is_version_outdated("2.1.0", "v2.1.0"))
        self.assertFalse(is_version_outdated("v2.2.0", "v2.1.0"))

        sums = parse_sha256sums(
            f"{'b' * 64}  meerkat-agent-linux-amd64\n{'c' * 64} *meerkat-agent-windows-amd64.exe\n"
        )
        self.assertEqual(sums["meerkat-agent-linux-amd64"], "b" * 64)
        self.assertEqual(sums["meerkat-agent-windows-amd64.exe"], "c" * 64)

    def test_latest_and_fleet_push_routes(self) -> None:
        clear_manifest_cache()
        settings = get_settings()
        saved = (
            settings.admin_token,
            settings.background_workers_enabled,
            settings.remote_commands_enabled,
        )
        settings.admin_token = "ota-test-admin-token"
        settings.background_workers_enabled = False
        settings.remote_commands_enabled = True

        linux_sha = "1" * 64
        win_sha = "2" * 64
        fake_manifest = ReleaseManifest(
            version="v2.2.0",
            release_url="https://github.com/fortytwo-oclock/meerkat42/releases/tag/v2.2.0",
            published_at="2026-11-29T20:00:00Z",
            checksums={
                "meerkat-agent-linux-amd64": linux_sha,
                "meerkat-agent-windows-amd64.exe": win_sha,
            },
            asset_urls={
                "meerkat-agent-linux-amd64": "https://github.com/fortytwo-oclock/meerkat42/releases/download/v2.2.0/meerkat-agent-linux-amd64",
                "meerkat-agent-windows-amd64.exe": "https://github.com/fortytwo-oclock/meerkat42/releases/download/v2.2.0/meerkat-agent-windows-amd64.exe",
            },
        )

        headers = {"Authorization": "Bearer ota-test-admin-token"}
        try:
            with patch(
                "hub.api.v1.agent_updates.fetch_release_manifest",
                new=AsyncMock(return_value=fake_manifest),
            ):
                with TestClient(app) as client:
                    # Seed 1 outdated Linux node, 1 up-to-date Windows node, 1 Android phone
                    async def _seed() -> None:
                        from sqlalchemy import select
                        from hub.models import Tenant

                        async with SessionFactory() as session:
                            tenant = (
                                await session.execute(select(Tenant).where(Tenant.slug == "default"))
                            ).scalar_one()
                            grp = await groups_repo.get_or_create(session, tenant.id, "default")
                            for nid, host, plat, arch, ver, st in [
                                ("ota-lin-1", "prod-linux-1", "linux", "amd64", "2.0.0-open-core", "online"),
                                ("ota-win-1", "desk-win-1", "windows", "amd64", "v2.2.0", "online"),
                                ("ota-mob-1", "pixel-9", "android", "arm64", "2.0.0-mobile-bg", "online"),
                            ]:
                                existing = await session.get(Node, nid)
                                if existing is None:
                                    session.add(
                                        Node(
                                            node_id=nid,
                                            group_id=grp.id,
                                            hostname=host,
                                            platform=plat,
                                            os=plat,
                                            arch=arch,
                                            agent_version=ver,
                                            status=st,
                                        )
                                    )
                            await session.commit()

                    asyncio.run(_seed())

                    latest_res = client.get("/api/v1/agent-updates/latest", headers=headers)
                    self.assertEqual(latest_res.status_code, 200, latest_res.text)
                    data = latest_res.json()
                    self.assertEqual(data["latest_version"], "v2.2.0")
                    self.assertTrue(data["has_checksums"])
                    by_id = {n["node_id"]: n for n in data["nodes"]}
                    self.assertTrue(by_id["ota-lin-1"]["outdated"])
                    self.assertTrue(by_id["ota-lin-1"]["eligible"])
                    self.assertFalse(by_id["ota-win-1"]["outdated"])
                    self.assertFalse(by_id["ota-mob-1"]["eligible"])

                    # Push to all outdated online nodes -> queues ONLY ota-lin-1
                    push_res = client.post(
                        "/api/v1/agent-updates/push",
                        headers=headers,
                        json={"only_outdated": True},
                    )
                    self.assertEqual(push_res.status_code, 202, push_res.text)
                    pushed = push_res.json()
                    queued_ids = {q["node_id"] for q in pushed["queued"]}
                    self.assertIn("ota-lin-1", queued_ids)
                    self.assertNotIn("ota-win-1", queued_ids)
                    self.assertNotIn("ota-mob-1", queued_ids)

                    # Single-node push to Windows works (force update even when up to date)
                    one_res = client.post(
                        "/api/v1/agent-updates/nodes/ota-win-1",
                        headers=headers,
                        json={},
                    )
                    self.assertEqual(one_res.status_code, 202, one_res.text)
                    self.assertEqual(one_res.json()["sha256"], win_sha)

                    # Mobile phone returns 422
                    mob_res = client.post(
                        "/api/v1/agent-updates/nodes/ota-mob-1",
                        headers=headers,
                        json={},
                    )
                    self.assertEqual(mob_res.status_code, 422)
        finally:
            async def _cleanup() -> None:
                from sqlalchemy import delete
                from hub.models import RemoteCommand

                async with SessionFactory() as session:
                    seeded_ids = ["ota-lin-1", "ota-win-1", "ota-mob-1"]
                    await session.execute(
                        delete(RemoteCommand).where(RemoteCommand.node_id.in_(seeded_ids))
                    )
                    await session.execute(delete(Node).where(Node.node_id.in_(seeded_ids)))
                    await session.commit()

            asyncio.run(_cleanup())
            (
                settings.admin_token,
                settings.background_workers_enabled,
                settings.remote_commands_enabled,
            ) = saved


if __name__ == "__main__":
    unittest.main()
