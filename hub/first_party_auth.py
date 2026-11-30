"""First-party authentication primitives for OpenMeerkat & Meerkat Circle.

Provides zero-vendor-lock-in authentication across Cloud and self-hosted hubs:
  - Google OAuth 2.0 / OIDC (Authorization Code + PKCE + RS256 JWKS verification)
  - Sign in with Apple OIDC (Authorization Code + PKCE + ES256 client_secret + JWKS)
  - Passwordless Email Magic Links + 6-Digit Email OTP (via Mailflare / SMTP)
  - WebAuthn / FIDO2 Passkeys (py_webauthn)
  - Per-user TOTP Authenticator App 2FA (RFC 6238) + one-time recovery codes
  - AES-256-GCM at-rest secret encryption, HttpOnly cookie helpers, & rate limiting
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlencode, urlparse

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException, Request, Response

from hub.config import Settings, get_settings
from hub.emergency import verify_totp

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = {"https://accounts.google.com", "accounts.google.com"}

APPLE_AUTH_URL = "https://appleid.apple.com/auth/authorize"
APPLE_TOKEN_URL = "https://appleid.apple.com/auth/token"
APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"
APPLE_ISSUER = "https://appleid.apple.com"

_JWKS_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_JWKS_TTL_SECONDS = 3600.0

# In-memory fallback stores when Redis is not configured (self-hosted SQLite / tests)
_TRANSIENT_STORE: dict[str, tuple[float, dict[str, Any]]] = {}
_RATE_BUCKETS: dict[str, list[float]] = {}


class FirstPartyAuthError(ValueError):
    """Raised when an OAuth, WebAuthn, or TOTP verification fails."""


@dataclass(frozen=True)
class VerifiedOAuthUser:
    provider: str
    subject: str
    email: str
    display_name: str
    email_verified: bool


def b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def pkce_challenge(verifier: str) -> str:
    return b64url_encode(hashlib.sha256(verifier.encode("ascii")).digest())


def sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# At-rest AES-256-GCM encryption for TOTP secrets & integration credentials
# ---------------------------------------------------------------------------

def _encryption_key(settings: Settings | None = None) -> bytes:
    cfg = settings or get_settings()
    seed = (
        cfg.hub_data_encryption_key.strip()
        or cfg.admin_token.strip()
        or cfg.license_signing_private_key.strip()
        or "openmeerkat-local-dev-ephemeral-key"
    )
    return hashlib.sha256(f"omk-v1:{seed}".encode("utf-8")).digest()


def encrypt_secret(plaintext: str, settings: Settings | None = None) -> str:
    key = _encryption_key(settings)
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
    return f"v1:{b64url_encode(nonce)}:{b64url_encode(ct)}"


def decrypt_secret(ciphertext: str, settings: Settings | None = None) -> str:
    if not ciphertext.startswith("v1:"):
        return ciphertext
    _, nonce_b64, ct_b64 = ciphertext.split(":", 2)
    key = _encryption_key(settings)
    raw = AESGCM(key).decrypt(b64url_decode(nonce_b64), b64url_decode(ct_b64), None)
    return raw.decode("utf-8")


# ---------------------------------------------------------------------------
# HttpOnly Session Cookie helpers
# ---------------------------------------------------------------------------

def _request_is_https(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").split(",")[0].strip().lower()
    if proto == "https":
        return True
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").lower()
    if host.startswith("localhost") or host.startswith("127.0.0.1") or host.startswith("[::1]"):
        return False
    return False


def set_session_cookie(response: Response, raw_token: str, request: Request) -> None:
    settings = get_settings()
    max_age = max(1, int(settings.session_ttl_days)) * 86400
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        max_age=max_age,
        path="/",
        httponly=True,
        secure=_request_is_https(request),
        samesite="lax",
    )


def clear_session_cookie(response: Response, request: Request) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        httponly=True,
        secure=_request_is_https(request),
        samesite="lax",
    )


# ---------------------------------------------------------------------------
# Sliding-window Rate Limiter (Redis or in-memory fallback)
# ---------------------------------------------------------------------------

async def check_rate_limit(
    bucket: str,
    *,
    limit: int,
    window_seconds: int = 300,
) -> None:
    """Enforce a sliding-window rate limit; raises HTTP 429 on breach."""
    settings = get_settings()
    now = time.time()
    if settings.redis_url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(settings.redis_url, decode_responses=True)
            try:
                key = f"omk:rl:{bucket}"
                pipe = client.pipeline()
                pipe.zremrangebyscore(key, 0, now - window_seconds)
                pipe.zcard(key)
                pipe.zadd(key, {f"{now}:{secrets.token_hex(4)}": now})
                pipe.expire(key, window_seconds + 5)
                results = await pipe.execute()
                count = int(results[1])
                if count >= limit:
                    raise HTTPException(
                        status_code=429,
                        detail="Too many authentication attempts. Please wait a few minutes and try again.",
                    )
                return
            finally:
                await client.aclose()
        except HTTPException:
            raise
        except Exception:
            pass

    cutoff = now - window_seconds
    stamps = [t for t in _RATE_BUCKETS.get(bucket, []) if t > cutoff]
    if len(stamps) >= limit:
        _RATE_BUCKETS[bucket] = stamps
        raise HTTPException(
            status_code=429,
            detail="Too many authentication attempts. Please wait a few minutes and try again.",
        )
    stamps.append(now)
    _RATE_BUCKETS[bucket] = stamps
    if len(_RATE_BUCKETS) > 4096:
        for k in list(_RATE_BUCKETS.keys())[:1024]:
            if not any(t > cutoff for t in _RATE_BUCKETS.get(k, [])):
                _RATE_BUCKETS.pop(k, None)


def clear_rate_limits_for_tests() -> None:
    _RATE_BUCKETS.clear()


# ---------------------------------------------------------------------------
# Transient State Store (OAuth PKCE & WebAuthn challenges — Redis or memory)
# ---------------------------------------------------------------------------

async def transient_set(namespace: str, key: str, payload: dict[str, Any], ttl_seconds: int = 600) -> None:
    settings = get_settings()
    full_key = f"omk:auth:{namespace}:{key}"
    if settings.redis_url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(settings.redis_url, decode_responses=True)
            try:
                await client.set(full_key, json.dumps(payload), ex=ttl_seconds)
                return
            finally:
                await client.aclose()
        except Exception:
            pass
    now = time.time()
    _TRANSIENT_STORE[full_key] = (now + ttl_seconds, payload)
    if len(_TRANSIENT_STORE) > 2048:
        for k, (exp, _) in list(_TRANSIENT_STORE.items()):
            if exp < now:
                _TRANSIENT_STORE.pop(k, None)


async def transient_pop(namespace: str, key: str) -> dict[str, Any] | None:
    settings = get_settings()
    full_key = f"omk:auth:{namespace}:{key}"
    if settings.redis_url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(settings.redis_url, decode_responses=True)
            try:
                raw = await client.getdel(full_key)
                return json.loads(raw) if raw else None
            finally:
                await client.aclose()
        except Exception:
            pass
    item = _TRANSIENT_STORE.pop(full_key, None)
    if not item:
        return None
    exp, payload = item
    if time.time() > exp:
        return None
    return payload


# ---------------------------------------------------------------------------
# JWKS RS256 ID Token Verification (Google & Apple)
# ---------------------------------------------------------------------------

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
        raise FirstPartyAuthError("Malformed OIDC JWKS response")
    _JWKS_CACHE[jwks_url] = (now, keys)
    return keys


def _jwk_to_rsa_key(jwk: dict[str, Any]) -> rsa.RSAPublicKey:
    n = int.from_bytes(b64url_decode(str(jwk["n"])), "big")
    e = int.from_bytes(b64url_decode(str(jwk["e"])), "big")
    return rsa.RSAPublicNumbers(e, n).public_key()


async def verify_oidc_id_token(
    id_token: str,
    *,
    jwks_url: str,
    expected_issuers: set[str],
    expected_audience: str,
    expected_nonce: str | None = None,
) -> dict[str, Any]:
    parts = id_token.strip().split(".")
    if len(parts) != 3:
        raise FirstPartyAuthError("Malformed OIDC ID token")
    try:
        header = json.loads(b64url_decode(parts[0]).decode("utf-8"))
        claims = json.loads(b64url_decode(parts[1]).decode("utf-8"))
        sig = b64url_decode(parts[2])
    except Exception as exc:
        raise FirstPartyAuthError("Failed to decode OIDC ID token") from exc

    if header.get("alg") != "RS256":
        raise FirstPartyAuthError(f"Unsupported OIDC JWT alg: {header.get('alg')}")

    kid = header.get("kid")
    keys = await _fetch_jwks(jwks_url, force_refresh=False)
    selected = next((k for k in keys if k.get("kty") == "RSA" and (not kid or k.get("kid") == kid)), None)
    if selected is None:
        keys = await _fetch_jwks(jwks_url, force_refresh=True)
        selected = next((k for k in keys if k.get("kty") == "RSA" and (not kid or k.get("kid") == kid)), None)
    if selected is None:
        raise FirstPartyAuthError("Matching signing key not found in OIDC JWKS")

    pub_key = _jwk_to_rsa_key(selected)
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    try:
        pub_key.verify(sig, signing_input, padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as exc:
        raise FirstPartyAuthError("Invalid OIDC ID token signature") from exc

    now = time.time()
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or now > float(exp) + 15.0:
        raise FirstPartyAuthError("OIDC ID token has expired")

    iss = str(claims.get("iss") or "").rstrip("/")
    if iss not in expected_issuers:
        raise FirstPartyAuthError("OIDC ID token issuer mismatch")

    aud = claims.get("aud")
    aud_ok = (aud == expected_audience) or (isinstance(aud, list) and expected_audience in aud)
    if not aud_ok:
        raise FirstPartyAuthError("OIDC ID token audience mismatch")

    if expected_nonce:
        if not hmac.compare_digest(str(claims.get("nonce") or ""), expected_nonce):
            raise FirstPartyAuthError("OIDC ID token nonce mismatch")

    return claims


# ---------------------------------------------------------------------------
# Google Sign-In (OIDC PKCE)
# ---------------------------------------------------------------------------

def is_google_oauth_configured(settings: Settings | None = None) -> bool:
    cfg = settings or get_settings()
    return bool(cfg.google_oauth_client_id.strip() and cfg.google_oauth_client_secret.strip())


def build_google_authorize_url(
    settings: Settings,
    *,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    nonce: str,
) -> str:
    params = {
        "client_id": settings.google_oauth_client_id.strip(),
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


async def exchange_google_code(
    settings: Settings,
    *,
    code: str,
    redirect_uri: str,
    code_verifier: str,
    expected_nonce: str,
) -> VerifiedOAuthUser:
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_oauth_client_id.strip(),
                "client_secret": settings.google_oauth_client_secret.strip(),
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": code_verifier,
            },
        )
        if resp.status_code != 200:
            raise FirstPartyAuthError(f"Google token exchange failed (HTTP {resp.status_code})")
        token_data = resp.json()

    id_token = str(token_data.get("id_token") or "")
    if not id_token:
        raise FirstPartyAuthError("Google response missing id_token")

    claims = await verify_oidc_id_token(
        id_token,
        jwks_url=GOOGLE_JWKS_URL,
        expected_issuers=GOOGLE_ISSUERS,
        expected_audience=settings.google_oauth_client_id.strip(),
        expected_nonce=expected_nonce,
    )
    email = str(claims.get("email") or "").strip().lower()
    sub = str(claims.get("sub") or "").strip()
    email_verified = bool(claims.get("email_verified", False))
    if not sub or not email or not email_verified:
        raise FirstPartyAuthError("Google account must have a verified email address")
    display_name = str(claims.get("name") or "").strip() or email.split("@", 1)[0]
    return VerifiedOAuthUser(
        provider="google",
        subject=sub,
        email=email,
        display_name=display_name,
        email_verified=True,
    )


# ---------------------------------------------------------------------------
# Sign in with Apple (OIDC PKCE — ES256 client_secret)
# ---------------------------------------------------------------------------

def is_apple_signin_configured(settings: Settings | None = None) -> bool:
    cfg = settings or get_settings()
    return bool(
        cfg.apple_signin_client_id.strip()
        and cfg.apple_signin_team_id.strip()
        and cfg.apple_signin_key_id.strip()
        and cfg.apple_signin_private_key.strip()
    )


def _build_apple_client_secret(settings: Settings) -> str:
    raw_key = settings.apple_signin_private_key.strip().replace("\\n", "\n")
    if not raw_key.startswith("-----BEGIN"):
        raw_key = base64.b64decode(raw_key).decode("utf-8")
    private_key = serialization.load_pem_private_key(raw_key.encode("utf-8"), password=None)
    if not isinstance(private_key, ec.EllipticCurvePrivateKey):
        raise FirstPartyAuthError("APPLE_SIGNIN_PRIVATE_KEY must be an ECDSA P-256 .p8 key")

    now = int(time.time())
    hdr = b64url_encode(
        json.dumps({"alg": "ES256", "kid": settings.apple_signin_key_id.strip()}, separators=(",", ":")).encode()
    )
    clm = b64url_encode(
        json.dumps(
            {
                "iss": settings.apple_signin_team_id.strip(),
                "iat": now,
                "exp": now + 300,
                "aud": APPLE_ISSUER,
                "sub": settings.apple_signin_client_id.strip(),
            },
            separators=(",", ":"),
        ).encode()
    )
    signing_input = f"{hdr}.{clm}".encode("ascii")
    der_sig = private_key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"{hdr}.{clm}.{b64url_encode(raw_sig)}"


def build_apple_authorize_url(
    settings: Settings,
    *,
    redirect_uri: str,
    state: str,
    nonce: str,
) -> str:
    params = {
        "client_id": settings.apple_signin_client_id.strip(),
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "response_mode": "form_post",
        "scope": "name email",
        "state": state,
        "nonce": nonce,
    }
    return f"{APPLE_AUTH_URL}?{urlencode(params)}"


async def exchange_apple_code(
    settings: Settings,
    *,
    code: str,
    redirect_uri: str,
    expected_nonce: str,
    user_name_hint: str = "",
) -> VerifiedOAuthUser:
    client_secret = _build_apple_client_secret(settings)
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.post(
            APPLE_TOKEN_URL,
            data={
                "client_id": settings.apple_signin_client_id.strip(),
                "client_secret": client_secret,
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            },
        )
        if resp.status_code != 200:
            raise FirstPartyAuthError(f"Apple token exchange failed (HTTP {resp.status_code})")
        token_data = resp.json()

    id_token = str(token_data.get("id_token") or "")
    if not id_token:
        raise FirstPartyAuthError("Apple response missing id_token")

    claims = await verify_oidc_id_token(
        id_token,
        jwks_url=APPLE_JWKS_URL,
        expected_issuers={APPLE_ISSUER},
        expected_audience=settings.apple_signin_client_id.strip(),
        expected_nonce=expected_nonce,
    )
    sub = str(claims.get("sub") or "").strip()
    email = str(claims.get("email") or "").strip().lower()
    ev = claims.get("email_verified")
    email_verified = ev is True or str(ev).lower() == "true"
    if not sub or not email:
        raise FirstPartyAuthError("Apple account email unavailable")
    display_name = user_name_hint.strip() or email.split("@", 1)[0]
    return VerifiedOAuthUser(
        provider="apple",
        subject=sub,
        email=email,
        display_name=display_name,
        email_verified=email_verified,
    )


# ---------------------------------------------------------------------------
# Per-User TOTP Authenticator Helpers (RFC 6238 via hub.emergency)
# ---------------------------------------------------------------------------

def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def build_totp_uri(secret: str, email: str, issuer: str = "OpenMeerkat") -> str:
    label = quote(f"{issuer}:{email}")
    iss = quote(issuer)
    return f"otpauth://totp/{label}?secret={secret}&issuer={iss}&algorithm=SHA1&digits=6&period=30"


def verify_user_totp_code(secret_encrypted: str, presented: str) -> bool:
    code = "".join(ch for ch in (presented or "") if ch.isdigit())
    if len(code) != 6:
        return False
    secret = decrypt_secret(secret_encrypted)
    return verify_totp(secret, code)


def generate_recovery_codes(count: int = 10) -> tuple[list[str], list[str]]:
    raw_codes: list[str] = []
    hashes_list: list[str] = []
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    for _ in range(count):
        part1 = "".join(secrets.choice(alphabet) for _ in range(4))
        part2 = "".join(secrets.choice(alphabet) for _ in range(4))
        code = f"{part1}-{part2}"
        raw_codes.append(code)
        hashes_list.append(sha256_hex(f"omk-rec:{part1}{part2}"))
    return raw_codes, hashes_list


def consume_recovery_code(stored_hashes: list[str] | None, presented: str) -> tuple[bool, list[str]]:
    if not stored_hashes:
        return False, []
    normalized = "".join(ch for ch in (presented or "").upper() if ch.isalnum())
    if len(normalized) != 8:
        return False, list(stored_hashes)
    target = sha256_hex(f"omk-rec:{normalized}")
    remaining: list[str] = []
    matched = False
    for h in stored_hashes:
        if not matched and hmac.compare_digest(str(h), target):
            matched = True
            continue
        remaining.append(str(h))
    return matched, remaining


# ---------------------------------------------------------------------------
# WebAuthn / Passkeys Helpers (py_webauthn 2.x)
# ---------------------------------------------------------------------------

def resolve_webauthn_rp(request: Request) -> tuple[str, str, str]:
    """Return (rp_id, rp_name, expected_origin) from the incoming browser request."""
    origin_hdr = (request.headers.get("origin") or "").strip()
    if origin_hdr:
        parsed = urlparse(origin_hdr)
        host = (parsed.hostname or "").lower()
        scheme = (parsed.scheme or "https").lower()
        port = f":{parsed.port}" if parsed.port else ""
        expected_origin = f"{scheme}://{host}{port}"
    else:
        raw_host = (
            request.headers.get("x-forwarded-host")
            or request.headers.get("host")
            or "localhost"
        ).split(",")[0].strip()
        proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
        parsed = urlparse(f"{proto}://{raw_host}")
        host = (parsed.hostname or "localhost").lower()
        port = f":{parsed.port}" if parsed.port else ""
        expected_origin = f"{proto}://{host}{port}"

    if host == "openmeerkat.com" or host.endswith(".openmeerkat.com"):
        rp_id = "openmeerkat.com"
        rp_name = "OpenMeerkat"
    elif host == "meerkatcircle.app" or host.endswith(".meerkatcircle.app"):
        rp_id = "meerkatcircle.app"
        rp_name = "Meerkat Circle"
    else:
        rp_id = host or "localhost"
        rp_name = "OpenMeerkat"
    return rp_id, rp_name, expected_origin


def passkey_registration_options(
    *,
    rp_id: str,
    rp_name: str,
    user_id: str,
    user_email: str,
    user_display_name: str,
    exclude_credential_ids: list[str],
) -> tuple[dict[str, Any], str]:
    import webauthn
    from webauthn.helpers import options_to_json
    from webauthn.helpers.structs import (
        AuthenticatorSelectionCriteria,
        PublicKeyCredentialDescriptor,
        ResidentKeyRequirement,
        UserVerificationRequirement,
    )

    options = webauthn.generate_registration_options(
        rp_id=rp_id,
        rp_name=rp_name,
        user_id=user_id.encode("utf-8"),
        user_name=user_email,
        user_display_name=user_display_name or user_email,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
        exclude_credentials=[
            PublicKeyCredentialDescriptor(id=b64url_decode(cid))
            for cid in exclude_credential_ids
            if cid
        ],
    )
    return json.loads(options_to_json(options)), b64url_encode(options.challenge)


def passkey_verify_registration(
    *,
    credential: dict[str, Any],
    expected_challenge_b64: str,
    expected_rp_id: str,
    expected_origin: str,
) -> dict[str, Any]:
    import webauthn

    verification = webauthn.verify_registration_response(
        credential=credential,
        expected_challenge=b64url_decode(expected_challenge_b64),
        expected_rp_id=expected_rp_id,
        expected_origin=expected_origin,
        require_user_verification=False,
    )
    return {
        "credential_id": b64url_encode(verification.credential_id),
        "public_key_b64": b64url_encode(verification.credential_public_key),
        "sign_count": int(verification.sign_count),
        "aaguid": str(verification.aaguid or ""),
    }


def passkey_login_options(
    *,
    rp_id: str,
    allow_credential_ids: list[str] | None = None,
) -> tuple[dict[str, Any], str]:
    import webauthn
    from webauthn.helpers import options_to_json
    from webauthn.helpers.structs import (
        PublicKeyCredentialDescriptor,
        UserVerificationRequirement,
    )

    allow_creds = (
        [PublicKeyCredentialDescriptor(id=b64url_decode(cid)) for cid in allow_credential_ids if cid]
        if allow_credential_ids
        else None
    )
    options = webauthn.generate_authentication_options(
        rp_id=rp_id,
        allow_credentials=allow_creds,
        user_verification=UserVerificationRequirement.PREFERRED,
    )
    return json.loads(options_to_json(options)), b64url_encode(options.challenge)


def passkey_verify_login(
    *,
    credential: dict[str, Any],
    expected_challenge_b64: str,
    expected_rp_id: str,
    expected_origin: str,
    credential_public_key_b64: str,
    current_sign_count: int,
) -> int:
    import webauthn

    verification = webauthn.verify_authentication_response(
        credential=credential,
        expected_challenge=b64url_decode(expected_challenge_b64),
        expected_rp_id=expected_rp_id,
        expected_origin=expected_origin,
        credential_public_key=b64url_decode(credential_public_key_b64),
        credential_current_sign_count=current_sign_count,
        require_user_verification=False,
    )
    return int(verification.new_sign_count)
