"""Official Action1 REST API v3.0 async client for patch management & remediation.

Follows Action1's OAuth 2.0 client_credentials flow (`POST /api/3.0/oauth2/token`)
and official v3.0 endpoints (`/organizations`, `/endpoints/managed/{org_id}`,
`/updates/{org_id}`, `/vulnerabilities/{org_id}`, `/policies/instances/{org_id}`).
"""
from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlencode

import httpx

ACTION1_REGIONS: dict[str, str] = {
    "NorthAmerica": "https://app.action1.com/api/3.0",
    "NorthAmerica-2": "https://app.na-2.action1.com/api/3.0",
    "NA-2": "https://app.na-2.action1.com/api/3.0",
    "Europe": "https://app.eu.action1.com/api/3.0",
    "UnitedKingdom": "https://app.uk.action1.com/api/3.0",
    "UK": "https://app.uk.action1.com/api/3.0",
    "Australia": "https://app.au.action1.com/api/3.0",
}

DEFAULT_REBOOT_MESSAGE = (
    "Your computer requires maintenance updates via OpenMeerkat / Action1 and will reboot soon. "
    "Please save your work."
)


class Action1Error(RuntimeError):
    def __init__(self, message: str, status_code: int = 502):
        self.status_code = status_code
        super().__init__(message)


class Action1Client:
    """Async Action1 API v3.0 client with in-memory OAuth2 Bearer token caching."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        region: str = "NorthAmerica",
        default_org_id: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.client_id = client_id.strip()
        self.client_secret = client_secret.strip()
        self.region = region.strip() or "NorthAmerica"
        self.default_org_id = default_org_id.strip()
        self.transport = transport

        base = ACTION1_REGIONS.get(self.region)
        if not base:
            raise Action1Error(
                f"Unsupported Action1 region '{self.region}'. "
                f"Expected one of: {', '.join(ACTION1_REGIONS)}",
                status_code=400,
            )
        self.base_url = base
        self._access_token: str | None = None
        self._token_expires_at: float = 0.0

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    async def _get_token(self) -> str:
        if not self.configured:
            raise Action1Error(
                "Action1 integration is not configured (set ACTION1_CLIENT_ID and ACTION1_CLIENT_SECRET).",
                status_code=503,
            )
        now = time.monotonic()
        if self._access_token and now < self._token_expires_at:
            return self._access_token

        try:
            async with httpx.AsyncClient(timeout=20.0, transport=self.transport) as client:
                resp = await client.post(
                    f"{self.base_url}/oauth2/token",
                    json={
                        "client_id": self.client_id,
                        "client_secret": self.client_secret,
                    },
                )
        except httpx.HTTPError as exc:
            raise Action1Error(f"Action1 OAuth2 request failed: {exc}", status_code=502) from exc

        if resp.status_code < 200 or resp.status_code >= 300:
            raise Action1Error(
                f"Action1 OAuth2 authentication failed (HTTP {resp.status_code}).",
                status_code=502 if resp.status_code >= 500 else 401,
            )

        data = resp.json()
        token = data.get("access_token")
        if not isinstance(token, str) or not token:
            raise Action1Error("Action1 OAuth2 response missing access_token.", status_code=502)

        expires_in = int(data.get("expires_in") or 1800)
        self._access_token = token
        self._token_expires_at = now + max(30, expires_in - 30)
        return token

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        token = await self._get_token()
        url = f"{self.base_url}{path}"
        if params:
            clean = {k: v for k, v in params.items() if v is not None and v != ""}
            if clean:
                url = f"{url}?{urlencode(clean)}"

        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=25.0, transport=self.transport) as client:
                resp = await client.request(method, url, headers=headers, json=json_body)
        except httpx.HTTPError as exc:
            raise Action1Error(f"Action1 API request failed: {exc}", status_code=502) from exc

        if resp.status_code < 200 or resp.status_code >= 300:
            detail = resp.text[:300]
            raise Action1Error(
                f"Action1 API {method} {path} returned HTTP {resp.status_code}: {detail}",
                status_code=502,
            )
        if not resp.content:
            return {}
        return resp.json()

    async def list_organizations(self) -> list[dict[str, Any]]:
        data = await self._request("GET", "/organizations")
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data["items"]
        return data if isinstance(data, list) else []

    async def resolve_org_id(self, org_id: str | None = None) -> str:
        chosen = (org_id or self.default_org_id).strip()
        if chosen:
            return chosen
        orgs = await self.list_organizations()
        if not orgs:
            raise Action1Error("No Action1 organizations found for these API credentials.", status_code=404)
        first_id = str(orgs[0].get("id") or "").strip()
        if not first_id:
            raise Action1Error("Action1 organization response did not include an id.", status_code=502)
        return first_id

    async def list_endpoints(
        self,
        org_id: str | None = None,
        *,
        status: str | None = None,
        reboot_required: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        oid = await self.resolve_org_id(org_id)
        data = await self._request(
            "GET",
            f"/endpoints/managed/{oid}",
            params={
                "status": status,
                "reboot_required": reboot_required,
                "limit": max(1, min(limit, 500)),
            },
        )
        items = data.get("items", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        return {"org_id": oid, "total": len(items), "items": items}

    async def list_endpoint_groups(self, org_id: str | None = None) -> dict[str, Any]:
        oid = await self.resolve_org_id(org_id)
        data = await self._request("GET", f"/endpoints/groups/{oid}")
        items = data.get("items", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        return {"org_id": oid, "total": len(items), "items": items}

    async def list_missing_updates(
        self, org_id: str | None = None, *, limit: int = 100
    ) -> dict[str, Any]:
        oid = await self.resolve_org_id(org_id)
        data = await self._request(
            "GET",
            f"/updates/{oid}",
            params={"limit": max(1, min(limit, 500))},
        )
        items = data.get("items", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        return {"org_id": oid, "total": len(items), "items": items}

    async def list_vulnerabilities(
        self,
        org_id: str | None = None,
        *,
        score: str | None = "Critical",
        limit: int = 100,
    ) -> dict[str, Any]:
        oid = await self.resolve_org_id(org_id)
        params: dict[str, Any] = {"limit": max(1, min(limit, 500))}
        if score and score.lower() != "all":
            params["score"] = score
        data = await self._request("GET", f"/vulnerabilities/{oid}", params=params)
        items = data.get("items", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        return {"org_id": oid, "total": len(items), "items": items}

    async def list_deployments(
        self, org_id: str | None = None, *, limit: int = 50
    ) -> dict[str, Any]:
        oid = await self.resolve_org_id(org_id)
        data = await self._request(
            "GET",
            f"/policies/instances/{oid}",
            params={"limit": max(1, min(limit, 200))},
        )
        items = data.get("items", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        return {"org_id": oid, "total": len(items), "items": items}

    async def get_deployment_results(
        self, policy_id: str, org_id: str | None = None
    ) -> dict[str, Any]:
        oid = await self.resolve_org_id(org_id)
        data = await self._request(
            "GET", f"/policies/instances/{oid}/{policy_id}/endpoint_results"
        )
        items = data.get("items", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        return {"org_id": oid, "policy_id": policy_id, "total": len(items), "items": items}

    async def deploy_updates(
        self,
        *,
        org_id: str | None = None,
        name: str = "OpenMeerkat On-Demand Update Push",
        endpoint_ids: list[str] | None = None,
        group_ids: list[str] | None = None,
        packages: list[dict[str, Any]] | None = None,
        auto_reboot: bool = False,
        reboot_timeout: int = 240,
        reboot_message: str = DEFAULT_REBOOT_MESSAGE,
        retry_minutes: int = 1440,
    ) -> dict[str, Any]:
        """Create an on-demand Action1 `deploy_update` policy instance to push updates."""
        oid = await self.resolve_org_id(org_id)

        targets: list[dict[str, str]] = []
        for eid in endpoint_ids or []:
            clean = eid.strip()
            if clean:
                targets.append({"id": clean, "type": "Endpoint"})
        for gid in group_ids or []:
            clean = gid.strip()
            if clean:
                targets.append({"id": clean, "type": "EndpointGroup"})
        if not targets:
            targets = [{"id": "ALL", "type": "EndpointGroup"}]

        use_specified = bool(packages)
        action_params: dict[str, Any] = {
            "display_summary": name[:200],
            "update_approval": "manual",
            "automatic_approval_delay_days": 0,
            "scope": "Specified" if use_specified else "All",
            "reboot_options": {
                "auto_reboot": "yes" if auto_reboot else "no",
                "show_message": "yes" if auto_reboot else "no",
                "message_text": reboot_message[:400],
                "timeout": max(30, min(int(reboot_timeout), 3600)),
            },
        }
        if use_specified:
            action_params["packages"] = packages

        payload = {
            "name": name[:200],
            "retry_minutes": str(max(15, min(int(retry_minutes), 10080))),
            "endpoints": targets,
            "actions": [
                {
                    "name": "Deploy Update",
                    "template_id": "deploy_update",
                    "params": action_params,
                }
            ],
        }
        created = await self._request("POST", f"/policies/instances/{oid}", json_body=payload)
        return {
            "org_id": oid,
            "targets": targets,
            "auto_reboot": auto_reboot,
            "scope": action_params["scope"],
            "deployment": created,
        }

    async def run_script(
        self,
        *,
        org_id: str | None = None,
        name: str = "Deploy OpenMeerkat Edge Agent",
        script_text: str,
        platform: str = "Windows",
        endpoint_ids: list[str] | None = None,
        group_ids: list[str] | None = None,
        retry_minutes: int = 1440,
    ) -> dict[str, Any]:
        """Create an on-demand Action1 `run_script` policy instance."""
        oid = await self.resolve_org_id(org_id)
        norm_platform = _normalize_platform(platform)
        script_language = "PowerShell" if norm_platform == "Windows" else "Bash"

        targets: list[dict[str, str]] = []
        for eid in endpoint_ids or []:
            clean = eid.strip()
            if clean:
                targets.append({"id": clean, "type": "Endpoint"})
        for gid in group_ids or []:
            clean = gid.strip()
            if clean:
                targets.append({"id": clean, "type": "EndpointGroup"})
        if not targets:
            targets = [{"id": "ALL", "type": "EndpointGroup"}]

        payload = {
            "name": name[:200],
            "retry_minutes": str(max(15, min(int(retry_minutes), 10080))),
            "endpoints": targets,
            "actions": [
                {
                    "name": "Run PowerShell" if norm_platform == "Windows" else "Run Bash",
                    "template_id": "run_script",
                    "params": {
                        "display_summary": name[:200],
                        "condition_script_text": "",
                        "condition_script_language": script_language,
                        "run_script_params": [],
                        "run_script_text": script_text,
                        "run_script_language": script_language,
                        "reboot_exit_codes": "365",
                        "reboot_options": {
                            "auto_reboot": "no",
                            "show_message": "no",
                            "message_text": "",
                            "timeout": 240,
                        },
                        "platform": norm_platform,
                    },
                }
            ],
        }
        created = await self._request("POST", f"/policies/instances/{oid}", json_body=payload)
        return {
            "org_id": oid,
            "targets": targets,
            "platform": norm_platform,
            "language": script_language,
            "deployment": created,
        }


ACTION1_FREE_ENDPOINTS = 200
DEFAULT_AGENT_RELEASE_BASE = (
    "https://github.com/fortytwo-oclock/meerkat42/releases/latest/download"
)
DEFAULT_LINUX_INSTALLER_URL = "https://meerkatnode.com/agent.sh"


def _normalize_platform(platform: str) -> str:
    low = (platform or "Windows").strip().lower()
    if low in ("windows", "win", "win32", "win64"):
        return "Windows"
    if low in ("linux", "ubuntu", "debian", "rhel"):
        return "Linux"
    if low in ("macos", "darwin", "mac", "osx"):
        return "macOS"
    raise Action1Error(
        f"Unsupported deployment platform '{platform}'. Choose Windows, Linux, or macOS.",
        status_code=422,
    )


def _ps_single_quote(value: str) -> str:
    return value.replace("\r", "").replace("\n", "").replace("'", "''")


def _sh_single_quote(value: str) -> str:
    return "'" + value.replace("\r", "").replace("\n", "").replace("'", "'\"'\"'") + "'"


def build_meerkat_deploy_script(
    *,
    platform: str,
    hub_ws_url: str,
    enrollment_token: str,
    group_slug: str = "default",
    device_class: str = "workstation",
    release_base_url: str = DEFAULT_AGENT_RELEASE_BASE,
    mesh_public_url: str | None = None,
    mesh_group_hex: str | None = None,
) -> tuple[str, str, str]:
    """Build an idempotent Action1 deployment script for the OpenMeerkat Edge Agent.

    Returns ``(normalized_platform, script_language, script_text)``.
    Optionally appends tenant-isolated MeshAgent installation when both
    ``mesh_public_url`` and ``mesh_group_hex`` are supplied.
    """
    norm_platform = _normalize_platform(platform)
    safe_group = (group_slug or "default").strip() or "default"
    safe_class = "server" if (device_class or "").strip().lower() == "server" else "workstation"
    base = release_base_url.rstrip("/")
    include_mesh = bool(mesh_public_url and mesh_group_hex)

    if norm_platform == "Windows":
        ps_hub = _ps_single_quote(hub_ws_url)
        ps_tok = _ps_single_quote(enrollment_token)
        ps_grp = _ps_single_quote(safe_group)
        ps_cls = _ps_single_quote(safe_class)
        ps_base = _ps_single_quote(base)

        lines = [
            "# OpenMeerkat Edge Agent Deployment Script for Action1 (Windows)",
            "$ErrorActionPreference = 'Stop'",
            "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12",
            "",
            f"$HubUrl = '{ps_hub}'",
            f"$AuthToken = '{ps_tok}'",
            f"$ClientGroup = '{ps_grp}'",
            f"$DeviceClass = '{ps_cls}'",
            "$InstallDir = 'C:\\Program Files\\OpenMeerkat'",
            "$BinPath = Join-Path $InstallDir 'meerkat-agent.exe'",
            "$ServiceName = 'OpenMeerkatAgent'",
            "",
            "$Arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'arm64' } else { 'amd64' }",
            f"$DownloadUrl = '{ps_base}/meerkat-agent-windows-' + $Arch + '.exe'",
            "",
            "New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null",
            "",
            "$existingSvc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue",
            "if ($existingSvc -and $existingSvc.Status -ne 'Stopped') {",
            "    Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue",
            "    Start-Sleep -Seconds 2",
            "}",
            "",
            "Invoke-WebRequest -UseBasicParsing -Uri $DownloadUrl -OutFile $BinPath",
            "",
            "$RegPath = 'HKLM:\\SOFTWARE\\OpenMeerkat\\Agent'",
            "New-Item -Path $RegPath -Force | Out-Null",
            "Set-ItemProperty -Path $RegPath -Name 'HubURL' -Value $HubUrl",
            "Set-ItemProperty -Path $RegPath -Name 'AuthToken' -Value $AuthToken",
            "Set-ItemProperty -Path $RegPath -Name 'ClientGroup' -Value $ClientGroup",
            "Set-ItemProperty -Path $RegPath -Name 'DeviceClass' -Value $DeviceClass",
            "",
            "if (-not $existingSvc) {",
            "    New-Service -Name $ServiceName -BinaryPathName \"`\"$BinPath`\"\" -DisplayName 'OpenMeerkat Edge Agent' -StartupType Automatic | Out-Null",
            "} else {",
            "    & sc.exe config $ServiceName binPath= \"`\"$BinPath`\"\" start= auto | Out-Null",
            "}",
            "& sc.exe failure $ServiceName reset= 86400 actions= restart/5000/restart/10000/restart/30000 | Out-Null",
            "Start-Service -Name $ServiceName",
            "Write-Output \"OpenMeerkat Edge Agent installed and started ($Arch).\"",
        ]
        if include_mesh:
            ps_mesh_url = _ps_single_quote(mesh_public_url.rstrip("/"))  # type: ignore[union-attr]
            ps_mesh_hex = _ps_single_quote(mesh_group_hex)  # type: ignore[arg-type]
            lines.extend(
                [
                    "",
                    "# Optional: Install tenant-isolated OpenMeerkat Remote Access (side-by-side MeshAgent)",
                    f"$MeshServer = '{ps_mesh_url}'",
                    f"$MeshGroupHex = '{ps_mesh_hex}'",
                    "$MeshAgentId = if ($Arch -eq 'arm64') { 43 } else { 4 }",
                    "$MeshTmp = Join-Path $env:TEMP 'omk-meshagent'",
                    "New-Item -ItemType Directory -Force -Path $MeshTmp | Out-Null",
                    "Invoke-WebRequest -UseBasicParsing -Uri \"$MeshServer/meshagents?id=$MeshAgentId\" -OutFile (Join-Path $MeshTmp 'openmeerkat-mesh.exe')",
                    "Invoke-WebRequest -UseBasicParsing -Uri \"$MeshServer/meshsettings?id=$MeshGroupHex\" -OutFile (Join-Path $MeshTmp 'openmeerkat-mesh.msh')",
                    "& (Join-Path $MeshTmp 'openmeerkat-mesh.exe') -fullinstall '--meshServiceName=openmeerkat-mesh' '--companyName=OpenMeerkat' '--displayName=OpenMeerkat Remote'",
                    "Remove-Item -Recurse -Force $MeshTmp -ErrorAction SilentlyContinue",
                    "Write-Output 'OpenMeerkat Remote Access (openmeerkat-mesh) installed side-by-side.'",
                ]
            )
        return norm_platform, "PowerShell", "\n".join(lines) + "\n"

    if norm_platform == "Linux":
        lines = [
            "#!/usr/bin/env bash",
            "# OpenMeerkat Edge Agent Deployment Script for Action1 (Linux)",
            "set -euo pipefail",
            "",
            f"curl -fsSL {_sh_single_quote(DEFAULT_LINUX_INSTALLER_URL)} | bash",
            "",
            f"export HUB_URL={_sh_single_quote(hub_ws_url)}",
            f"export AUTH_TOKEN={_sh_single_quote(enrollment_token)}",
            f"export CLIENT_GROUP={_sh_single_quote(safe_group)}",
            f"export DEVICE_CLASS={_sh_single_quote(safe_class)}",
            "/usr/local/bin/meerkat-agent service install",
            'echo "OpenMeerkat Edge Agent installed and started."',
        ]
        if include_mesh:
            mc_url = mesh_public_url.rstrip("/")  # type: ignore[union-attr]
            lines.extend(
                [
                    "",
                    "# Optional: Install tenant-isolated OpenMeerkat Remote Access (MeshAgent)",
                    f"wget -qO /tmp/omk-meshinstall.sh {_sh_single_quote(f'{mc_url}/meshagents?script=1')}",
                    "chmod 755 /tmp/omk-meshinstall.sh",
                    f"/tmp/omk-meshinstall.sh {_sh_single_quote(mc_url)} {_sh_single_quote(mesh_group_hex or '')}",
                    "rm -f /tmp/omk-meshinstall.sh",
                    'echo "OpenMeerkat Remote Access (MeshAgent) installed."',
                ]
            )
        return norm_platform, "Bash", "\n".join(lines) + "\n"

    # macOS
    lines = [
        "#!/usr/bin/env bash",
        "# OpenMeerkat Edge Agent Deployment Script for Action1 (macOS)",
        "set -euo pipefail",
        "",
        'ARCH="$(uname -m)"',
        'if [ "$ARCH" = "arm64" ]; then BIN_ARCH="arm64"; else BIN_ARCH="amd64"; fi',
        f"curl -fsSL {_sh_single_quote(base)}/meerkat-agent-darwin-${{BIN_ARCH}} -o /usr/local/bin/meerkat-agent",
        "chmod 755 /usr/local/bin/meerkat-agent",
        "",
        f"export HUB_URL={_sh_single_quote(hub_ws_url)}",
        f"export AUTH_TOKEN={_sh_single_quote(enrollment_token)}",
        f"export CLIENT_GROUP={_sh_single_quote(safe_group)}",
        f"export DEVICE_CLASS={_sh_single_quote(safe_class)}",
        "/usr/local/bin/meerkat-agent service install",
        'echo "OpenMeerkat Edge Agent installed and started."',
    ]
    if include_mesh:
        mc_url = mesh_public_url.rstrip("/")  # type: ignore[union-attr]
        lines.extend(
            [
                "",
                "# Optional: Install tenant-isolated OpenMeerkat Remote Access (MeshAgent)",
                f"curl -fsSL {_sh_single_quote(f'{mc_url}/meshagents?script=1')} -o /tmp/omk-meshinstall.sh",
                "chmod 755 /tmp/omk-meshinstall.sh",
                f"/tmp/omk-meshinstall.sh {_sh_single_quote(mc_url)} {_sh_single_quote(mesh_group_hex or '')}",
                "rm -f /tmp/omk-meshinstall.sh",
                'echo "OpenMeerkat Remote Access (MeshAgent) installed."',
            ]
        )
    return norm_platform, "Bash", "\n".join(lines) + "\n"

