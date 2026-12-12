"""enable member multi-account dividend ledgers

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-12
"""

from collections.abc import Sequence

from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: str | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("portfolio_accounts") as batch_op:
        batch_op.drop_constraint("uq_portfolio_single_account", type_="unique")
        batch_op.create_index("ix_portfolio_accounts_user_id", ["user_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("portfolio_accounts") as batch_op:
        batch_op.drop_index("ix_portfolio_accounts_user_id")
        batch_op.create_unique_constraint("uq_portfolio_single_account", ["user_id"])
