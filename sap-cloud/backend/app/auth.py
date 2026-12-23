from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
import time
from typing import Any

import httpx


@dataclass(frozen=True)
class AuthContext:
    user_id: str
    role: str
    tenant_id: str
    auth_mode: str


class AuthError(Exception):
    """Raised when Bearer authentication fails (maps to HTTP 401 RFC 9457)."""


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def create_hs256_jwt(payload: dict[str, Any], secret: str) -> str:
    """Create a compact HS256 JWT (for tests and local OIDC simulation)."""
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    body = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header}.{body}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header}.{body}.{_b64url_encode(sig)}"


def verify_hs256_jwt(token: str, secret: str, audience: str | None = None, issuer: str | None = None) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise AuthError("Malformed JWT token.")
    header_b, payload_b, sig_b = parts
    try:
        header = json.loads(_b64url_decode(header_b))
    except Exception as exc:
        raise AuthError("Invalid JWT header.") from exc
    if header.get("alg") != "HS256":
        raise AuthError(f"Unsupported JWT algorithm '{header.get('alg')}'.")

    signing_input = f"{header_b}.{payload_b}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        actual_sig = _b64url_decode(sig_b)
    except Exception as exc:
        raise AuthError("Invalid JWT signature encoding.") from exc
    if not hmac.compare_digest(expected_sig, actual_sig):
        raise AuthError("Invalid JWT signature.")

    try:
        claims = json.loads(_b64url_decode(payload_b))
    except Exception as exc:
        raise AuthError("Invalid JWT payload.") from exc

    now = time.time()
    exp = claims.get("exp")
    if exp is not None and float(exp) < now:
        raise AuthError("JWT token has expired.")
    if issuer and claims.get("iss") != issuer:
        raise AuthError("JWT issuer mismatch.")
    if audience:
        aud = claims.get("aud")
        if isinstance(aud, list):
            if audience not in aud:
                raise AuthError("JWT audience mismatch.")
        elif aud != audience:
            raise AuthError("JWT audience mismatch.")
    return claims


def authenticate_request(
    authorization: str | None = None,
    x_user_id: str = "anonymous",
    x_user_role: str = "modeler",
    x_tenant_id: str = "default",
) -> AuthContext:
    """Resolve AuthContext from OIDC Bearer token or header_dev mode."""
    mode = os.getenv("SAP_AUTH_MODE", "header_dev").strip().lower()
    if mode in ("", "header_dev"):
        return AuthContext(
            user_id=(x_user_id or "anonymous").strip(),
            role=(x_user_role or "modeler").strip().lower(),
            tenant_id=(x_tenant_id or "default").strip(),
            auth_mode="header_dev",
        )

    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthError("Missing Authorization: Bearer <token> header.")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise AuthError("Empty Bearer token.")

    if mode == "oidc_hs256":
        secret = os.getenv("SAP_OIDC_HS256_SECRET", "").strip()
        if not secret:
            raise AuthError("SAP_OIDC_HS256_SECRET is not configured.")
        claims = verify_hs256_jwt(
            token,
            secret=secret,
            audience=os.getenv("SAP_OIDC_AUDIENCE", "").strip() or None,
            issuer=os.getenv("SAP_OIDC_ISSUER", "").strip() or None,
        )
        return AuthContext(
            user_id=str(claims.get("sub", "unknown")),
            role=str(claims.get("role", "modeler")).lower(),
            tenant_id=str(claims.get("tenant_id", "default")),
            auth_mode="oidc_hs256",
        )

    if mode == "oidc_userinfo":
        userinfo_url = os.getenv("SAP_OIDC_USERINFO_URL", "").strip()
        if not userinfo_url:
            raise AuthError("SAP_OIDC_USERINFO_URL is not configured.")
        try:
            resp = httpx.get(userinfo_url, headers={"Authorization": f"Bearer {token}"}, timeout=5.0)
        except httpx.HTTPError as exc:
            raise AuthError(f"OIDC userinfo request failed: {exc}") from exc
        if resp.status_code != 200:
            raise AuthError("OIDC provider rejected Bearer token.")
        claims = resp.json()
        return AuthContext(
            user_id=str(claims.get("sub", "unknown")),
            role=str(claims.get("role", "modeler")).lower(),
            tenant_id=str(claims.get("tenant_id", "default")),
            auth_mode="oidc_userinfo",
        )

    raise AuthError(f"Unsupported SAP_AUTH_MODE '{mode}'.")
