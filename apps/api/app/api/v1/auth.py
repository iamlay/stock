from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_session
from app.db.models import (
    AppleSubscription,
    DevicePushToken,
    DividendEntitlement,
    DividendReceipt,
    InviteUsage,
    PortfolioAccount,
    PortfolioAuditEvent,
    PortfolioDeletion,
    PortfolioEntry,
    PortfolioPrivacyAcceptance,
    PortfolioReviewRange,
    RefreshToken,
    StockWatchlist,
    User,
    UserNotification,
    WatchlistItem,
    WatchlistTarget,
)
from app.security import (
    clear_auth_cookie,
    create_access_token,
    create_action_token,
    decode_action_token,
    generate_code,
    generate_refresh_token,
    get_current_user,
    get_optional_user,
    hash_password,
    hash_refresh_token,
    set_auth_cookie,
    verify_code,
    verify_password,
)
from app.services.apple_auth import AppleAuthError, verify_apple_identity_token
from app.services.apple_iap import apple_account_token_for_user
from app.services.email import (
    EmailNotConfigured,
    EmailSendError,
    send_password_reset_email,
    send_verification_email,
)
from app.services.invites import consume_invite_code
from app.services.membership import (
    TrialUnavailable,
    entitlements_for,
    is_member,
    lock_user,
    redeem_code,
    start_trial,
)
from app.services.rate_limit import check_rate_limit, client_ip, rate_limit_key
from app.services.sms import SmsNotConfigured, SmsSendError, send_sms_verification_code
from app.settings import settings

router = APIRouter(tags=["auth"])
logger = logging.getLogger(__name__)


class SmsRequest(BaseModel):
    phone: str = Field(pattern=r"^1[3-9]\d{9}$")


class SmsResponse(BaseModel):
    sent: bool
    expires_in: int
    dev_code: str | None = None


class LoginRequest(BaseModel):
    phone: str = Field(pattern=r"^1[3-9]\d{9}$")
    code: str = Field(min_length=6, max_length=6)
    device_id: str | None = Field(default=None, max_length=64)
    device_name: str | None = Field(default=None, max_length=64)


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    invite_code: str | None = Field(default=None, max_length=64)
    phone: str | None = Field(default=None, pattern=r"^1[3-9]\d{9}$")
    next_path: str | None = Field(default=None, max_length=2048)


class BindPhoneRequest(BaseModel):
    phone: str = Field(pattern=r"^1[3-9]\d{9}$")
    password: str = Field(min_length=8, max_length=128)


class EmailLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    device_id: str | None = Field(default=None, max_length=64)
    device_name: str | None = Field(default=None, max_length=64)


class AppleLoginRequest(BaseModel):
    identity_token: str = Field(min_length=20, max_length=8192)
    email: EmailStr | None = None
    full_name: str | None = Field(default=None, max_length=64)
    invite_code: str | None = Field(default=None, max_length=64)
    device_id: str | None = Field(default=None, max_length=64)
    device_name: str | None = Field(default=None, max_length=64)


class UserOut(BaseModel):
    id: int
    phone: str | None
    email: str | None
    email_verified: bool
    has_password: bool = True
    role: str
    plan: str
    plan_expires_at: str | None
    is_member: bool
    entitlements: dict
    apple_account_token: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    expires_in: int
    token_type: str = "bearer"
    user: UserOut


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=256)
    device_id: str | None = Field(default=None, max_length=64)
    device_name: str | None = Field(default=None, max_length=64)


class LogoutRequest(BaseModel):
    refresh_token: str | None = Field(default=None, max_length=256)
    device_id: str | None = Field(default=None, max_length=64)
    all_devices: bool = False


class LogoutResponse(BaseModel):
    logged_out: bool


class DeleteAccountRequest(BaseModel):
    password: str | None = Field(default=None, max_length=128)
    confirm_text: str = Field(min_length=1, max_length=32)


class DeleteAccountResponse(BaseModel):
    deleted: bool


class RegisterResponse(BaseModel):
    email: EmailStr
    verification_sent: bool
    dev_verification_token: str | None = None


class ResendVerificationRequest(BaseModel):
    email: EmailStr
    next_path: str | None = Field(default=None, max_length=2048)


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=10)


class VerifyEmailResponse(BaseModel):
    verified: bool
    email: EmailStr


class ResendVerificationResponse(BaseModel):
    sent: bool
    dev_verification_token: str | None = None


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ForgotPasswordResponse(BaseModel):
    sent: bool
    dev_reset_token: str | None = None


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10)
    password: str = Field(min_length=8, max_length=128)


class ResetPasswordResponse(BaseModel):
    reset: bool


class RedeemRequest(BaseModel):
    code: str = Field(min_length=4, max_length=24)


class RedeemResponse(BaseModel):
    code: str
    plan: str
    plan_expires_at: str | None
    duration_days: int


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        phone=user.phone,
        email=user.email,
        email_verified=user.email_verified_at is not None,
        has_password=bool(user.password_hash),
        role=user.role,
        plan=user.plan,
        plan_expires_at=entitlements_for(user)["expires_at"],
        is_member=is_member(user),
        entitlements=entitlements_for(user),
        apple_account_token=apple_account_token_for_user(user.id),
    )


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _issue_refresh_token(
    session: Session,
    user: User,
    *,
    device_id: str | None = None,
    device_name: str | None = None,
) -> tuple[str, RefreshToken]:
    raw_token, token_hash = generate_refresh_token()
    now = datetime.now(UTC)
    row = RefreshToken(
        user_id=user.id,
        token_hash=token_hash,
        device_id=device_id,
        device_name=device_name,
        expires_at=now + timedelta(days=settings.refresh_token_ttl_days),
        last_used_at=now,
    )
    session.add(row)
    return raw_token, row


def _token_response(
    user: User,
    response: Response | None = None,
    *,
    refresh_token: str | None = None,
) -> TokenResponse:
    token = create_access_token(user)
    if response is not None:
        set_auth_cookie(response, token)
    return TokenResponse(
        access_token=token,
        refresh_token=refresh_token,
        expires_in=settings.jwt_ttl_minutes * 60,
        user=_user_out(user),
    )


def _send_verification(user: User, next_path: str | None = None) -> tuple[bool, str | None]:
    if not user.email:
        return False, None
    token = create_action_token(user, "verify_email", 60 * 24)
    try:
        send_verification_email(user.email, token, next_path)
    except EmailNotConfigured:
        logger.warning(
            "SMTP not configured; set STOCKLAB_SMTP_HOST and STOCKLAB_SMTP_FROM"
        )
        return False, None
    except EmailSendError:
        logger.exception("verification email delivery failed for %s", user.email)
        return False, None
    return True, token if settings.auth_dev_mode else None


@router.post("/auth/sms-code", response_model=SmsResponse, summary="发送登录验证码")
def send_sms_code(
    payload: SmsRequest,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> SmsResponse:
    """Dev mode returns the code; production dispatches through the configured SMS provider."""
    check_rate_limit(
        session,
        key=rate_limit_key("sms_phone_cooldown", payload.phone),
        limit=1,
        window_seconds=60,
        message="请求过于频繁，请 60 秒后再试",
    )
    check_rate_limit(
        session,
        key=rate_limit_key("sms_phone", payload.phone),
        limit=5,
        window_seconds=3600,
        message="该手机号验证码发送过于频繁，请稍后再试",
    )
    check_rate_limit(
        session,
        key=rate_limit_key("sms_ip", client_ip(request)),
        limit=15,
        window_seconds=3600,
        message="验证码发送过于频繁，请稍后再试",
    )

    code = generate_code(payload.phone)
    try:
        send_sms_verification_code(payload.phone, code, ttl_minutes=5)
    except SmsNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="短信服务未配置",
        ) from exc
    except SmsSendError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return SmsResponse(
        sent=True,
        expires_in=300,
        dev_code=code if settings.auth_dev_mode else None,
    )


@router.post("/auth/login", response_model=TokenResponse, summary="手机号登录")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
) -> TokenResponse:
    check_rate_limit(
        session,
        key=rate_limit_key("phone_login_ip", client_ip(request)),
        limit=30,
        window_seconds=900,
        message="登录尝试过于频繁，请稍后再试",
    )
    if not verify_code(payload.phone, payload.code):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid verification code",
        )

    user = session.scalar(select(User).where(User.phone == payload.phone))
    if user is None:
        user = User(phone=payload.phone, role="member")
        session.add(user)
    if user.email is not None and user.email_verified_at is None:
        raise HTTPException(status_code=403, detail="请先验证邮箱后再登录")
    user.last_login_at = datetime.now(UTC)
    session.flush()
    raw_refresh, _ = _issue_refresh_token(
        session,
        user,
        device_id=payload.device_id,
        device_name=payload.device_name,
    )
    session.commit()
    session.refresh(user)

    return _token_response(user, response, refresh_token=raw_refresh)


@router.post("/auth/register", response_model=RegisterResponse, summary="邮箱注册")
def register(
    payload: RegisterRequest,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> RegisterResponse:
    email = str(payload.email).strip().lower()
    phone = payload.phone or None
    check_rate_limit(
        session,
        key=rate_limit_key("register_ip", client_ip(request)),
        limit=20,
        window_seconds=3600,
        message="注册过于频繁，请稍后再试",
    )
    check_rate_limit(
        session,
        key=rate_limit_key("register_email", email),
        limit=3,
        window_seconds=3600,
        message="该邮箱注册过于频繁，请稍后再试",
    )
    existing = session.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(status_code=409, detail="该邮箱已注册")
    if phone:
        phone_owner = session.scalar(select(User).where(User.phone == phone))
        if phone_owner is not None:
            raise HTTPException(status_code=409, detail="该手机号已绑定其他账号")

    invite_ok = False
    used_invite = None
    if payload.invite_code:
        if settings.registration_invite_code and hmac.compare_digest(
            payload.invite_code, settings.registration_invite_code
        ):
            invite_ok = True
        else:
            try:
                used_invite = consume_invite_code(
                    session,
                    payload.invite_code,
                    email=email,
                    phone=phone,
                )
                invite_ok = True
            except ValueError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
    if settings.registration_invite_required and not invite_ok:
        raise HTTPException(status_code=403, detail="需要邀请码")
    if settings.registration_invite_code and not invite_ok:
        raise HTTPException(status_code=403, detail="邀请码无效")

    user = User(
        email=email,
        phone=phone,
        password_hash=hash_password(payload.password),
        role="member",
        plan="free",
        last_login_at=datetime.now(UTC),
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="该邮箱已注册") from exc
    session.refresh(user)

    sent, dev_token = _send_verification(user, payload.next_path)
    if not sent:
        session.delete(user)
        session.commit()
        if not settings.email_configured:
            raise HTTPException(
                status_code=503,
                detail="邮箱服务未配置：请设置 STOCKLAB_SMTP_HOST 和 STOCKLAB_SMTP_FROM",
            )
        raise HTTPException(
            status_code=503,
            detail="验证邮件发送失败：请检查 SMTP 授权码、端口和发件人",
        )
    if used_invite is not None:
        session.add(
            InviteUsage(
                code=used_invite.code,
                user_id=user.id,
                email=email,
                phone=phone,
                ip=client_ip(request),
            )
        )
        session.commit()

    return RegisterResponse(
        email=email,
        verification_sent=True,
        dev_verification_token=dev_token,
    )


@router.post("/auth/login/email", response_model=TokenResponse, summary="邮箱密码登录")
def login_email(
    payload: EmailLoginRequest,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
) -> TokenResponse:
    email = str(payload.email).strip().lower()
    check_rate_limit(
        session,
        key=rate_limit_key("email_login_ip", client_ip(request)),
        limit=30,
        window_seconds=900,
        message="登录尝试过于频繁，请稍后再试",
    )
    check_rate_limit(
        session,
        key=rate_limit_key("email_login_account", email),
        limit=10,
        window_seconds=900,
        message="该账号登录尝试过于频繁，请稍后再试",
    )
    user = session.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="邮箱或密码错误",
        )
    if user.email_verified_at is None:
        raise HTTPException(status_code=403, detail="请先验证邮箱后再登录")
    user.last_login_at = datetime.now(UTC)
    raw_refresh, _ = _issue_refresh_token(
        session,
        user,
        device_id=payload.device_id,
        device_name=payload.device_name,
    )
    session.commit()
    session.refresh(user)
    return _token_response(user, response, refresh_token=raw_refresh)


@router.post("/auth/refresh", response_model=TokenResponse, summary="刷新访问令牌")
def refresh_access_token(
    payload: RefreshTokenRequest,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
) -> TokenResponse:
    check_rate_limit(
        session,
        key=rate_limit_key("refresh_ip", client_ip(request)),
        limit=60,
        window_seconds=900,
        message="刷新过于频繁，请稍后再试",
    )
    token_hash = hash_refresh_token(payload.refresh_token)
    row = session.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="刷新令牌无效")

    now = datetime.now(UTC)
    if _ensure_utc(row.expires_at) <= now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="刷新令牌已过期")

    user = session.get(User, row.user_id)
    if user is None or user.status != "active":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不可用")
    if user.email is not None and user.email_verified_at is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="请先验证邮箱")

    if row.revoked_at is not None:
        revoked_at = _ensure_utc(row.revoked_at)
        within_grace = (
            row.replaced_by_hash is not None
            and (now - revoked_at).total_seconds() <= settings.refresh_token_grace_seconds
        )
        if not within_grace:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="刷新令牌已失效，请重新登录",
            )
        # Grace window for flaky mobile networks: issue a fresh pair cleanly.
        new_raw, _ = _issue_refresh_token(
            session,
            user,
            device_id=payload.device_id or row.device_id,
            device_name=payload.device_name or row.device_name,
        )
        session.commit()
        session.refresh(user)
        return _token_response(user, response, refresh_token=new_raw)

    new_raw, new_row = _issue_refresh_token(
        session,
        user,
        device_id=payload.device_id or row.device_id,
        device_name=payload.device_name or row.device_name,
    )
    row.revoked_at = now
    row.last_used_at = now
    row.replaced_by_hash = new_row.token_hash
    session.commit()
    session.refresh(user)
    return _token_response(user, response, refresh_token=new_raw)


@router.post("/auth/logout", response_model=LogoutResponse, summary="退出登录并吊销会话")
def logout(
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    payload: LogoutRequest | None = None,
    user: Annotated[User | None, Depends(get_optional_user)] = None,
) -> LogoutResponse:
    now = datetime.now(UTC)
    body = payload or LogoutRequest()
    if body.refresh_token:
        token_hash = hash_refresh_token(body.refresh_token)
        row = session.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
        if row is not None and row.revoked_at is None:
            row.revoked_at = now
    if user is not None:
        if body.all_devices:
            user.token_version += 1
            rows = session.scalars(
                select(RefreshToken).where(
                    RefreshToken.user_id == user.id,
                    RefreshToken.revoked_at.is_(None),
                )
            ).all()
            for item in rows:
                item.revoked_at = now
        elif body.device_id:
            rows = session.scalars(
                select(RefreshToken).where(
                    RefreshToken.user_id == user.id,
                    RefreshToken.device_id == body.device_id,
                    RefreshToken.revoked_at.is_(None),
                )
            ).all()
            for item in rows:
                item.revoked_at = now
            session.execute(
                delete(DevicePushToken).where(
                    DevicePushToken.user_id == user.id,
                    DevicePushToken.device_id == body.device_id,
                )
            )
    session.commit()
    clear_auth_cookie(response)
    return LogoutResponse(logged_out=True)


@router.post("/auth/bind-phone", response_model=UserOut, summary="绑定手机号")
def bind_phone(
    payload: BindPhoneRequest,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> UserOut:
    if not user.password_hash or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="密码错误")
    owner = session.scalar(
        select(User).where(User.phone == payload.phone, User.id != user.id)
    )
    if owner is not None:
        raise HTTPException(status_code=409, detail="该手机号已绑定其他账号")
    user.phone = payload.phone
    session.commit()
    session.refresh(user)
    return _user_out(user)


@router.post("/auth/verify-email", response_model=VerifyEmailResponse, summary="验证邮箱")
def verify_email(
    payload: VerifyEmailRequest,
    session: Annotated[Session, Depends(get_session)],
) -> VerifyEmailResponse:
    data = decode_action_token(payload.token, "verify_email")
    user = session.get(User, int(data["sub"]))
    if user is None or not user.email:
        raise HTTPException(status_code=400, detail="链接无效或已过期")
    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(UTC)
        session.commit()
    return VerifyEmailResponse(verified=True, email=user.email)


@router.post(
    "/auth/resend-verification",
    response_model=ResendVerificationResponse,
    summary="重发验证邮件",
)
def resend_verification(
    payload: ResendVerificationRequest,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> ResendVerificationResponse:
    email = str(payload.email).strip().lower()
    check_rate_limit(
        session,
        key=rate_limit_key("resend_ip", client_ip(request)),
        limit=10,
        window_seconds=3600,
        message="验证邮件发送过于频繁，请稍后再试",
    )
    check_rate_limit(
        session,
        key=rate_limit_key("resend_email", email),
        limit=5,
        window_seconds=3600,
        message="该邮箱验证邮件发送过于频繁，请稍后再试",
    )
    user = session.scalar(select(User).where(User.email == email))
    dev_token: str | None = None
    if user is not None and user.email_verified_at is None:
        _sent, dev_token = _send_verification(user, payload.next_path)
    return ResendVerificationResponse(sent=True, dev_verification_token=dev_token)


@router.post(
    "/auth/forgot-password",
    response_model=ForgotPasswordResponse,
    summary="发送密码重置邮件",
)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> ForgotPasswordResponse:
    email = str(payload.email).strip().lower()
    check_rate_limit(
        session,
        key=rate_limit_key("forgot_ip", client_ip(request)),
        limit=20,
        window_seconds=3600,
        message="请求过于频繁，请稍后再试",
    )
    check_rate_limit(
        session,
        key=rate_limit_key("forgot_email", email),
        limit=5,
        window_seconds=3600,
        message="该邮箱请求过于频繁，请稍后再试",
    )
    user = session.scalar(select(User).where(User.email == email))
    dev_token: str | None = None
    if user is not None and user.password_hash:
        token = create_action_token(user, "reset_password", 30)
        try:
            send_password_reset_email(email, token)
        except (EmailNotConfigured, EmailSendError):
            # Do not reveal whether the address exists; the response stays generic.
            pass
        else:
            if settings.auth_dev_mode:
                dev_token = token
    return ForgotPasswordResponse(sent=True, dev_reset_token=dev_token)


@router.post("/auth/reset-password", response_model=ResetPasswordResponse, summary="重置密码")
def reset_password(
    payload: ResetPasswordRequest,
    session: Annotated[Session, Depends(get_session)],
) -> ResetPasswordResponse:
    data = decode_action_token(payload.token, "reset_password")
    user = session.get(User, int(data["sub"]))
    if user is None or int(data.get("ver", 0)) != user.token_version:
        raise HTTPException(status_code=400, detail="链接无效或已过期")
    user.password_hash = hash_password(payload.password)
    user.token_version += 1
    now = datetime.now(UTC)
    active_tokens = session.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == user.id,
            RefreshToken.revoked_at.is_(None),
        )
    ).all()
    for item in active_tokens:
        item.revoked_at = now
    session.commit()
    return ResetPasswordResponse(reset=True)


@router.post("/redeem", response_model=RedeemResponse, summary="兑换码开通会员")
def redeem(
    payload: RedeemRequest,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> RedeemResponse:
    lock_user(session, user)
    check_rate_limit(
        session, key=rate_limit_key("redeem-user", str(user.id)),
        limit=20, window_seconds=60,
    )
    try:
        result = redeem_code(session, user, payload.code)
    except TrialUnavailable as exc:
        session.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return RedeemResponse(**result)


@router.get("/me", response_model=UserOut, summary="当前用户")
def me(user: Annotated[User, Depends(get_current_user)]) -> UserOut:
    return _user_out(user)


@router.delete("/me", response_model=DeleteAccountResponse, summary="自助注销账号")
def delete_me(
    payload: DeleteAccountRequest,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> DeleteAccountResponse:
    if user.role == "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="管理员账号不可自助注销，请通过后台处理",
        )
    if payload.confirm_text.strip() not in {"DELETE", "注销"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="请输入 DELETE 或 注销 以确认永久注销账号",
        )
    if user.password_hash:
        if not payload.password or not verify_password(payload.password, user.password_hash):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="密码错误")

    lock_user(session, user)

    # Explicitly remove personal workspace rows (consistent on both PostgreSQL & SQLite).
    session.execute(delete(DividendReceipt).where(DividendReceipt.user_id == user.id))
    session.execute(delete(DividendEntitlement).where(DividendEntitlement.user_id == user.id))
    session.execute(delete(PortfolioReviewRange).where(PortfolioReviewRange.user_id == user.id))
    session.execute(delete(PortfolioEntry).where(PortfolioEntry.user_id == user.id))
    session.execute(delete(PortfolioAuditEvent).where(PortfolioAuditEvent.user_id == user.id))
    session.execute(delete(PortfolioAccount).where(PortfolioAccount.user_id == user.id))
    session.execute(
        delete(PortfolioPrivacyAcceptance).where(PortfolioPrivacyAcceptance.user_id == user.id)
    )
    session.execute(delete(PortfolioDeletion).where(PortfolioDeletion.user_id == user.id))
    session.execute(delete(WatchlistItem).where(WatchlistItem.user_id == user.id))
    session.execute(delete(StockWatchlist).where(StockWatchlist.user_id == user.id))
    session.execute(delete(WatchlistTarget).where(WatchlistTarget.user_id == user.id))
    session.execute(delete(UserNotification).where(UserNotification.user_id == user.id))
    session.execute(delete(AppleSubscription).where(AppleSubscription.user_id == user.id))
    session.execute(delete(DevicePushToken).where(DevicePushToken.user_id == user.id))
    session.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))

    # Anonymize the user row while preserving financial audit foreign keys (orders/redeem codes).
    user.email = None
    user.apple_sub = None
    user.phone = None
    user.password_hash = None
    user.email_verified_at = None
    user.status = "deleted"
    user.plan = "free"
    user.plan_expires_at = None
    user.entitlement_source = None
    user.token_version += 1

    session.commit()
    clear_auth_cookie(response)
    return DeleteAccountResponse(deleted=True)


@router.post("/membership/trial", response_model=UserOut, summary="主动开始七天体验")
def claim_trial(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> UserOut:
    lock_user(session, user)
    check_rate_limit(
        session, key=rate_limit_key("trial-user", str(user.id)),
        limit=10, window_seconds=3600,
    )
    check_rate_limit(
        session, key=rate_limit_key("trial-ip", client_ip(request)),
        limit=30, window_seconds=3600,
    )
    try:
        start_trial(session, user)
        session.commit()
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return _user_out(user)


@router.post(
    "/auth/login/apple",
    response_model=TokenResponse,
    summary="Sign in with Apple 一键登录",
)
def login_with_apple(
    payload: AppleLoginRequest,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
) -> TokenResponse:
    check_rate_limit(
        session,
        key=rate_limit_key("apple_login_ip", client_ip(request)),
        limit=30,
        window_seconds=900,
        message="登录尝试过于频繁，请稍后再试",
    )
    try:
        claims = verify_apple_identity_token(payload.identity_token)
    except AppleAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc

    now = datetime.now(UTC)
    user = session.scalar(select(User).where(User.apple_sub == claims.sub))
    if user is not None and user.status != "active":
        raise HTTPException(status_code=403, detail="账号已停用")

    # Link existing account if Apple verified ownership of the same email address.
    if user is None and claims.email and claims.email_verified:
        existing_by_email = session.scalar(select(User).where(User.email == claims.email))
        if existing_by_email is not None:
            if existing_by_email.status != "active":
                raise HTTPException(status_code=403, detail="账号已停用")
            if (
                existing_by_email.apple_sub is not None
                and existing_by_email.apple_sub != claims.sub
            ):
                raise HTTPException(status_code=409, detail="该邮箱已绑定其他 Apple 账号")
            existing_by_email.apple_sub = claims.sub
            if existing_by_email.email_verified_at is None:
                existing_by_email.email_verified_at = now
            user = existing_by_email

    if user is None:
        sub_digest = hashlib.sha256(claims.sub.encode()).hexdigest()[:16]
        fallback_email = f"apple-{sub_digest}@appleid.stocklab.local"
        resolved_email = (
            claims.email
            or (str(payload.email).strip().lower() if payload.email else None)
            or fallback_email
        )
        email_taken = session.scalar(select(User).where(User.email == resolved_email))
        if email_taken is not None:
            resolved_email = fallback_email

        invite_ok = False
        used_invite = None
        if payload.invite_code:
            if settings.registration_invite_code and hmac.compare_digest(
                payload.invite_code, settings.registration_invite_code
            ):
                invite_ok = True
            else:
                try:
                    used_invite = consume_invite_code(
                        session,
                        payload.invite_code,
                        email=resolved_email,
                        phone=None,
                    )
                    invite_ok = True
                except ValueError as exc:
                    raise HTTPException(status_code=403, detail=str(exc)) from exc
        if settings.registration_invite_required and not invite_ok:
            raise HTTPException(status_code=403, detail="当前需要邀请码才可注册新账号")

        user = User(
            email=resolved_email,
            apple_sub=claims.sub,
            email_verified_at=now,
            role="member",
            plan="free",
        )
        session.add(user)
        session.flush()
        if used_invite is not None:
            session.add(
                InviteUsage(
                    code=used_invite.code,
                    user_id=user.id,
                    email=resolved_email,
                    phone=None,
                    ip=client_ip(request),
                )
            )

    user.last_login_at = now
    session.flush()
    raw_refresh, _ = _issue_refresh_token(
        session,
        user,
        device_id=payload.device_id,
        device_name=payload.device_name or "iOS",
    )
    session.commit()
    session.refresh(user)
    return _token_response(user, response, refresh_token=raw_refresh)
