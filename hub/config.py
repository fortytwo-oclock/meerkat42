"""Runtime configuration for the Hub.

Self-hosters get zero-config SQLite. Cloud sets DATABASE_URL to a Postgres DSN.
"""
from __future__ import annotations

import json
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", env_file=".env", extra="ignore")

    # --- Persistence -------------------------------------------------------
    # SQLite (default, self-hosted) or postgresql+asyncpg://user:pass@host/db (cloud)
    database_url: str = "sqlite+aiosqlite:///./data/hub.db"
    db_echo: bool = False
    auto_migrate: bool = True  # run alembic upgrade head on startup

    # Optional cross-replica realtime backplane. Empty preserves the embedded,
    # single-process self-hosted mode.
    redis_url: str = ""
    redis_prefix: str = "control-plane"
    agent_lease_seconds: int = 45
    agent_lease_refresh_seconds: int = 15
    background_workers_enabled: bool = True

    # --- Licensing -------------------------------------------------------
    ed25519_public_key: str = "31iGBIN15cAlkXmYXYLwZTXJYR9Yngjzf187Bf+s+xA="

    # --- Auth -----------------------------------------------------------
    # Shared secret an edge agent must present (X-Auth-Token) to stream telemetry.
    # Empty = accept any agent (dev only; set this in every real deployment).
    agent_bootstrap_token: str = ""
    # Bearer/X-Admin-Token required for mutating REST endpoints (license, groups,
    # alert rules). Empty = open (single-operator self-hosted default).
    admin_token: str = ""
    # Comma-separated owner emails granted access to /admin platform console.
    platform_admin_emails: str = ""

    # --- Liveness / watchdog -------------------------------------------
    node_stale_seconds: float = 25.0
    node_offline_seconds: float = 30.0
    # Mobile devices (iOS BGAppRefresh / Android JobScheduler) wake every ~15-30m
    # when the screen is locked; keep them ONLINE between scheduled check-ins.
    mobile_stale_seconds: float = 1800.0
    mobile_offline_seconds: float = 5400.0
    watchdog_interval_seconds: float = 5.0

    # --- Time-series retention & downsampling -------------------------
    # tier resolution (s) : retention (h)   -> 10s/24h, 60s/7d, 300s/30d
    ts_raw_resolution_seconds: int = 10
    ts_raw_retention_hours: int = 24
    ts_rollup_1m_retention_hours: int = 24 * 7
    ts_rollup_5m_retention_hours: int = 24 * 30
    ts_rollup_interval_seconds: float = 60.0
    ts_prune_interval_seconds: float = 3600.0

    # --- Alert dispatch (Phase 3) ------------------------------------
    dispatch_interval_seconds: float = 10.0
    dispatch_enabled: bool = True
    # Suppress a re-fire of an identical (node,type,subject) alert if the previous
    # one resolved within this window — flapping protection.
    alert_flap_window_seconds: int = 300
    # Per-channel minimum gap between messages, anti-spam.
    channel_min_interval_seconds: int = 15
    dispatch_http_timeout_seconds: float = 10.0
    # Allow the generic 'webhook' kind to target http:// and private/LAN addresses
    # (e.g. a self-hosted ntfy/gotify on the same network). discord/slack stay
    # locked to their public hosts regardless.
    webhook_allow_insecure: bool = False

    # --- Infrastructure Vault (Phase 4) -----------------------------
    vault_enabled: bool = True
    vault_max_backup_bytes: int = 5 * 1024 * 1024  # reject oversized agent uploads
    vault_backup_timeout_seconds: int = 60

    # --- Audited remote actions (Phase 8) ---------------------------
    remote_commands_enabled: bool = True
    remote_command_dispatch_interval_seconds: float = 1.0
    remote_command_timeout_seconds: int = 60
    remote_command_max_attempts: int = 5
    remote_command_max_result_bytes: int = 64 * 1024
    remote_command_two_person_approval: bool = False

    # --- Break-glass diagnostics (Phase 12) -------------------------
    emergency_console_enabled: bool = False
    emergency_totp_secret: str = ""
    emergency_session_ttl_seconds: int = 300

    # --- Stripe billing / automated licenses (Phase 5) --------------
    stripe_webhook_secret: str = ""
    stripe_secret_key: str = ""
    stripe_webhook_tolerance_seconds: int = 300
    stripe_webhook_max_bytes: int = 256 * 1024
    # Raw 32-byte Ed25519 private key, standard base64. Keep this only on the
    # billing service; self-hosted customer hubs contain the public key only.
    license_signing_private_key: str = ""
    # JSON object keyed by Stripe product id. Example value:
    # {"prod_enterprise":{"tier":"enterprise","max_nodes":100,
    #  "features":["*"]}}
    stripe_product_plans_json: str = "{}"
    stripe_trial_days: int = 14
    stripe_allow_promotion_codes: bool = True
    billing_success_url: str = "http://localhost:3000/settings?checkout=success"
    billing_cancel_url: str = "http://localhost:3000/settings?checkout=canceled"
    billing_portal_return_url: str = "http://localhost:3000/settings"
    billing_email_enabled: bool = False
    billing_email_interval_seconds: float = 30.0
    billing_email_max_attempts: int = 8
    billing_email_from: str = ""
    billing_email_reply_to: str = ""
    billing_smtp_host: str = ""
    billing_smtp_port: int = 587
    billing_smtp_username: str = ""
    billing_smtp_password: str = ""
    billing_smtp_ssl: bool = False
    billing_smtp_starttls: bool = True
    billing_smtp_timeout_seconds: float = 10.0

    # --- Native App Store & Google Play In-App Subscriptions ---------
    apple_bundle_id: str = "com.openmeerkat.app"
    apple_app_store_issuer_id: str = ""
    apple_app_store_key_id: str = ""
    # PEM-encoded or base64-encoded AuthKey_XXXX.p8 private key
    apple_app_store_private_key: str = ""
    apple_allow_sandbox_fallback: bool = False
    google_play_package_name: str = "com.openmeerkat.app"
    # Raw JSON string or base64-encoded Google Cloud Service Account JSON
    google_play_service_account_json: str = ""

    # --- Multi-tenancy & Custom Subdomains -----------------------------
    default_tenant_slug: str = "default"
    default_group_slug: str = "default"
    # Base domain for Managed Cloud vanity subdomains (e.g. "openmeerkat.com"
    # maps "<slug>.openmeerkat.com" to Tenant.slug). Empty = single-host mode.
    cloud_base_domain: str = ""
    cloud_primary_url: str = "https://app.openmeerkat.com"
    circle_app_url: str = "https://meerkatcircle.app"
    stripe_family_circle_product_id: str = ""
    stripe_family_circle_monthly_price_id: str = ""
    stripe_family_circle_yearly_price_id: str = ""
    stripe_extended_circle_product_id: str = ""
    stripe_extended_circle_monthly_price_id: str = ""
    stripe_extended_circle_yearly_price_id: str = ""
    stripe_remote_access_product_id: str = ""
    stripe_remote_access_monthly_price_id: str = ""
    stripe_remote_access_yearly_price_id: str = ""
    meshcentral_public_url: str = ""
    meshcentral_internal_url: str = ""
    meshcentral_login_cookie_key: str = ""
    meshcentral_admin_user: str = "omk_system"
    meshcentral_admin_pass: str = ""
    cloud_reserved_subdomains: str = "www,api,app,docs,status,mail,cdn,admin,default,remote"
    edge_ingest_url: str = "https://ingest.openmeerkat.com"
    edge_admin_secret: str = ""

    # --- First-Party Auth (Google, Apple, Magic Links, Passkeys, TOTP) --
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    apple_signin_client_id: str = ""
    apple_signin_team_id: str = ""
    apple_signin_key_id: str = ""
    apple_signin_private_key: str = ""
    hub_data_encryption_key: str = ""
    session_cookie_name: str = "omk_session"
    session_ttl_days: int = 30
    auth_magic_link_enabled: bool = True
    auth_passkeys_enabled: bool = True

    # --- CARTO Basemaps Commercial Tile Proxy & Usage Metering ---------
    carto_basemaps_api_key: str = ""
    carto_monthly_limit: int = 1_000_000
    carto_monthly_hard_cap: int = 950_000
    map_tile_cache_dir: str = "./data/tile_cache"

    # --- Built-in Model Context Protocol (MCP) AI Server ---------------
    mcp_enabled: bool = True

    # --- Action1 Patch Management & Vulnerability Remediation ----------
    action1_region: str = "NorthAmerica"  # NorthAmerica | NA-2 | Europe | UK | Australia
    action1_client_id: str = ""
    action1_client_secret: str = ""
    action1_org_id: str = ""
    action1_referral_url: str = "https://www.action1.com/free-edition/"

    # --- Fleet Agent Over-the-Air Update Push --------------------------
    agent_update_repo: str = "fortytwo-oclock/meerkat42"
    agent_update_base_url: str = ""

    # --- Native / single-process static UI ----------------------------
    # Optional path to a pre-built static dashboard directory served at `/`
    # after `/api/*` routes for zero-Docker single-process deployments.
    static_frontend_dir: str = ""

    # --- Mobile / Desktop Push Relay ----------------------------------
    push_relay_url: str = ""
    push_relay_api_key: str = ""

    # --- Enterprise OIDC SSO (requires `sso_oidc` license feature) ----
    oidc_provider_name: str = ""
    oidc_issuer_url: str = ""
    oidc_authorization_endpoint: str = ""
    oidc_token_endpoint: str = ""
    oidc_jwks_uri: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_redirect_uri: str = ""
    oidc_scopes: str = "openid email profile"
    oidc_owner_groups: str = ""  # comma-separated IdP group names -> Role.OWNER
    oidc_admin_groups: str = ""  # comma-separated IdP group names -> Role.ADMIN

    # --- Enterprise Time-Series Backend (`long_retention`) ------------
    # "sql" (default SQLite/Postgres) or "timescale" (PostgreSQL + TimescaleDB)
    metric_store: str = "sql"
    ts_enterprise_retention_days: int = 365

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def stripe_product_plans(self) -> dict[str, dict]:
        try:
            value = json.loads(self.stripe_product_plans_json)
        except json.JSONDecodeError as exc:
            raise ValueError("STRIPE_PRODUCT_PLANS_JSON must be valid JSON") from exc
        if not isinstance(value, dict):
            raise ValueError("STRIPE_PRODUCT_PLANS_JSON must be a JSON object")
        plans = dict(value)
        if self.stripe_family_circle_product_id and self.stripe_family_circle_monthly_price_id:
            plans.setdefault(
                self.stripe_family_circle_product_id,
                {
                    "tier": "family_circle",
                    "max_nodes": 6,
                    "max_members": 6,
                    "features": ["circles", "geofencing", "location_history", "push"],
                    "price_id": self.stripe_family_circle_monthly_price_id,
                    **(
                        {"annual_price_id": self.stripe_family_circle_yearly_price_id}
                        if self.stripe_family_circle_yearly_price_id
                        else {}
                    ),
                },
            )
        if self.stripe_extended_circle_product_id and self.stripe_extended_circle_monthly_price_id:
            plans.setdefault(
                self.stripe_extended_circle_product_id,
                {
                    "tier": "extended_circle",
                    "max_nodes": 15,
                    "max_members": 15,
                    "features": ["circles", "geofencing", "location_history", "push", "multi_circle"],
                    "price_id": self.stripe_extended_circle_monthly_price_id,
                    **(
                        {"annual_price_id": self.stripe_extended_circle_yearly_price_id}
                        if self.stripe_extended_circle_yearly_price_id
                        else {}
                    ),
                },
            )
        return plans


@lru_cache
def get_settings() -> Settings:
    return Settings()
