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
