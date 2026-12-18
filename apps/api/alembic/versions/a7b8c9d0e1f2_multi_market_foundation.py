"""add multi-market and currency foundation columns

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7b8c9d0e1f2"
down_revision: str | None = "f6a7b8c9d0e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "instruments",
        sa.Column("market", sa.String(length=8), nullable=False, server_default="CN"),
    )
    op.add_column(
        "instruments",
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="CNY"),
    )
    op.create_index(
        "ix_instruments_market_type_active",
        "instruments",
        ["market", "type", "is_active"],
    )

    op.add_column(
        "stock_dividends",
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="CNY"),
    )
    op.add_column(
        "dividend_event_versions",
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="CNY"),
    )
    op.add_column(
        "stock_financials",
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="CNY"),
    )

    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        with op.batch_alter_table("trading_calendar", recreate="always") as batch_op:
            batch_op.add_column(
                sa.Column("market", sa.String(length=8), nullable=False, server_default="CN")
            )
            batch_op.create_primary_key("pk_trading_calendar", ["market", "trade_date"])
    else:
        op.add_column(
            "trading_calendar",
            sa.Column("market", sa.String(length=8), nullable=False, server_default="CN"),
        )
        op.drop_constraint("trading_calendar_pkey", "trading_calendar", type_="primary")
        op.create_primary_key("trading_calendar_pkey", "trading_calendar", ["market", "trade_date"])


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DELETE FROM trading_calendar WHERE market != 'CN'")
        with op.batch_alter_table("trading_calendar", recreate="always") as batch_op:
            batch_op.drop_column("market")
            batch_op.create_primary_key("pk_trading_calendar", ["trade_date"])
    else:
        op.execute("DELETE FROM trading_calendar WHERE market != 'CN'")
        op.drop_constraint("trading_calendar_pkey", "trading_calendar", type_="primary")
        op.create_primary_key("trading_calendar_pkey", "trading_calendar", ["trade_date"])
        op.drop_column("trading_calendar", "market")

    op.drop_column("stock_financials", "currency")
    op.drop_column("dividend_event_versions", "currency")
    op.drop_column("stock_dividends", "currency")

    op.drop_index("ix_instruments_market_type_active", table_name="instruments")
    op.drop_column("instruments", "currency")
    op.drop_column("instruments", "market")
