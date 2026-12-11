"""apple auto-renewable subscriptions table

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b2c3d4e5f6a7"
down_revision: str | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "apple_subscriptions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("original_transaction_id", sa.String(length=64), nullable=False),
        sa.Column("latest_transaction_id", sa.String(length=64), nullable=True),
        sa.Column("app_account_token", sa.String(length=64), nullable=True),
        sa.Column("product_id", sa.String(length=128), nullable=False),
        sa.Column("plan_id", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column(
            "auto_renew_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("auto_renew_product_id", sa.String(length=128), nullable=True),
        sa.Column(
            "environment", sa.String(length=16), nullable=False, server_default="Production"
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("original_transaction_id", name="uq_apple_sub_orig_tx"),
    )
    op.create_index("ix_apple_subscriptions_user_id", "apple_subscriptions", ["user_id"])
    op.create_index(
        "ix_apple_subscriptions_app_account_token", "apple_subscriptions", ["app_account_token"]
    )
    op.create_index("ix_apple_subscriptions_expires_at", "apple_subscriptions", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_apple_subscriptions_expires_at", table_name="apple_subscriptions")
    op.drop_index("ix_apple_subscriptions_app_account_token", table_name="apple_subscriptions")
    op.drop_index("ix_apple_subscriptions_user_id", table_name="apple_subscriptions")
    op.drop_table("apple_subscriptions")
