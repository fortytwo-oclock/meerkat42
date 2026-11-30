"""Release manifest resolver & SHA-256 verification service for OTA agent updates.

Fetches the latest (or requested) OpenMeerkat GitHub Release, parses its
``SHA256SUMS`` manifest, and resolves the exact verified binary URL & digest
for any connected Linux, macOS, or Windows Go Edge Agent.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import time
from typing import Any

import httpx

from hub.config import Settings

_CACHE_TTL_SECONDS = 300.0
_MANIFEST_CACHE: dict[str, tuple[float, "ReleaseManifest"]] = {}

_SHA_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(\S+)$")
_SEMVER_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:[-+]([0-9A-Za-z.-]+))?")

_MOBILE_OR_NON_GO_MARKERS = ("android", "ios", "owntracks", "meerkat-circle", "mobile")


class AgentUpdateError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502):
        self.status_code = status_code
        super().__init__(message)


@dataclass(frozen=True)
class ReleaseManifest:
    version: str
    release_url: str
    published_at: str | None
    checksums: dict[str, str]
    asset_urls: dict[str, str]

    def resolve_artifact(self, platform: str | None, arch: str | None) -> dict[str, str] | None:
        target = normalize_target(platform, arch)
        if target is None:
            return None
        goos, goarch = target
        ext = ".exe" if goos == "windows" else ""
        candidates = [
            f"meerkat-agent-{goos}-{goarch}{ext}",
            f"control-plane-agent-{goos}-{goarch}{ext}",
        ]
        for fname in candidates:
            digest = self.checksums.get(fname)
            url = self.asset_urls.get(fname)
            if digest and url:
                return {
                    "version": self.version,
                    "filename": fname,
                    "download_url": url,
                    "sha256": digest,
                }
        return None


def clear_manifest_cache() -> None:
    _MANIFEST_CACHE.clear()


def normalize_target(platform: str | None, arch: str | None) -> tuple[str, str] | None:
    """Map node platform/os + arch to a Go release target `(goos, goarch)`."""
    p = (platform or "").strip().lower()
    if any(m in p for m in ("android", "ios", "iphone", "ipad")):
        return None
    if p in ("linux", "ubuntu", "debian", "rhel", "centos", "fedora", "alpine", "proxmox") or "linux" in p:
        goos = "linux"
    elif p in ("darwin", "macos", "osx", "mac") or "darwin" in p or "macos" in p:
        goos = "darwin"
    elif p in ("windows", "win32", "win64", "win") or "windows" in p:
        goos = "windows"
    else:
        return None

    a = (arch or "").strip().lower()
    if a in ("amd64", "x86_64", "x64"):
        goarch = "amd64"
    elif a in ("arm64", "aarch64"):
        goarch = "arm64"
    elif a in ("armv7", "armv7l", "armhf"):
        goarch = "armv7"
    elif a in ("armv6", "armv6l"):
        goarch = "armv6"
    elif a in ("386", "i386", "i686", "x86"):
        goarch = "386"
    else:
        return None

    return goos, goarch


def is_go_agent_eligible(
    platform: str | None, arch: str | None, agent_version: str | None
) -> bool:
    ver = (agent_version or "").strip().lower()
    if any(m in ver for m in _MOBILE_OR_NON_GO_MARKERS):
        return False
    return normalize_target(platform, arch) is not None


def parse_sha256sums(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        m = _SHA_LINE_RE.match(line)
        if m:
            out[m.group(2)] = m.group(1).lower()
    return out


def _version_tuple(raw: str | None) -> tuple[int, int, int, int, str] | None:
    if not raw:
        return None
    s = raw.strip().lstrip("vV")
    m = _SEMVER_RE.search(s)
    if not m:
        return None
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    pre = (m.group(4) or "").strip()
    # Clean release (no prerelease suffix, or open-core suffix treated as baseline) ranks higher than beta/rc
    is_final = 1 if (not pre or pre == "open-core") else 0
    return (major, minor, patch, is_final, pre)


def is_version_outdated(current_version: str | None, target_version: str) -> bool:
    cur = (current_version or "").strip()
    tgt = target_version.strip()
    if not cur:
        return True
    if cur.lstrip("vV") == tgt.lstrip("vV"):
        return False
    cur_t = _version_tuple(cur)
    tgt_t = _version_tuple(tgt)
    if cur_t is not None and tgt_t is not None:
        return cur_t < tgt_t
    return cur != tgt


async def fetch_release_manifest(
    settings: Settings,
    *,
    version: str | None = None,
    force_refresh: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ReleaseManifest:
    """Resolve release assets and SHA256SUMS from GitHub Releases (or custom base URL)."""
    repo = (settings.agent_update_repo or "fortytwo-oclock/meerkat42").strip()
    base_override = (settings.agent_update_base_url or "").strip().rstrip("/")
    tag_key = (version or "latest").strip()
    cache_key = f"{base_override or repo}:{tag_key}"

    now = time.monotonic()
    if not force_refresh and cache_key in _MANIFEST_CACHE:
        cached_at, manifest = _MANIFEST_CACHE[cache_key]
        if now - cached_at < _CACHE_TTL_SECONDS:
            return manifest

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "OpenMeerkat-Hub-Updater/1.0",
    }

    async with httpx.AsyncClient(
        timeout=20.0, follow_redirects=True, transport=transport
    ) as client:
        if base_override:
            # Self-hosted / first-party mirror hosting SHA256SUMS, optional VERSION, and binaries directly
            ver_label = tag_key
            if ver_label == "latest":
                try:
                    ver_resp = await client.get(f"{base_override}/VERSION", headers=headers)
                    if ver_resp.status_code == 200 and ver_resp.text.strip():
                        ver_label = ver_resp.text.strip().splitlines()[0].strip()
                except httpx.HTTPError:
                    pass
            sums_url = f"{base_override}/SHA256SUMS"
            try:
                sums_resp = await client.get(sums_url, headers=headers)
            except httpx.HTTPError as exc:
                raise AgentUpdateError(f"Failed to fetch {sums_url}: {exc}") from exc
            if sums_resp.status_code != 200:
                raise AgentUpdateError(
                    f"Mirror {sums_url} returned HTTP {sums_resp.status_code}"
                )
            checksums = parse_sha256sums(sums_resp.text)
            asset_urls = {fname: f"{base_override}/{fname}" for fname in checksums}
            manifest = ReleaseManifest(
                version=ver_label,
                release_url=base_override,
                published_at=None,
                checksums=checksums,
                asset_urls=asset_urls,
            )
            _MANIFEST_CACHE[cache_key] = (now, manifest)
            return manifest

        if tag_key == "latest":
            api_url = f"https://api.github.com/repos/{repo}/releases/latest"
        else:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", tag_key):
                raise AgentUpdateError("Invalid release version tag format")
            api_url = f"https://api.github.com/repos/{repo}/releases/tags/{tag_key}"

        try:
            rel_resp = await client.get(api_url, headers=headers)
        except httpx.HTTPError as exc:
            raise AgentUpdateError(f"Failed to query GitHub Releases: {exc}") from exc

        if rel_resp.status_code == 404:
            # Fallback to newest release (including pre-releases) when no non-prerelease exists yet
            if tag_key == "latest":
                try:
                    list_resp = await client.get(
                        f"https://api.github.com/repos/{repo}/releases?per_page=10",
                        headers=headers,
                    )
                except httpx.HTTPError as exc:
                    raise AgentUpdateError(f"Failed to list GitHub Releases: {exc}") from exc
                if list_resp.status_code == 200:
                    releases = list_resp.json()
                    chosen = next(
                        (
                            r
                            for r in releases
                            if isinstance(r, dict)
                            and any(
                                a.get("name") == "SHA256SUMS"
                                for a in (r.get("assets") or [])
                            )
                        ),
                        None,
                    )
                    if chosen is None and releases:
                        chosen = releases[0]
                    if chosen is not None:
                        rel_data: dict[str, Any] = chosen
                    else:
                        raise AgentUpdateError(
                            f"No agent releases found in {repo}.", status_code=404
                        )
                else:
                    raise AgentUpdateError(
                        f"No agent releases found in {repo} (HTTP {list_resp.status_code}).",
                        status_code=404,
                    )
            else:
                raise AgentUpdateError(
                    f"Release tag '{tag_key}' not found in {repo}.", status_code=404
                )
        elif rel_resp.status_code != 200:
            raise AgentUpdateError(
                f"GitHub Releases API returned HTTP {rel_resp.status_code}."
            )
        else:
            rel_data = rel_resp.json()

        release_tag = str(rel_data.get("tag_name") or tag_key).strip()
        release_url = str(
            rel_data.get("html_url") or f"https://github.com/{repo}/releases/tag/{release_tag}"
        )
        published_at = rel_data.get("published_at")

        asset_urls: dict[str, str] = {}
        sums_asset_url: str | None = None
        for asset in rel_data.get("assets") or []:
            name = str(asset.get("name") or "").strip()
            dl = str(asset.get("browser_download_url") or "").strip()
            if not name or not dl:
                continue
            asset_urls[name] = dl
            if name == "SHA256SUMS":
                sums_asset_url = dl

        checksums: dict[str, str] = {}
        if sums_asset_url:
            try:
                sums_resp = await client.get(sums_asset_url, headers=headers)
                if sums_resp.status_code == 200:
                    checksums = parse_sha256sums(sums_resp.text)
            except httpx.HTTPError as exc:
                raise AgentUpdateError(f"Failed to download SHA256SUMS: {exc}") from exc

        manifest = ReleaseManifest(
            version=release_tag,
            release_url=release_url,
            published_at=str(published_at) if published_at else None,
            checksums=checksums,
            asset_urls=asset_urls,
        )
        _MANIFEST_CACHE[cache_key] = (now, manifest)
        return manifest
