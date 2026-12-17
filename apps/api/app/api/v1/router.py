from fastapi import APIRouter

from app.api.v1 import (
    admin,
    auth,
    backtests,
    billing,
    data,
    dividend_events,
    etfs,
    market,
    mobile,
    notifications,
    plans,
    portfolio,
    previews,
    stock_watchlist,
    stocks,
    watchlist,
    watchlist_targets,
)

api_router = APIRouter()
api_router.include_router(admin.router)
api_router.include_router(auth.router)
api_router.include_router(backtests.router)
api_router.include_router(data.router)
api_router.include_router(etfs.router)
api_router.include_router(market.router)
api_router.include_router(dividend_events.router)
api_router.include_router(dividend_events.admin_router)
api_router.include_router(stocks.router)
api_router.include_router(stocks.admin_router)
api_router.include_router(stock_watchlist.router)
api_router.include_router(notifications.router)
api_router.include_router(watchlist.router)
api_router.include_router(watchlist_targets.router)
api_router.include_router(plans.router)
api_router.include_router(billing.router)

api_router.include_router(previews.router)

api_router.include_router(portfolio.router)
api_router.include_router(mobile.router)
