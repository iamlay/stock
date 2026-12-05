from __future__ import annotations

import logging
from urllib.parse import urlparse

import httpx

from app.settings import settings

logger = logging.getLogger(__name__)

USER_AGENT = "StockLab/0.1 (+https://stock.iamlay.com)"


class SmsNotConfigured(RuntimeError):
    pass


class SmsSendError(RuntimeError):
    pass


def _mask_phone(phone: str) -> str:
    return f"{phone[:3]}****{phone[-4:]}" if len(phone) >= 7 else "***"


def _send_spug(phone: str, code: str, ttl_minutes: int) -> None:
    url = settings.spug_sms_url.strip()
    if not url:
        raise SmsNotConfigured("STOCKLAB_SPUG_SMS_URL is not configured")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise SmsNotConfigured("STOCKLAB_SPUG_SMS_URL must be a valid http(s) URL")

    params = {
        "to": phone,
        "code": code,
        "number": str(ttl_minutes),
    }
    try:
        response = httpx.get(
            url,
            params=params,
            headers={"Accept": "application/json", "User-Agent": USER_AGENT},
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        logger.warning("spug sms network error phone=%s err=%s", _mask_phone(phone), exc)
        raise SmsSendError("短信通道暂时不可达，请稍后再试") from exc

    if response.status_code >= 300:
        logger.warning(
            "spug sms http error phone=%s status=%s body=%s",
            _mask_phone(phone),
            response.status_code,
            response.text[:200],
        )
        raise SmsSendError("短信发送失败，请稍后再试")

    try:
        payload = response.json()
    except ValueError:
        payload = {}

    if isinstance(payload, dict) and payload.get("code") not in (None, 200, "200", 0, "0"):
        msg = str(payload.get("msg") or payload.get("message") or "unknown error")[:200]
        logger.warning(
            "spug sms rejected phone=%s code=%s msg=%s",
            _mask_phone(phone),
            payload.get("code"),
            msg,
        )
        raise SmsSendError("短信发送失败，请稍后再试")

    logger.info("spug sms sent phone=%s ttl_min=%s", _mask_phone(phone), ttl_minutes)


def send_sms_verification_code(phone: str, code: str, *, ttl_minutes: int = 5) -> None:
    if settings.auth_dev_mode:
        logger.info(
            "sms dev mode phone=%s code=%s ttl_min=%s",
            _mask_phone(phone),
            code,
            ttl_minutes,
        )
        return
    if not settings.sms_configured:
        raise SmsNotConfigured("SMS provider is not configured")

    provider = settings.sms_provider.strip().lower()
    if provider == "spug":
        _send_spug(phone, code, ttl_minutes)
    else:
        raise SmsNotConfigured(f"unknown sms provider: {provider}")
