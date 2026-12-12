from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from app.settings import settings

APPLE_ISSUER = "https://appleid.apple.com"
APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"
_JWKS_CACHE_TTL_SECONDS = 3600
_SHA256_DER_PREFIX = (
    b"\x30\x31\x30\x0d\x06\x09\x60\x86\x48\x01\x65\x03\x04\x02\x01\x05\x00\x04\x20"
)

_cached_jwks: dict[str, Any] | None = None
_cached_jwks_at: float = 0.0


class AppleAuthError(ValueError):
    """Raised when a Sign in with Apple identity token is invalid or expired."""


@dataclass(frozen=True)
class AppleIdentityClaims:
    sub: str
    email: str | None
    email_verified: bool
    is_private_email: bool
    issuer: str
    audience: str


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _truthy_claim(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return False


def _fetch_apple_jwks(*, force_refresh: bool = False) -> dict[str, Any]:
    global _cached_jwks, _cached_jwks_at
    now = time.monotonic()
    if (
        not force_refresh
        and _cached_jwks is not None
        and (now - _cached_jwks_at) < _JWKS_CACHE_TTL_SECONDS
    ):
        return _cached_jwks
    try:
        resp = httpx.get(APPLE_JWKS_URL, timeout=8.0)
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        raise AppleAuthError("暂时无法获取 Apple 登录公钥，请稍后重试") from exc
    if not isinstance(data, dict) or not isinstance(data.get("keys"), list):
        raise AppleAuthError("Apple 登录公钥响应格式异常")
    _cached_jwks = data
    _cached_jwks_at = now
    return data


def _resolve_apple_jwk(kid: str, jwks: dict[str, Any] | None = None) -> dict[str, Any]:
    keyset = jwks if jwks is not None else _fetch_apple_jwks()
    keys = keyset.get("keys") if isinstance(keyset, dict) else None
    if isinstance(keys, list):
        for entry in keys:
            if isinstance(entry, dict) and entry.get("kid") == kid:
                return entry
    if jwks is None:
        refreshed = _fetch_apple_jwks(force_refresh=True)
        for entry in refreshed.get("keys", []):
            if isinstance(entry, dict) and entry.get("kid") == kid:
                return entry
    raise AppleAuthError("未找到匹配的 Apple 登录签名公钥")


def _verify_rs256_jwk(signing_input: bytes, signature: bytes, jwk_entry: dict[str, Any]) -> None:
    """RFC 8017 RSASSA-PKCS1-v1_5 SHA-256 verification against an RSA JWK."""
    if jwk_entry.get("kty") != "RSA" or not jwk_entry.get("n") or not jwk_entry.get("e"):
        raise AppleAuthError("Apple 登录公钥类型无效")
    n = int.from_bytes(_b64url_decode(str(jwk_entry["n"])), "big")
    e = int.from_bytes(_b64url_decode(str(jwk_entry["e"])), "big")
    key_bytes = (n.bit_length() + 7) // 8
    if key_bytes < 256 or len(signature) != key_bytes:
        raise AppleAuthError("Apple 登录凭据签名长度无效")
    sig_int = int.from_bytes(signature, "big")
    if sig_int >= n:
        raise AppleAuthError("Apple 登录凭据签名越界")
    em = pow(sig_int, e, n).to_bytes(key_bytes, "big")
    digest_info = _SHA256_DER_PREFIX + hashlib.sha256(signing_input).digest()
    pad_len = key_bytes - len(digest_info) - 3
    if pad_len < 8:
        raise AppleAuthError("Apple 登录公钥强度不足")
    expected_em = b"\x00\x01" + (b"\xff" * pad_len) + b"\x00" + digest_info
    if not hmac.compare_digest(em, expected_em):
        raise AppleAuthError("Apple 登录凭据签名校验失败")


def verify_apple_identity_token(
    identity_token: str,
    *,
    verify_signature: bool | None = None,
    jwks: dict[str, Any] | None = None,
) -> AppleIdentityClaims:
    """Validate a Sign in with Apple OIDC identityToken JWT."""
    parts = identity_token.strip().split(".")
    if len(parts) != 3:
        raise AppleAuthError("Apple 登录凭据格式无效")

    try:
        header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
        payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except Exception as exc:
        raise AppleAuthError("无法解析 Apple 登录凭据") from exc

    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise AppleAuthError("Apple 登录凭据载荷无效")

    expected_aud = settings.ios_bundle_id.strip()
    default_verify = (
        settings.env.strip().lower() == "production"
        if settings.apple_signin_verify_jwt is None
        else settings.apple_signin_verify_jwt
    )
    should_verify = default_verify if verify_signature is None else verify_signature

    if should_verify:
        if str(header.get("alg") or "") != "RS256":
            raise AppleAuthError("Apple 登录凭据算法必须为 RS256")
        kid = str(header.get("kid") or "").strip()
        if not kid:
            raise AppleAuthError("Apple 登录凭据缺少密钥标识 (kid)")
        jwk_entry = _resolve_apple_jwk(kid, jwks=jwks)
        try:
            sig_bytes = _b64url_decode(parts[2])
        except Exception as exc:
            raise AppleAuthError("无法解码 Apple 登录凭据签名") from exc
        signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
        _verify_rs256_jwk(signing_input, sig_bytes, jwk_entry)

    issuer = str(payload.get("iss") or "").strip()
    if issuer != APPLE_ISSUER:
        raise AppleAuthError("Apple 登录凭据签发方不匹配")
    raw_aud = payload.get("aud")
    audiences = (
        [str(item).strip() for item in raw_aud]
        if isinstance(raw_aud, list)
        else [str(raw_aud or "").strip()]
    )
    if expected_aud not in audiences:
        raise AppleAuthError("Apple 登录凭据 Bundle ID 不匹配")
    exp_raw = payload.get("exp")
    try:
        exp_ts = int(exp_raw)
    except (TypeError, ValueError) as exc:
        raise AppleAuthError("Apple 登录凭据缺少有效期") from exc
    if exp_ts <= int(datetime.now(UTC).timestamp()):
        raise AppleAuthError("Apple 登录凭据已过期，请重新授权")

    sub = str(payload.get("sub") or "").strip()
    if not sub or len(sub) > 128:
        raise AppleAuthError("Apple 登录凭据缺少用户唯一标识")

    raw_email = payload.get("email")
    email = (
        str(raw_email).strip().lower()
        if isinstance(raw_email, str) and raw_email.strip()
        else None
    )
    email_verified = _truthy_claim(payload.get("email_verified")) if email else False
    is_private_email = _truthy_claim(payload.get("is_private_email"))

    aud_val = payload.get("aud")
    aud_str = expected_aud if isinstance(aud_val, list) else str(aud_val or expected_aud)

    return AppleIdentityClaims(
        sub=sub,
        email=email,
        email_verified=email_verified,
        is_private_email=is_private_email,
        issuer=APPLE_ISSUER,
        audience=aud_str,
    )
