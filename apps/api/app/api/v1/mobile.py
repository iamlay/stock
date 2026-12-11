from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.v1.plans import apple_product_ids
from app.db import get_session
from app.db.models import DevicePushToken, User
from app.security import get_current_user
from app.settings import settings

router = APIRouter(tags=["mobile"])


class AppFeatureFlags(BaseModel):
    show_redeem_entry: bool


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
        features=AppFeatureFlags(show_redeem_entry=settings.ios_show_redeem_entry),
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
