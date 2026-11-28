"""Cached, metered CARTO Basemaps commercial tile proxy and monthly UTC usage tracker.

Keeps `CARTO_BASEMAPS_API_KEY` strictly server-side, caches PNG tiles on disk for
7 days to multiply the 1,000,000/month free commercial limit by ~5x-10x, counts
exact upstream requests vs. cache hits per UTC calendar month (shared across Hub
replicas via Redis when configured), and enforces a hard cap before overage.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path as FPath, Response

from hub.config import get_settings
from hub.deps import Principal, authenticate

log = logging.getLogger("hub.map_tiles")
router = APIRouter()

ALLOWED_STYLES = frozenset({"voyager", "dark_all", "light_all"})
TILE_TTL_SECONDS = 7 * 24 * 3600  # 7 days
_USAGE_LOCK = threading.Lock()
_REDIS_CLIENT = None
_REDIS_INIT_DONE = False


def _utc_month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _get_redis():
    global _REDIS_CLIENT, _REDIS_INIT_DONE
    if _REDIS_INIT_DONE:
        return _REDIS_CLIENT
    _REDIS_INIT_DONE = True
    settings = get_settings()
    if not settings.redis_url.strip():
        return None
    try:
        import redis.asyncio as aioredis

        _REDIS_CLIENT = aioredis.from_url(settings.redis_url, decode_responses=True)
    except Exception as exc:
        log.warning("map_tiles: redis unavailable, falling back to local file meter: %s", exc)
        _REDIS_CLIENT = None
    return _REDIS_CLIENT


def _usage_file_path() -> Path:
    settings = get_settings()
    base = Path(settings.map_tile_cache_dir).parent
    return base / "map_tile_usage.json"


def _local_read_usage() -> dict[str, dict[str, int]]:
    path = _usage_file_path()
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _local_increment(month: str, field: str) -> int:
    path = _usage_file_path()
    with _USAGE_LOCK:
        data = _local_read_usage()
        bucket = data.setdefault(month, {"upstream": 0, "cache_hits": 0})
        bucket[field] = int(bucket.get(field, 0)) + 1
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, path)
        except Exception:
            pass
        return bucket[field]


async def _increment_counter(month: str, field: str) -> int:
    r = _get_redis()
    if r is not None:
        settings = get_settings()
        key = f"{settings.redis_prefix}:map_tiles:{month}:{field}"
        try:
            val = await r.incr(key)
            # Keep monthly counters for 18 months for historical trend visibility
            await r.expire(key, 18 * 31 * 86400)
            return int(val)
        except Exception as exc:
            log.warning("map_tiles: redis incr failed, falling back locally: %s", exc)
    return _local_increment(month, field)


async def _read_month_counters(month: str) -> tuple[int, int]:
    r = _get_redis()
    if r is not None:
        settings = get_settings()
        up_key = f"{settings.redis_prefix}:map_tiles:{month}:upstream"
        hit_key = f"{settings.redis_prefix}:map_tiles:{month}:cache_hits"
        try:
            up_raw, hit_raw = await r.mget(up_key, hit_key)
            return int(up_raw or 0), int(hit_raw or 0)
        except Exception:
            pass
    data = _local_read_usage()
    bucket = data.get(month, {})
    return int(bucket.get("upstream", 0)), int(bucket.get("cache_hits", 0))


async def _fetch_upstream_tile(url: str) -> tuple[int, bytes, str]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            url,
            headers={"User-Agent": "OpenMeerkat-Hub/2.0 (commercial-carto-proxy)"},
        )
        return resp.status_code, resp.content, resp.headers.get("content-type", "image/png")


@router.get("/map/usage")
async def get_map_tile_usage(
    _: Principal = Depends(authenticate),
) -> dict:
    """Return current UTC month CARTO Basemaps upstream usage, cache savings, and cap status."""
    settings = get_settings()
    month = _utc_month_key()
    upstream, cache_hits = await _read_month_counters(month)
    total = upstream + cache_hits
    limit = max(1, int(settings.carto_monthly_limit))
    hard_cap = max(1, int(settings.carto_monthly_hard_cap))
    pct_used = round((upstream / limit) * 100.0, 3)
    hit_ratio = round((cache_hits / total) * 100.0, 1) if total > 0 else 0.0

    if upstream >= hard_cap:
        status = "capped"
    elif pct_used >= 80.0:
        status = "warning"
    else:
        status = "ok"

    return {
        "provider": "CARTO Basemaps (Commercial Free Tier)",
        "key_configured": bool(settings.carto_basemaps_api_key.strip()),
        "month_utc": month,
        "upstream_requests": upstream,
        "cache_hits": cache_hits,
        "total_tiles_served": total,
        "cache_hit_ratio_pct": hit_ratio,
        "monthly_limit": limit,
        "hard_cap": hard_cap,
        "warning_threshold_pct": 80.0,
        "percent_used": pct_used,
        "status": status,
    }


@router.get("/map/tiles/{style}/{z}/{x}/{y}.png")
async def proxy_map_tile(
    style: str = FPath(...),
    z: int = FPath(..., ge=0, le=20),
    x: int = FPath(..., ge=0),
    y: int = FPath(..., ge=0),
) -> Response:
    """Serve cached & metered CARTO raster tiles without exposing the API key to browsers."""
    norm_style = style.strip().lower()
    if norm_style not in ALLOWED_STYLES:
        raise HTTPException(status_code=400, detail="Unsupported tile style")

    max_coord = (1 << z) - 1
    if x > max_coord or y > max_coord:
        raise HTTPException(status_code=400, detail="Tile coordinates out of range")

    settings = get_settings()
    month = _utc_month_key()
    cache_path = Path(settings.map_tile_cache_dir) / norm_style / str(z) / str(x) / f"{y}.png"

    # 1. Serve from local 7-day disk cache at 0 upstream CARTO quota cost
    try:
        if cache_path.exists():
            age = time.time() - cache_path.stat().st_mtime
            if age < TILE_TTL_SECONDS:
                data = cache_path.read_bytes()
                if data:
                    await _increment_counter(month, "cache_hits")
                    return Response(
                        content=data,
                        media_type="image/png",
                        headers={
                            "Cache-Control": "public, max-age=86400",
                            "X-Meerkat-Tile-Cache": "HIT",
                        },
                    )
    except Exception:
        pass

    # 2. Enforce monthly safety hard cap before calling CARTO upstream
    upstream_so_far, _ = await _read_month_counters(month)
    hard_cap = max(1, int(settings.carto_monthly_hard_cap))
    if upstream_so_far >= hard_cap:
        log.warning(
            "CARTO monthly hard cap reached (%d/%d) for %s; refusing upstream fetch",
            upstream_so_far,
            hard_cap,
            month,
        )
        raise HTTPException(
            status_code=429,
            detail="Monthly free map tile safety cap reached.",
        )

    api_key = settings.carto_basemaps_api_key.strip()
    if api_key:
        upstream_url = (
            f"https://basemaps.cartocdn.com/rastertiles/{norm_style}/{z}/{x}/{y}.png"
            f"?key={api_key}"
        )
    else:
        # Self-hosted fallback when no commercial CARTO key is configured
        upstream_url = f"https://basemaps.cartocdn.com/rastertiles/{norm_style}/{z}/{x}/{y}.png"

    try:
        status_code, content, content_type = await _fetch_upstream_tile(upstream_url)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Upstream map tile fetch failed: {exc}") from exc

    if status_code != 200 or not content:
        raise HTTPException(
            status_code=502 if status_code >= 500 else status_code,
            detail="Upstream map tile unavailable",
        )

    new_count = await _increment_counter(month, "upstream")
    limit = max(1, int(settings.carto_monthly_limit))
    if new_count == int(limit * 0.8):
        log.warning(
            "CARTO Basemaps usage reached 80%% of monthly free limit (%d / %d) for %s",
            new_count,
            limit,
            month,
        )

    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = cache_path.with_suffix(".tmp")
        tmp_path.write_bytes(content)
        os.replace(tmp_path, cache_path)
    except Exception:
        pass

    return Response(
        content=content,
        media_type=content_type.split(";")[0].strip() or "image/png",
        headers={
            "Cache-Control": "public, max-age=86400",
            "X-Meerkat-Tile-Cache": "MISS",
        },
    )
