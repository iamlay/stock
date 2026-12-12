from fastapi import APIRouter
from pydantic import BaseModel, computed_field

from app.services.entitlements import FREE_WATCHLIST_LIMIT
from app.settings import settings

router = APIRouter(prefix="/plans", tags=["billing"])


class Plan(BaseModel):
    id: str
    name: str
    price_cny: float
    duration_days: int
    features: list[str]
    purchasable: bool
    purchase_channel: str
    billing_period: str = "none"
    badge: str | None = None
    is_auto_renewable: bool = False
    apple_product_id: str | None = None
    ios_price_cny: float | None = None
    ios_billing_note: str | None = None

    @computed_field
    @property
    def billing_note(self) -> str:
        if self.duration_days == 0:
            return "基础功能免费，无需购买"
        return f"一次购买 {self.duration_days} 天，不自动扣费"


MEMBER_FEATURES: list[str] = [
    "包含免费账号基础功能",
    "股息网格 / 布林 / 财务追踪",
    "最多 5 个独立收息账本与深度收息分析",
    "ETF + 股票自选不限数量",
    "网格提醒 / 共振提醒",
    "回测不限次数，可查看回测历史",
]

# The checkout and public catalogue share these exact product definitions.
PLANS: list[Plan] = [
    Plan(
        id="standard-monthly",
        name="月度会员",
        price_cny=10.0,
        duration_days=30,
        features=MEMBER_FEATURES,
        purchasable=True,
        purchase_channel="ezfpy",
        billing_period="monthly",
        badge=None,
        is_auto_renewable=True,
        apple_product_id=settings.ios_member_monthly_product_id,
        ios_price_cny=settings.ios_member_monthly_price_cny,
        ios_billing_note=(
            "连续包月（1 个月自动续期），到期前 24 小时自动扣费，可随时在系统设置中取消"
        ),
    ),
    Plan(
        id="standard-quarterly",
        name="季度会员",
        price_cny=25.0,
        duration_days=90,
        features=MEMBER_FEATURES,
        purchasable=True,
        purchase_channel="ezfpy",
        billing_period="quarterly",
        badge="省 17%",
        is_auto_renewable=True,
        apple_product_id=settings.ios_member_quarterly_product_id,
        ios_price_cny=settings.ios_member_quarterly_price_cny,
        ios_billing_note=(
            "连续包季（3 个月自动续期），到期前 24 小时自动扣费，可随时在系统设置中取消"
        ),
    ),
    Plan(
        id="standard-yearly",
        name="年度会员",
        price_cny=90.0,
        duration_days=365,
        features=MEMBER_FEATURES,
        purchasable=True,
        purchase_channel="ezfpy",
        billing_period="yearly",
        badge="最划算 · 省 25%",
        is_auto_renewable=True,
        apple_product_id=settings.ios_member_yearly_product_id,
        ios_price_cny=settings.ios_member_yearly_price_cny,
        ios_billing_note=(
            "连续包年（1 年自动续期），到期前 24 小时自动扣费，可随时在系统设置中取消"
        ),
    ),
]

# Kept for backward compatibility if any future retired plans need order resolution.
LEGACY_PLANS: list[Plan] = []

PLAN_BY_ID: dict[str, Plan] = {plan.id: plan for plan in [*PLANS, *LEGACY_PLANS]}


def apple_product_ids() -> list[str]:
    """Return ordered Apple subscription product IDs for iOS clients."""
    ids = [
        settings.ios_member_monthly_product_id,
        settings.ios_member_quarterly_product_id,
        settings.ios_member_yearly_product_id,
    ]
    seen: set[str] = set()
    ordered: list[str] = []
    for item in ids:
        trimmed = item.strip()
        if trimmed and trimmed not in seen:
            seen.add(trimmed)
            ordered.append(trimmed)
    return ordered


def resolve_apple_plan(product_id: str) -> tuple[Plan, bool] | None:
    """Resolve an Apple product ID to (Plan, is_auto_renewable).

    Supports the 3 auto-renewable subscription products as well as the legacy
    30-day non-renewing product (`com.stocklab.member.30d`) for v1.0 clients.
    """
    pid = product_id.strip()
    if not pid:
        return None
    mapping: list[tuple[str, str, bool]] = [
        (settings.ios_member_monthly_product_id, "standard-monthly", True),
        (settings.ios_member_quarterly_product_id, "standard-quarterly", True),
        (settings.ios_member_yearly_product_id, "standard-yearly", True),
        (
            settings.ios_member_product_id,
            "standard-monthly",
            settings.ios_subscription_mode == "auto_renewable",
        ),
        (settings.ios_member_legacy_product_id, "standard-monthly", False),
    ]
    for configured_id, plan_id, is_auto in mapping:
        if configured_id and pid == configured_id.strip():
            plan = PLAN_BY_ID.get(plan_id)
            if plan is not None:
                return plan, is_auto
    return None


@router.get("", response_model=list[Plan], summary="套餐与权益")
def list_plans() -> list[Plan]:
    """Use the enforced limits, including deployment overrides, in the free offer."""
    free = Plan(
        id="free",
        name="免费账号",
        price_cny=0,
        duration_days=0,
        features=[
            "ETF / 个股基础数据与市场概览",
            f"ETF + 股票自选合计最多 {FREE_WATCHLIST_LIMIT} 个",
            "涨跌提醒 / 除息提醒",
            f"登录后回测 {settings.free_daily_limit} 次/日",
            f"游客回测 {settings.guest_daily_limit} 次/日",
        ],
        purchasable=False,
        purchase_channel="none",
        billing_period="none",
    )
    active_plans = [
        plan.model_copy(
            update={
                "apple_product_id": (
                    settings.ios_member_monthly_product_id
                    if plan.id == "standard-monthly"
                    else settings.ios_member_quarterly_product_id
                    if plan.id == "standard-quarterly"
                    else settings.ios_member_yearly_product_id
                    if plan.id == "standard-yearly"
                    else plan.apple_product_id
                ),
                "ios_price_cny": (
                    settings.ios_member_monthly_price_cny
                    if plan.id == "standard-monthly"
                    else settings.ios_member_quarterly_price_cny
                    if plan.id == "standard-quarterly"
                    else settings.ios_member_yearly_price_cny
                    if plan.id == "standard-yearly"
                    else plan.ios_price_cny
                ),
                "is_auto_renewable": settings.ios_subscription_mode == "auto_renewable",
            }
        )
        for plan in PLANS
    ]
    return [free, *active_plans]


def _format_cny(amount: float) -> str:
    return f"¥{int(amount)}" if float(amount).is_integer() else f"¥{amount:.2f}"


@router.get("/notice", summary="购买渠道说明")
def purchase_notice() -> dict[str, str]:
    summary = " / ".join(
        f"{plan.name} {_format_cny(plan.price_cny)}（{plan.duration_days} 天）" for plan in PLANS
    )
    return {
        "notice": (
            f"提供 {summary}，网页端一次购买不自动扣费，"
            "支持支付宝 / 微信支付，由易支付通道承接；也可使用会员兑换码开通。"
            "支付确认后自动开通，可在个人中心查看有效期。邀请码仅用于注册准入。"
        )
    }
