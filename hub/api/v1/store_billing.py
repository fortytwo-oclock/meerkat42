"""Native App Store (StoreKit 2) & Google Play Billing subscription verification and webhooks."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hub.billing.issuer import LicenseIssuanceError, issue_license
from hub.config import Settings, get_settings
from hub.db.session import get_session
from hub.deps import Principal, authenticate, get_tenant_id
from hub.license_manager import COMMUNITY_CLAIMS
from hub.models import BillingSubscription, Tenant
from hub.repositories import billing as billing_repo
from hub.repositories import licenses as license_repo
from hub.repositories import remote as remote_repo

log = logging.getLogger("hub.store_billing")
router = APIRouter()

# Unified subscription SKUs matching OpenMeerkat Cloud plans across Apple App Store & Google Play
STORE_PLAN_CATALOG: list[dict[str, Any]] = [
    {
        "tier": "home",
        "title": "Home Cloud",
        "max_nodes": 10,
        "features": ["email_alerts", "cloud_ingest"],
        "monthly_sku": "openmeerkat_home_monthly",
        "yearly_sku": "openmeerkat_home_yearly",
        "monthly_price_usd": 5.0,
        "yearly_price_usd": 50.0,
        "summary": "Up to 10 devices · real-time telemetry, alerts & geo map",
    },
    {
        "tier": "power",
        "title": "Power User",
        "max_nodes": 30,
        "features": ["vault", "remote_actions", "mcp_ai", "action1"],
        "monthly_sku": "openmeerkat_power_monthly",
        "yearly_sku": "openmeerkat_power_yearly",
        "monthly_price_usd": 12.0,
        "yearly_price_usd": 120.0,
        "summary": "Up to 30 devices · Vault backups, remote actions & AI MCP",
    },
    {
        "tier": "team",
        "title": "Team / MSP",
        "max_nodes": 100,
        "features": ["vault", "remote_actions", "mcp_ai", "action1", "rbac", "push"],
        "monthly_sku": "openmeerkat_team_monthly",
        "yearly_sku": "openmeerkat_team_yearly",
        "monthly_price_usd": 29.0,
        "yearly_price_usd": 290.0,
        "summary": "Up to 100 devices · Circles, RBAC & mobile push notifications",
    },
    {
        "tier": "enterprise",
        "title": "Enterprise",
        "max_nodes": -1,
        "features": ["*"],
        "monthly_sku": "openmeerkat_enterprise_monthly",
        "yearly_sku": "openmeerkat_enterprise_yearly",
        "monthly_price_usd": 99.0,
        "yearly_price_usd": 990.0,
        "summary": "Unlimited devices · Places geofencing, OIDC SSO, white-label & SIEM",
        "app": "fleet",
    },
    {
        "tier": "family_circle",
        "title": "Family Circle",
        "max_nodes": 6,
        "max_members": 6,
        "features": ["circles", "geofencing", "location_history", "push"],
        "monthly_sku": "openmeerkat_family_circle_monthly",
        "yearly_sku": "openmeerkat_family_circle_yearly",
        "monthly_price_usd": 4.99,
        "yearly_price_usd": 49.0,
        "summary": "Up to 6 people · 1 person pays, everyone else joins free · Unlimited Places & 7-day breadcrumbs",
        "app": "circle",
    },
    {
        "tier": "extended_circle",
        "title": "Extended Circle",
        "max_nodes": 15,
        "max_members": 15,
        "features": ["circles", "geofencing", "location_history", "push", "multi_circle"],
        "monthly_sku": "openmeerkat_extended_circle_monthly",
        "yearly_sku": "openmeerkat_extended_circle_yearly",
        "monthly_price_usd": 8.99,
        "yearly_price_usd": 89.0,
        "summary": "Up to 15 people · 1 person pays, everyone else joins free · Multiple circles & 30-day breadcrumbs",
        "app": "circle",
    },
]

STORE_SKU_TO_PLAN: dict[str, dict[str, Any]] = {}
for _p in STORE_PLAN_CATALOG:
    STORE_SKU_TO_PLAN[_p["monthly_sku"]] = {**_p, "interval": "month"}
    STORE_SKU_TO_PLAN[_p["yearly_sku"]] = {**_p, "interval": "year"}


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(raw: str) -> bytes:
    pad = "=" * ((4 - len(raw) % 4) % 4)
    return base64.urlsafe_b64decode(raw + pad)


def _decode_jws_payload(jws: str) -> dict[str, Any]:
    parts = jws.strip().split(".")
    if len(parts) != 3:
        raise ValueError("Invalid JWS format")
    payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("JWS payload is not a JSON object")
    return payload


def _load_pem_or_b64(raw: str) -> bytes:
    text = raw.strip()
    if "BEGIN " in text:
        return text.encode("utf-8")
    return base64.b64decode(text)


def _build_apple_server_jwt(settings: Settings) -> str:
    """Build an ES256 JWT for Apple's App Store Server API using the `.p8` key."""
    key_bytes = _load_pem_or_b64(settings.apple_app_store_private_key)
    private_key = serialization.load_pem_private_key(key_bytes, password=None)
    if not isinstance(private_key, ec.EllipticCurvePrivateKey):
        raise ValueError("Apple App Store private key must be an EC (P-256 .p8) key")

    now = int(time.time())
    header = {"alg": "ES256", "kid": settings.apple_app_store_key_id.strip(), "typ": "JWT"}
    payload = {
        "iss": settings.apple_app_store_issuer_id.strip(),
        "iat": now,
        "exp": now + 1800,
        "aud": "appstoreconnect-v1",
        "bid": settings.apple_bundle_id.strip(),
    }
    signing_input = f"{_b64url_encode(json.dumps(header, separators=(',', ':')).encode())}.{_b64url_encode(json.dumps(payload, separators=(',', ':')).encode())}"
    der_sig = private_key.sign(signing_input.encode("ascii"), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"{signing_input}.{_b64url_encode(raw_sig)}"


async def _fetch_apple_transaction(transaction_id: str, settings: Settings) -> dict[str, Any]:
    """Verify an Apple transaction directly against Apple's App Store Server API (prod → sandbox)."""
    if not (
        settings.apple_app_store_issuer_id
        and settings.apple_app_store_key_id
        and settings.apple_app_store_private_key
    ):
        raise HTTPException(
            status_code=503,
            detail="Apple App Store Server API credentials are not configured on this Hub.",
        )
    jwt_token = _build_apple_server_jwt(settings)
    headers = {"Authorization": f"Bearer {jwt_token}"}
    urls = [
        f"https://api.storekit.itunes.apple.com/inApps/v1/transactions/{transaction_id}",
        f"https://api.storekit-sandbox.itunes.apple.com/inApps/v1/transactions/{transaction_id}",
    ]
    async with httpx.AsyncClient(timeout=15.0) as client:
        last_status = 502
        for url in urls:
            resp = await client.get(url, headers=headers)
            last_status = resp.status_code
            if resp.status_code == 200:
                data = resp.json()
                signed = data.get("signedTransactionInfo")
                if not isinstance(signed, str):
                    raise HTTPException(status_code=502, detail="Apple response missing signedTransactionInfo")
                return _decode_jws_payload(signed)
            if resp.status_code != 404:
                break
    raise HTTPException(
        status_code=400,
        detail=f"Could not verify Apple transaction with App Store Server API (HTTP {last_status}).",
    )


async def _get_google_oauth_token(sa_json_raw: str) -> str:
    """Mint a Google OAuth2 access token for androidpublisher using Service Account RS256 JWT."""
    raw = sa_json_raw.strip()
    sa = json.loads(raw if raw.startswith("{") else base64.b64decode(raw).decode("utf-8"))
    private_key = serialization.load_pem_private_key(
        sa["private_key"].encode("utf-8"), password=None
    )
    now = int(time.time())
    header = {"alg": "RS256", "typ": "JWT"}
    payload = {
        "iss": sa["client_email"],
        "scope": "https://www.googleapis.com/auth/androidpublisher",
        "aud": "https://oauth2.googleapis.com/token",
        "iat": now,
        "exp": now + 3600,
    }
    signing_input = f"{_b64url_encode(json.dumps(header, separators=(',', ':')).encode())}.{_b64url_encode(json.dumps(payload, separators=(',', ':')).encode())}"
    sig = private_key.sign(signing_input.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    assertion = f"{signing_input}.{_b64url_encode(sig)}"

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            },
        )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"Google Play OAuth failed (HTTP {resp.status_code}).",
            )
        return str(resp.json()["access_token"])


async def _fetch_google_subscription(purchase_token: str, settings: Settings) -> dict[str, Any]:
    """Verify a Google Play subscription purchaseToken against androidpublisher v3 subscriptionsv2."""
    if not settings.google_play_service_account_json:
        raise HTTPException(
            status_code=503,
            detail="Google Play Service Account credentials are not configured on this Hub.",
        )
    access_token = await _get_google_oauth_token(settings.google_play_service_account_json)
    pkg = settings.google_play_package_name.strip() or "com.openmeerkat.app"
    url = (
        f"https://androidpublisher.googleapis.com/androidpublisher/v3/applications/"
        f"{pkg}/purchases/subscriptionsv2/tokens/{purchase_token}"
    )
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(url, headers={"Authorization": f"Bearer {access_token}"})
        if resp.status_code != 200:
            raise HTTPException(
                status_code=400,
                detail=f"Google Play could not verify purchase token (HTTP {resp.status_code}).",
            )
        return resp.json()


async def _activate_store_subscription(
    session: AsyncSession,
    *,
    tenant: Tenant,
    store: str,
    external_sub_id: str,
    product_id: str,
    status: str,
    expires_at: datetime,
    actor: str,
    settings: Settings,
) -> dict[str, Any]:
    plan = STORE_SKU_TO_PLAN.get(product_id)
    if plan is None:
        raise HTTPException(status_code=400, detail=f"Unknown store subscription SKU: {product_id}")

    sub_key = f"{store}:{external_sub_id}"
    await billing_repo.upsert_subscription(
        session,
        tenant_id=tenant.id,
        customer_id=f"{store}:{tenant.slug}",
        subscription_id=sub_key,
        product_id=product_id,
        status=status,
        customer_email=None,
        current_period_end=expires_at,
        cancel_at_period_end=(status != "active"),
        event_created=int(time.time()),
    )

    if status in {"active", "trialing"}:
        plan_payload = {
            "tier": plan["tier"],
            "max_nodes": plan["max_nodes"],
            "features": plan["features"],
        }
        raw_token: str | None = None
        claims: dict[str, Any]
        if settings.license_signing_private_key:
            try:
                raw_token, claims = issue_license(
                    settings.license_signing_private_key,
                    subject=tenant.id,
                    customer_name=tenant.name,
                    plan=plan_payload,
                    expires_at=expires_at,
                    expected_public_key_b64=settings.ed25519_public_key,
                )
            except LicenseIssuanceError as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
        else:
            claims = {
                "sub": tenant.id,
                "customer_name": tenant.name,
                "tier": plan["tier"],
                "max_nodes": plan["max_nodes"],
                "features": plan["features"],
                "exp": int(expires_at.timestamp()),
                "source": f"store:{store}",
            }
        await license_repo.set_active(session, tenant.id, raw_token=raw_token, claims=claims)
    else:
        await license_repo.set_active(
            session, tenant.id, raw_token=None, claims=COMMUNITY_CLAIMS
        )

    await remote_repo.append_audit(
        session,
        tenant_id=tenant.id,
        actor=actor,
        action=f"billing.store.{store}.{status}",
        target_type="subscription",
        target_id=sub_key,
        details={
            "store": store,
            "product_id": product_id,
            "tier": plan["tier"],
            "expires_at": expires_at.isoformat(),
        },
    )
    await session.commit()
    return {
        "verified": True,
        "store": store,
        "product_id": product_id,
        "status": status,
        "active_tier": plan["tier"] if status in {"active", "trialing"} else "community",
        "max_nodes": plan["max_nodes"] if status in {"active", "trialing"} else COMMUNITY_CLAIMS["max_nodes"],
        "expires_at": int(expires_at.timestamp()),
    }


class StorePurchaseVerifyRequest(BaseModel):
    store: str = Field(..., pattern="^(apple|google)$")
    product_id: str = Field(..., min_length=3, max_length=128)
    transaction_id: str | None = Field(default=None, max_length=256)
    purchase_token: str | None = Field(default=None, max_length=2048)
    signed_transaction: str | None = Field(default=None, max_length=16384)


@router.get("/billing/store/catalog")
async def get_store_catalog(app: str | None = None) -> dict:
    """Return canonical Apple App Store & Google Play subscription SKUs and tier entitlements."""
    settings = get_settings()
    target = (app or "fleet").strip().lower()
    if target == "all":
        plans = STORE_PLAN_CATALOG
    elif target == "circle":
        plans = [p for p in STORE_PLAN_CATALOG if p.get("app") == "circle"]
    else:
        plans = [p for p in STORE_PLAN_CATALOG if p.get("app", "fleet") == "fleet"]
    return {
        "bundle_id": (
            "com.openmeerkat.circle"
            if target == "circle"
            else settings.apple_bundle_id
        ),
        "package_name": (
            "com.openmeerkat.circle"
            if target == "circle"
            else settings.google_play_package_name
        ),
        "apple_configured": bool(
            settings.apple_app_store_issuer_id
            and settings.apple_app_store_key_id
            and settings.apple_app_store_private_key
        ),
        "google_configured": bool(settings.google_play_service_account_json),
        "plans": plans,
    }


@router.post("/billing/store/verify")
async def verify_store_purchase(
    body: StorePurchaseVerifyRequest,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    principal: Principal = Depends(authenticate),
) -> dict:
    """Verify a native Apple StoreKit 2 or Google Play purchase and activate the tenant's plan."""
    settings = get_settings()
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant workspace not found")

    if body.store == "apple":
        tx_id = (body.transaction_id or "").strip()
        if not tx_id and body.signed_transaction:
            try:
                parsed = _decode_jws_payload(body.signed_transaction)
                tx_id = str(parsed.get("transactionId") or "")
            except Exception as exc:
                raise HTTPException(status_code=400, detail="Invalid Apple signed_transaction JWS") from exc
        if not tx_id:
            raise HTTPException(status_code=400, detail="transaction_id is required for Apple verification")

        tx = await _fetch_apple_transaction(tx_id, settings)
        bundle = str(tx.get("bundleId") or "")
        if bundle and bundle != settings.apple_bundle_id:
            raise HTTPException(status_code=400, detail="Apple transaction bundleId mismatch")
        sku = str(tx.get("productId") or body.product_id)
        if sku not in STORE_SKU_TO_PLAN:
            raise HTTPException(status_code=400, detail=f"Unsupported Apple subscription SKU: {sku}")

        revoked = tx.get("revocationDate") is not None
        exp_ms = tx.get("expiresDate")
        expires_at = (
            datetime.fromtimestamp(float(exp_ms) / 1000.0, tz=timezone.utc)
            if isinstance(exp_ms, (int, float))
            else datetime.now(timezone.utc) + timedelta(days=31)
        )
        now = datetime.now(timezone.utc)
        sub_status = "canceled" if (revoked or expires_at <= now) else "active"
        orig_tx = str(tx.get("originalTransactionId") or tx_id)

        return await _activate_store_subscription(
            session,
            tenant=tenant,
            store="apple",
            external_sub_id=orig_tx,
            product_id=sku,
            status=sub_status,
            expires_at=expires_at,
            actor=principal.label,
            settings=settings,
        )

    # Google Play Billing verification
    purchase_token = (body.purchase_token or "").strip()
    if not purchase_token:
        raise HTTPException(status_code=400, detail="purchase_token is required for Google Play verification")

    sub_data = await _fetch_google_subscription(purchase_token, settings)
    state = str(sub_data.get("subscriptionState") or "")
    line_items = sub_data.get("lineItems") or []
    first_item = line_items[0] if isinstance(line_items, list) and line_items else {}
    sku = str(first_item.get("productId") or body.product_id)
    if sku not in STORE_SKU_TO_PLAN:
        raise HTTPException(status_code=400, detail=f"Unsupported Google Play SKU: {sku}")

    expiry_raw = first_item.get("expiryTime")
    if isinstance(expiry_raw, str) and expiry_raw:
        expires_at = datetime.fromisoformat(expiry_raw.replace("Z", "+00:00"))
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
    else:
        expires_at = datetime.now(timezone.utc) + timedelta(days=31)

    active_states = {"SUBSCRIPTION_STATE_ACTIVE", "SUBSCRIPTION_STATE_IN_GRACE_PERIOD"}
    sub_status = "active" if state in active_states else "canceled"
    token_hash = hashlib.sha256(purchase_token.encode("utf-8")).hexdigest()[:24]

    return await _activate_store_subscription(
        session,
        tenant=tenant,
        store="google",
        external_sub_id=token_hash,
        product_id=sku,
        status=sub_status,
        expires_at=expires_at,
        actor=principal.label,
        settings=settings,
    )


@router.post("/billing/webhooks/apple")
async def apple_server_notification_v2(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Handle Apple App Store Server Notifications v2 renewals, cancellations, and refunds."""
    settings = get_settings()
    try:
        body = await request.json()
        signed_payload = str(body.get("signedPayload") or "")
        notif = _decode_jws_payload(signed_payload)
        data = notif.get("data") or {}
        signed_tx = str(data.get("signedTransactionInfo") or "")
        tx = _decode_jws_payload(signed_tx)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid Apple Server Notification v2 payload") from exc

    orig_tx = str(tx.get("originalTransactionId") or "")
    tx_id = str(tx.get("transactionId") or orig_tx)
    if not orig_tx:
        return {"received": True, "ignored": "no_original_transaction_id"}

    # Re-verify authoritative state directly with Apple App Store Server API
    verified_tx = await _fetch_apple_transaction(tx_id, settings)
    sub_key = f"apple:{orig_tx}"
    sub_row = (
        await session.execute(
            select(BillingSubscription).where(BillingSubscription.stripe_subscription_id == sub_key)
        )
    ).scalar_one_or_none()
    if sub_row is None:
        log.info("Apple webhook for unknown subscription %s (ignored)", sub_key)
        return {"received": True, "ignored": "unknown_subscription"}

    tenant = await session.get(Tenant, sub_row.tenant_id)
    if tenant is None:
        return {"received": True, "ignored": "unknown_tenant"}

    sku = str(verified_tx.get("productId") or sub_row.stripe_product_id)
    exp_ms = verified_tx.get("expiresDate")
    expires_at = (
        datetime.fromtimestamp(float(exp_ms) / 1000.0, tz=timezone.utc)
        if isinstance(exp_ms, (int, float))
        else datetime.now(timezone.utc)
    )
    revoked = verified_tx.get("revocationDate") is not None
    # Rely strictly on Apple Server API-verified transaction state (never unverified outer notifType).
    is_expired = revoked or expires_at <= datetime.now(timezone.utc)
    status = "canceled" if is_expired else "active"

    return await _activate_store_subscription(
        session,
        tenant=tenant,
        store="apple",
        external_sub_id=orig_tx,
        product_id=sku,
        status=status,
        expires_at=expires_at,
        actor="webhook:apple",
        settings=settings,
    )


@router.post("/billing/webhooks/google")
async def google_play_rtdn_webhook(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Handle Google Play Real-Time Developer Notifications (Pub/Sub push) for renewals & cancellations."""
    settings = get_settings()
    try:
        envelope = await request.json()
        raw_b64 = str(((envelope.get("message") or {}).get("data")) or "")
        notif = json.loads(base64.b64decode(raw_b64).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid Google Play RTDN Pub/Sub envelope") from exc

    sub_notif = notif.get("subscriptionNotification")
    if not isinstance(sub_notif, dict):
        return {"received": True, "ignored": "non_subscription_event"}

    purchase_token = str(sub_notif.get("purchaseToken") or "").strip()
    if not purchase_token:
        return {"received": True, "ignored": "missing_purchase_token"}

    token_hash = hashlib.sha256(purchase_token.encode("utf-8")).hexdigest()[:24]
    sub_key = f"google:{token_hash}"
    sub_row = (
        await session.execute(
            select(BillingSubscription).where(BillingSubscription.stripe_subscription_id == sub_key)
        )
    ).scalar_one_or_none()
    if sub_row is None:
        log.info("Google Play RTDN for unknown subscription %s (ignored)", sub_key)
        return {"received": True, "ignored": "unknown_subscription"}

    tenant = await session.get(Tenant, sub_row.tenant_id)
    if tenant is None:
        return {"received": True, "ignored": "unknown_tenant"}

    # Re-verify authoritative state directly against Google Play Developer API
    sub_data = await _fetch_google_subscription(purchase_token, settings)
    state = str(sub_data.get("subscriptionState") or "")
    line_items = sub_data.get("lineItems") or []
    first_item = line_items[0] if isinstance(line_items, list) and line_items else {}
    sku = str(first_item.get("productId") or sub_row.stripe_product_id)
    expiry_raw = first_item.get("expiryTime")
    if isinstance(expiry_raw, str) and expiry_raw:
        expires_at = datetime.fromisoformat(expiry_raw.replace("Z", "+00:00"))
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
    else:
        expires_at = datetime.now(timezone.utc)

    active_states = {"SUBSCRIPTION_STATE_ACTIVE", "SUBSCRIPTION_STATE_IN_GRACE_PERIOD"}
    status = "active" if state in active_states else "canceled"

    return await _activate_store_subscription(
        session,
        tenant=tenant,
        store="google",
        external_sub_id=token_hash,
        product_id=sku,
        status=status,
        expires_at=expires_at,
        actor="webhook:google",
        settings=settings,
    )
