from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.db.models import Instrument, User, WatchlistTarget
from app.security import get_current_user
from app.services.markets import is_valid_code, normalize_code
from app.services.membership import has_premium_access

router = APIRouter(prefix="/watchlist-targets", tags=["watchlist-targets"])

FREE_TARGET_LIMIT = 2


class WatchlistTargetUpsertIn(BaseModel):
    mode: Literal["price", "yield"] = "price"
    target_price: float = Field(gt=0, le=1_000_000)
    target_yield_pct: float | None = Field(default=None, gt=0, le=100)
    note: str = Field(default="", max_length=200)


class WatchlistTargetOut(BaseModel):
    code: str
    mode: Literal["price", "yield"]
    target_price: float
    target_yield_pct: float | None = None
    note: str = ""
    updated_at: str


class WatchlistTargetDeleteOut(BaseModel):
    code: str
    removed: bool


def _to_out(row: WatchlistTarget) -> WatchlistTargetOut:
    mode: Literal["price", "yield"] = "yield" if row.mode == "yield" else "price"
    return WatchlistTargetOut(
        code=row.code,
        mode=mode,
        target_price=round(float(row.target_price), 4),
        target_yield_pct=(
            round(float(row.target_yield_pct), 2) if row.target_yield_pct is not None else None
        ),
        note=row.note or "",
        updated_at=row.updated_at.isoformat(),
    )


@router.get("", response_model=list[WatchlistTargetOut], summary="我的心选买点/目标息率列表")
def list_watchlist_targets(
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> list[WatchlistTargetOut]:
    rows = session.scalars(
        select(WatchlistTarget)
        .where(WatchlistTarget.user_id == user.id)
        .order_by(WatchlistTarget.updated_at.desc())
    ).all()
    return [_to_out(row) for row in rows]


@router.put(
    "/{code}",
    response_model=WatchlistTargetOut,
    summary="新增或更新心选买点/目标息率",
)
def upsert_watchlist_target(
    code: str,
    payload: WatchlistTargetUpsertIn,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> WatchlistTargetOut:
    normalized = normalize_code(code)
    if not is_valid_code(normalized):
        raise HTTPException(status_code=400, detail="invalid instrument code")
    instrument = session.get(Instrument, normalized)
    if instrument is None:
        raise HTTPException(status_code=404, detail=f"unknown instrument {normalized}")

    if payload.mode == "yield" and payload.target_yield_pct is None:
        raise HTTPException(status_code=400, detail="目标息率模式下必须填写 target_yield_pct")

    row = session.scalar(
        select(WatchlistTarget).where(
            WatchlistTarget.user_id == user.id,
            WatchlistTarget.code == normalized,
        )
    )
    if row is None:
        if not has_premium_access(user):
            existing_count = (
                session.scalar(
                    select(func.count())
                    .select_from(WatchlistTarget)
                    .where(WatchlistTarget.user_id == user.id)
                )
                or 0
            )
            if existing_count >= FREE_TARGET_LIMIT:
                raise HTTPException(
                    status_code=403,
                    detail=(
                        f"免费版最多设定 {FREE_TARGET_LIMIT} 只心选买点/目标息率，"
                        "开通会员可无限设定"
                    ),
                )
        row = WatchlistTarget(
            user_id=user.id,
            code=normalized,
            mode=payload.mode,
            target_price=round(payload.target_price, 4),
            target_yield_pct=(
                round(payload.target_yield_pct, 2)
                if payload.target_yield_pct is not None
                else None
            ),
            note=payload.note.strip()[:200],
        )
        session.add(row)
    else:
        row.mode = payload.mode
        row.target_price = round(payload.target_price, 4)
        row.target_yield_pct = (
            round(payload.target_yield_pct, 2) if payload.target_yield_pct is not None else None
        )
        row.note = payload.note.strip()[:200]

    session.commit()
    session.refresh(row)
    return _to_out(row)


@router.delete(
    "/{code}",
    response_model=WatchlistTargetDeleteOut,
    summary="删除心选买点/目标息率",
)
def delete_watchlist_target(
    code: str,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> WatchlistTargetDeleteOut:
    normalized = code.strip()
    row = session.scalar(
        select(WatchlistTarget).where(
            WatchlistTarget.user_id == user.id,
            WatchlistTarget.code == normalized,
        )
    )
    if row is None:
        return WatchlistTargetDeleteOut(code=normalized, removed=False)
    session.delete(row)
    session.commit()
    return WatchlistTargetDeleteOut(code=normalized, removed=True)
