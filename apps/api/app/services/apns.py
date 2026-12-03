from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

import jwt
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import DevicePushToken
from app.settings import settings

logger = logging.getLogger(__name__)

APNS_PROD_HOST = "https://api.push.apple.com"
APNS_SANDBOX_HOST = "https://api.sandbox.push.apple.com"
_TOKEN_CACHE: dict[str, tuple[str, float]] = {}
_TOKEN_TTL_SECONDS = 45 * 60


@dataclass(frozen=True)
class ApnsSendResult:
    ok: bool
    status_code: int
    invalid_token: bool = False
    reason: str | None = None


def _normalized_pem(raw: str) -> str:
    return raw.replace("\\n", "\n").strip()


def build_apns_jwt(*, now: float | None = None) -> str:
    current = int(now if now is not None else time.time())
    cache_key = f"{settings.apns_team_id}:{settings.apns_key_id}"
    cached = _TOKEN_CACHE.get(cache_key)
    if cached is not None and (current - cached[1]) < _TOKEN_TTL_SECONDS:
        return cached[0]

    token = jwt.encode(
        {"iss": settings.apns_team_id.strip(), "iat": current},
        _normalized_pem(settings.apns_private_key_pem),
        algorithm="ES256",
        headers={"alg": "ES256", "kid": settings.apns_key_id.strip()},
    )
    _TOKEN_CACHE[cache_key] = (token, float(current))
    return token


def build_apns_payload(
    *,
    title: str,
    body: str,
    route: str = "/notifications",
    badge: int | None = None,
) -> dict[str, Any]:
    aps: dict[str, Any] = {
        "alert": {"title": title, "body": body},
        "sound": "default",
    }
    if badge is not None:
        aps["badge"] = max(0, int(badge))
    return {"aps": aps, "route": route}


def send_apns_push(
    *,
    device_token: str,
    environment: str,
    payload: dict[str, Any],
    auth_jwt: str | None = None,
    http_client: Any = None,
) -> ApnsSendResult:
    host = APNS_SANDBOX_HOST if environment == "sandbox" else APNS_PROD_HOST
    url = f"{host}/3/device/{device_token}"
    bearer = auth_jwt or build_apns_jwt()
    headers = {
        "authorization": f"bearer {bearer}",
        "apns-topic": settings.ios_bundle_id.strip(),
        "apns-push-type": "alert",
        "apns-priority": "10",
    }

    if http_client is not None:
        resp = http_client.post(url, json=payload, headers=headers, timeout=10.0)
    else:
        import httpx

        with httpx.Client(http2=True, timeout=10.0) as client:
            resp = client.post(url, json=payload, headers=headers)

    if resp.status_code == 200:
        return ApnsSendResult(ok=True, status_code=200)

    reason: str | None = None
    try:
        reason = resp.json().get("reason")
    except Exception:
        reason = None

    invalid = resp.status_code == 410 or reason in {"BadDeviceToken", "Unregistered"}
    return ApnsSendResult(
        ok=False,
        status_code=resp.status_code,
        invalid_token=invalid,
        reason=reason,
    )


def dispatch_user_alert_pushes(
    session: Session,
    *,
    user_id: int,
    title: str,
    body: str,
    route: str = "/notifications",
    badge: int | None = None,
    sender=send_apns_push,
) -> int:
    if not settings.apns_configured and sender is send_apns_push:
        return 0

    devices = session.scalars(
        select(DevicePushToken).where(
            DevicePushToken.user_id == user_id,
            DevicePushToken.platform == "ios",
        )
    ).all()
    if not devices:
        return 0

    payload = build_apns_payload(title=title, body=body, route=route, badge=badge)
    sent = 0
    invalid_ids: list[int] = []
    for device in devices:
        try:
            res = sender(
                device_token=device.push_token,
                environment=device.environment,
                payload=payload,
            )
        except Exception:
            logger.exception(
                "APNs dispatch failed for user=%s device=%s", user_id, device.device_id
            )
            continue
        if res.ok:
            sent += 1
        elif res.invalid_token:
            invalid_ids.append(device.id)
        else:
            logger.warning(
                "APNs rejected push for user=%s status=%s reason=%s",
                user_id,
                res.status_code,
                res.reason,
            )

    if invalid_ids:
        session.execute(delete(DevicePushToken).where(DevicePushToken.id.in_(invalid_ids)))
    return sent
