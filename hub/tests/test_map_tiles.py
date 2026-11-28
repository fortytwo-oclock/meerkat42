"""Unit tests for cached, metered CARTO Basemaps tile proxy & monthly UTC usage tracker."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from hub.api.v1 import map_tiles
from hub.config import get_settings
from hub.main import app


class MapTileProxyTest(unittest.TestCase):
    def test_proxy_caches_meters_and_enforces_hard_cap(self) -> None:
        settings = get_settings()
        saved = (
            settings.admin_token,
            settings.background_workers_enabled,
            settings.carto_basemaps_api_key,
            settings.carto_monthly_limit,
            settings.carto_monthly_hard_cap,
            settings.map_tile_cache_dir,
            settings.redis_url,
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            settings.admin_token = "root-map-test"
            settings.background_workers_enabled = False
            settings.carto_basemaps_api_key = "test_carto_key_123"
            settings.carto_monthly_limit = 100
            settings.carto_monthly_hard_cap = 2
            settings.map_tile_cache_dir = str(Path(tmpdir) / "tile_cache")
            settings.redis_url = ""
            map_tiles._REDIS_CLIENT = None
            map_tiles._REDIS_INIT_DONE = True

            fake_png = b"\x89PNG\r\n\x1a\nfake-tile-bytes"
            mock_fetch = AsyncMock(return_value=(200, fake_png, "image/png"))
            try:
                with patch.object(map_tiles, "_fetch_upstream_tile", mock_fetch):
                    with TestClient(app) as client:
                        # 1. First request -> upstream MISS (counts 1 upstream)
                        r1 = client.get("/api/v1/map/tiles/voyager/15/16046/12355.png")
                        self.assertEqual(r1.status_code, 200)
                        self.assertEqual(r1.content, fake_png)
                        self.assertEqual(r1.headers.get("X-Meerkat-Tile-Cache"), "MISS")
                        self.assertIn("?key=test_carto_key_123", mock_fetch.call_args[0][0])

                        # 2. Second request for SAME tile -> cache HIT (0 extra upstream!)
                        r2 = client.get("/api/v1/map/tiles/voyager/15/16046/12355.png")
                        self.assertEqual(r2.status_code, 200)
                        self.assertEqual(r2.headers.get("X-Meerkat-Tile-Cache"), "HIT")
                        self.assertEqual(mock_fetch.call_count, 1)

                        # 3. Different tile -> upstream MISS (counts 2 upstream, hits cap=2)
                        r3 = client.get("/api/v1/map/tiles/dark_all/15/16046/12356.png")
                        self.assertEqual(r3.status_code, 200)
                        self.assertEqual(r3.headers.get("X-Meerkat-Tile-Cache"), "MISS")

                        # 4. Third uncached tile -> blocked by hard_cap=2 (429)
                        r4 = client.get("/api/v1/map/tiles/dark_all/15/16046/12357.png")
                        self.assertEqual(r4.status_code, 429)

                        # 5. Usage endpoint reports exact counts & cache savings
                        u = client.get(
                            "/api/v1/map/usage",
                            headers={"Authorization": "Bearer root-map-test"},
                        )
                        self.assertEqual(u.status_code, 200, u.text)
                        body = u.json()
                        self.assertEqual(body["upstream_requests"], 2)
                        self.assertEqual(body["cache_hits"], 1)
                        self.assertEqual(body["total_tiles_served"], 3)
                        self.assertEqual(body["status"], "capped")
                        self.assertTrue(body["key_configured"])
            finally:
                (
                    settings.admin_token,
                    settings.background_workers_enabled,
                    settings.carto_basemaps_api_key,
                    settings.carto_monthly_limit,
                    settings.carto_monthly_hard_cap,
                    settings.map_tile_cache_dir,
                    settings.redis_url,
                ) = saved
                map_tiles._REDIS_INIT_DONE = False


if __name__ == "__main__":
    unittest.main()
