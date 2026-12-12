"""apple sign-in subject and conversion funnel events

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3d4e5f6a7b8"
down_revision: str | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("apple_sub", sa.String(length=128), nullable=True))
    op.create_index("ix_users_apple_sub", "users", ["apple_sub"], unique=True)

    op.create_table(
        "conversion_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("event_name", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("device_id", sa.String(length=64), nullable=True),
        sa.Column("entry_point", sa.String(length=64), nullable=True),
        sa.Column("feature", sa.String(length=32), nullable=True),
        sa.Column("plan_id", sa.String(length=32), nullable=True),
        sa.Column("platform", sa.String(length=16), nullable=False, server_default="ios"),
        sa.Column("extra", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_conversion_events_user_id", "conversion_events", ["user_id"])
    op.create_index(
        "ix_conversion_events_name_created",
        "conversion_events",
        ["event_name", "created_at"],
    )
    op.create_index(
        "ix_conversion_events_device_created",
        "conversion_events",
        ["device_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_conversion_events_device_created", table_name="conversion_events")
    op.drop_index("ix_conversion_events_name_created", table_name="conversion_events")
    op.drop_index("ix_conversion_events_user_id", table_name="conversion_events")
    op.drop_table("conversion_events")

    op.drop_index("ix_users_apple_sub", table_name="users")
    op.drop_column("users", "apple_sub")
