from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.v1.plans import apple_product_ids
from app.db import get_session
from app.db.models import ConversionEvent, DevicePushToken, User
from app.security import get_current_admin, get_current_user, get_optional_user
from app.services.markets import parse_supported_markets
from app.services.rate_limit import check_rate_limit, client_ip, rate_limit_key
from app.settings import settings

router = APIRouter(tags=["mobile"])


class AppFeatureFlags(BaseModel):
    show_redeem_entry: bool
    registration_invite_required: bool = False
    apple_sign_in_enabled: bool = True


class AppConfigOut(BaseModel):
    ios_min_version: str
    ios_latest_version: str
    maintenance_notice: str
    apple_member_product_id: str
    apple_member_product_ids: list[str]
    apple_subscription_mode: str
    ios_member_price_cny: float
    api_version: str
    server_time: str
    supported_markets: list[str] = Field(default_factory=lambda: ["CN"])
    features: AppFeatureFlags


class PushTokenRegisterRequest(BaseModel):
    device_id: str = Field(min_length=4, max_length=64)
    push_token: str = Field(min_length=16, max_length=256)
    platform: Literal["ios"] = "ios"
    environment: Literal["production", "sandbox"] = "production"


class PushTokenOut(BaseModel):
    registered: bool
    device_id: str
    platform: str
    environment: str


class PushTokenDeleteOut(BaseModel):
    deleted: bool
    device_id: str


@router.get("/app/config", response_model=AppConfigOut, summary="移动端全局配置与版本门控")
def get_app_config() -> AppConfigOut:
    return AppConfigOut(
        ios_min_version=settings.ios_min_version,
        ios_latest_version=settings.ios_latest_version,
        maintenance_notice=settings.ios_maintenance_notice,
        apple_member_product_id=settings.ios_member_monthly_product_id,
        apple_member_product_ids=apple_product_ids(),
        apple_subscription_mode=settings.ios_subscription_mode,
        ios_member_price_cny=settings.ios_member_monthly_price_cny,
        api_version=settings.version,
        server_time=datetime.now(UTC).isoformat(),
        supported_markets=parse_supported_markets(settings.supported_markets),
        features=AppFeatureFlags(
            show_redeem_entry=settings.ios_show_redeem_entry,
            registration_invite_required=settings.registration_invite_required,
            apple_sign_in_enabled=True,
        ),
    )


@router.post(
    "/devices/push-token",
    response_model=PushTokenOut,
    summary="注册或更新设备 APNs 推送令牌",
)
def register_push_token(
    payload: PushTokenRegisterRequest,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> PushTokenOut:
    row = session.scalar(
        select(DevicePushToken).where(
            DevicePushToken.user_id == user.id,
            DevicePushToken.device_id == payload.device_id,
        )
    )
    if row is None:
        row = DevicePushToken(
            user_id=user.id,
            device_id=payload.device_id,
            platform=payload.platform,
            push_token=payload.push_token,
            environment=payload.environment,
        )
        session.add(row)
    else:
        row.platform = payload.platform
        row.push_token = payload.push_token
        row.environment = payload.environment
    session.commit()
    return PushTokenOut(
        registered=True,
        device_id=row.device_id,
        platform=row.platform,
        environment=row.environment,
    )


@router.delete(
    "/devices/push-token/{device_id}",
    response_model=PushTokenDeleteOut,
    summary="解绑设备 APNs 推送令牌",
)
def delete_push_token(
    device_id: str,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> PushTokenDeleteOut:
    result = session.execute(
        delete(DevicePushToken).where(
            DevicePushToken.user_id == user.id,
            DevicePushToken.device_id == device_id,
        )
    )
    session.commit()
    return PushTokenDeleteOut(deleted=(result.rowcount or 0) > 0, device_id=device_id)


ConversionEventName = Literal[
    "paywall_view",
    "trial_claimed",
    "purchase_clicked",
    "purchase_succeeded",
]

FUNNEL_STEPS: tuple[ConversionEventName, ...] = (
    "paywall_view",
    "trial_claimed",
    "purchase_clicked",
    "purchase_succeeded",
)


class ConversionEventIn(BaseModel):
    event_name: ConversionEventName
    device_id: str | None = Field(default=None, max_length=64)
    entry_point: str | None = Field(default=None, max_length=64)
    feature: str | None = Field(default=None, max_length=32)
    plan_id: str | None = Field(default=None, max_length=32)
    platform: Literal["ios", "web"] = "ios"


class ConversionEventOut(BaseModel):
    recorded: bool
    id: int


class FunnelStepOut(BaseModel):
    event_name: str
    total_events: int
    unique_actors: int


class EntryPointBreakdownOut(BaseModel):
    entry_point: str
    paywall_views: int
    trials_claimed: int
    purchases_clicked: int
    purchases_succeeded: int


class ConversionFunnelSummaryOut(BaseModel):
    days: int
    since: str
    steps: list[FunnelStepOut]
    by_entry_point: list[EntryPointBreakdownOut]


@router.post(
    "/analytics/events",
    response_model=ConversionEventOut,
    summary="上报付费转化漏斗事件（不含个人隐私或持仓金额）",
)
def record_conversion_event(
    payload: ConversionEventIn,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User | None, Depends(get_optional_user)],
) -> ConversionEventOut:
    limiter_subject = f"u:{user.id}" if user is not None else f"ip:{client_ip(request)}"
    check_rate_limit(
        session,
        key=rate_limit_key("conversion_event", limiter_subject),
        limit=120,
        window_seconds=60,
        message="事件上报过于频繁，请稍后再试",
    )
    row = ConversionEvent(
        event_name=payload.event_name,
        user_id=user.id if user is not None else None,
        device_id=payload.device_id.strip() if payload.device_id else None,
        entry_point=payload.entry_point.strip() if payload.entry_point else None,
        feature=payload.feature.strip() if payload.feature else None,
        plan_id=payload.plan_id.strip() if payload.plan_id else None,
        platform=payload.platform,
        extra={},
    )
    session.add(row)
    session.commit()
    return ConversionEventOut(recorded=True, id=row.id)


@router.get(
    "/admin/analytics/funnel",
    response_model=ConversionFunnelSummaryOut,
    summary="管理端查询核心付费转化漏斗汇总",
)
def get_conversion_funnel(
    session: Annotated[Session, Depends(get_session)],
    _admin: Annotated[User, Depends(get_current_admin)],
    days: int = Query(default=7, ge=1, le=90),
) -> ConversionFunnelSummaryOut:
    since_dt = datetime.now(UTC) - timedelta(days=days)
    rows = session.execute(
        select(
            ConversionEvent.event_name,
            ConversionEvent.user_id,
            ConversionEvent.device_id,
            ConversionEvent.entry_point,
        ).where(ConversionEvent.created_at >= since_dt)
    ).all()

    step_totals: dict[str, int] = {name: 0 for name in FUNNEL_STEPS}
    step_actors: dict[str, set[str]] = {name: set() for name in FUNNEL_STEPS}
    entry_counts: dict[str, dict[str, int]] = {}

    for idx, (event_name, user_id, device_id, entry_point) in enumerate(rows):
        if event_name not in step_totals:
            continue
        step_totals[event_name] += 1
        actor = (
            f"u:{user_id}"
            if user_id is not None
            else f"d:{device_id}"
            if device_id
            else f"anon:{idx}"
        )
        step_actors[event_name].add(actor)

        ep_key = entry_point or "unknown"
        bucket = entry_counts.setdefault(ep_key, {name: 0 for name in FUNNEL_STEPS})
        bucket[event_name] += 1

    steps = [
        FunnelStepOut(
            event_name=name,
            total_events=step_totals[name],
            unique_actors=len(step_actors[name]),
        )
        for name in FUNNEL_STEPS
    ]
    by_entry_point = [
        EntryPointBreakdownOut(
            entry_point=ep,
            paywall_views=counts["paywall_view"],
            trials_claimed=counts["trial_claimed"],
            purchases_clicked=counts["purchase_clicked"],
            purchases_succeeded=counts["purchase_succeeded"],
        )
        for ep, counts in sorted(
            entry_counts.items(),
            key=lambda item: (-item[1]["paywall_view"], item[0]),
        )
    ]
    return ConversionFunnelSummaryOut(
        days=days,
        since=since_dt.isoformat(),
        steps=steps,
        by_entry_point=by_entry_point,
    )
