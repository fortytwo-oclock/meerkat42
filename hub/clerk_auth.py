"""Clerk RS256 JWT verification (JWKS + PEM) and Backend API profile lookup.

Uses only stdlib + cryptography + httpx (already in Hub requirements) so
self-hosted installs carry zero extra dependencies and Cloud hubs get full
cryptographic verification of Clerk session tokens.
"""
from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass
from typing import Any

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from hub.config import Settings

_JWKS_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_JWKS_TTL_SECONDS = 3600.0


@dataclass(frozen=True)
class VerifiedClerkUser:
    clerk_user_id: str
    email: str
    display_name: str
    email_verified: bool
    org_id: str | None = None
    org_slug: str | None = None
    org_role: str | None = None


class ClerkAuthError(ValueError):
    """Raised when a Clerk JWT is invalid, expired, or unconfigured."""


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def derive_clerk_issuer(settings: Settings) -> str:
    """Resolve the expected Clerk issuer URL from CLERK_ISSUER or CLERK_PUBLISHABLE_KEY."""
    if settings.clerk_issuer.strip():
        return settings.clerk_issuer.strip().rstrip("/")
    pk = settings.clerk_publishable_key.strip()
    if pk.startswith("pk_live_") or pk.startswith("pk_test_"):
        encoded = pk.split("_", 2)[2]
        try:
            decoded = _b64url_decode(encoded).decode("utf-8").rstrip("$").strip()
            if decoded and "." in decoded:
                if not decoded.startswith("http"):
                    return f"https://{decoded}".rstrip("/")
                return decoded.rstrip("/")
        except Exception:
            pass
    return ""


def is_clerk_configured(settings: Settings) -> bool:
    return bool(
        settings.clerk_jwt_key.strip()
        or settings.clerk_jwks_url.strip()
        or derive_clerk_issuer(settings)
    )


def _jwk_to_rsa_public_key(jwk: dict[str, Any]) -> rsa.RSAPublicKey:
    n_bytes = _b64url_decode(str(jwk["n"]))
    e_bytes = _b64url_decode(str(jwk["e"]))
    n = int.from_bytes(n_bytes, "big")
    e = int.from_bytes(e_bytes, "big")
    return rsa.RSAPublicNumbers(e, n).public_key()


async def _fetch_jwks(jwks_url: str, *, force_refresh: bool = False) -> list[dict[str, Any]]:
    now = time.time()
    cached = _JWKS_CACHE.get(jwks_url)
    if cached and not force_refresh and (now - cached[0]) < _JWKS_TTL_SECONDS:
        return cached[1]
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(jwks_url)
        resp.raise_for_status()
        data = resp.json()
    keys = data.get("keys")
    if not isinstance(keys, list):
        raise ClerkAuthError("Malformed Clerk JWKS response")
    _JWKS_CACHE[jwks_url] = (now, keys)
    return keys


async def _resolve_public_key(
    settings: Settings,
    kid: str | None,
) -> rsa.RSAPublicKey:
    if settings.clerk_jwt_key.strip():
        raw_pem = settings.clerk_jwt_key.strip().replace("\\n", "\n").encode("utf-8")
        key = serialization.load_pem_public_key(raw_pem)
        if not isinstance(key, rsa.RSAPublicKey):
            raise ClerkAuthError("CLERK_JWT_KEY must be an RSA public key")
        return key

    issuer = derive_clerk_issuer(settings)
    jwks_url = settings.clerk_jwks_url.strip() or (
        f"{issuer}/.well-known/jwks.json" if issuer else ""
    )
    if not jwks_url:
        raise ClerkAuthError("Clerk authentication is not configured on this Hub")

    keys = await _fetch_jwks(jwks_url, force_refresh=False)
    selected = _select_jwk(keys, kid)
    if selected is None:
        keys = await _fetch_jwks(jwks_url, force_refresh=True)
        selected = _select_jwk(keys, kid)
    if selected is None:
        raise ClerkAuthError("Signing key (kid) not found in Clerk JWKS")
    return _jwk_to_rsa_public_key(selected)


def _select_jwk(keys: list[dict[str, Any]], kid: str | None) -> dict[str, Any] | None:
    rsa_keys = [k for k in keys if k.get("kty") == "RSA" and k.get("n") and k.get("e")]
    if kid:
        for k in rsa_keys:
            if k.get("kid") == kid:
                return k
        return None
    return rsa_keys[0] if rsa_keys else None


async def _fetch_clerk_user_profile(
    clerk_secret_key: str,
    clerk_user_id: str,
) -> tuple[str, str, bool]:
    """Fetch authoritative email + display name from Clerk Backend API."""
    url = f"https://api.clerk.com/v1/users/{clerk_user_id}"
    headers = {"Authorization": f"Bearer {clerk_secret_key.strip()}"}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(url, headers=headers)
        if resp.status_code != 200:
            raise ClerkAuthError(
                f"Clerk Backend API user lookup failed (HTTP {resp.status_code})"
            )
        data = resp.json()

    primary_id = data.get("primary_email_address_id")
    emails = data.get("email_addresses") or []
    chosen_email = ""
    verified = False

    # Prefer primary verified email, then any verified email, then primary email.
    for entry in emails:
        if entry.get("id") == primary_id:
            chosen_email = str(entry.get("email_address") or "").strip().lower()
            status = (entry.get("verification") or {}).get("status")
            verified = status == "verified"
            break
    if not chosen_email:
        for entry in emails:
            addr = str(entry.get("email_address") or "").strip().lower()
            if addr:
                chosen_email = addr
                status = (entry.get("verification") or {}).get("status")
                verified = status == "verified"
                if verified:
                    break

    first = str(data.get("first_name") or "").strip()
    last = str(data.get("last_name") or "").strip()
    full_name = f"{first} {last}".strip() or str(data.get("username") or "").strip()
    return chosen_email, full_name, verified


async def verify_clerk_session_token(
    token: str,
    settings: Settings,
) -> VerifiedClerkUser:
    """Cryptographically verify a Clerk session JWT and return the user profile."""
    raw = token.strip()
    parts = raw.split(".")
    if len(parts) != 3:
        raise ClerkAuthError("Malformed Clerk session token")

    try:
        header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
        claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
        signature = _b64url_decode(parts[2])
    except Exception as exc:
        raise ClerkAuthError("Failed to decode Clerk session token") from exc

    if header.get("alg") != "RS256":
        raise ClerkAuthError("Unsupported Clerk JWT algorithm")

    pub_key = await _resolve_public_key(settings, header.get("kid"))
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    try:
        pub_key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as exc:
        raise ClerkAuthError("Invalid Clerk JWT signature") from exc

    now = time.time()
    leeway = 10.0
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or now > float(exp) + leeway:
        raise ClerkAuthError("Clerk session token has expired")

    nbf = claims.get("nbf")
    if isinstance(nbf, (int, float)) and now + leeway < float(nbf):
        raise ClerkAuthError("Clerk session token is not yet valid")

    expected_iss = derive_clerk_issuer(settings)
    token_iss = str(claims.get("iss") or "").rstrip("/")
    if expected_iss and token_iss and token_iss != expected_iss:
        raise ClerkAuthError("Clerk session token issuer mismatch")

    sub = str(claims.get("sub") or "").strip()
    if not sub:
        raise ClerkAuthError("Clerk session token missing sub claim")

    email = str(claims.get("email") or "").strip().lower()
    display_name = str(
        claims.get("name")
        or claims.get("full_name")
        or claims.get("username")
        or ""
    ).strip()
    email_verified = bool(claims.get("email_verified", False))

    if not email and settings.clerk_secret_key.strip():
        email, api_name, api_verified = await _fetch_clerk_user_profile(
            settings.clerk_secret_key, sub
        )
        if not display_name:
            display_name = api_name
        email_verified = api_verified

    if not email:
        raise ClerkAuthError(
            "Clerk user email unavailable (configure CLERK_SECRET_KEY or include email claim)"
        )

    return VerifiedClerkUser(
        clerk_user_id=sub,
        email=email,
        display_name=display_name or email.split("@", 1)[0],
        email_verified=email_verified,
        org_id=claims.get("org_id"),
        org_slug=claims.get("org_slug"),
        org_role=claims.get("org_role"),
    )
